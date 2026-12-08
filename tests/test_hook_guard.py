"""The guard hook (SPEC 14, 14.2): every row allowed and denied, unmanaged workflow, unbound prefix,
no workspace, fail closed, and the real CLI entry."""

from __future__ import annotations

import json
import time
import unittest
from unittest import mock

import support
import support_deliver as sd
from agentfactory import agents, hook_guard


class GuardCase(sd.DeliverCase):
    def payload(self, name: str, **tool_input) -> dict:
        data = json.loads(support.hook_payload(name, self.tw.root, outside=self.tmp))
        data["tool_input"].update(tool_input)
        return data

    def judge(self, name: str, **tool_input):
        return hook_guard.judge(self.payload(name, **tool_input))

    def assertAllowed(self, result):
        self.assertEqual(result, (True, ""))

    def assertDenied(self, result, *needles):
        allowed, message = result
        self.assertFalse(allowed)
        self.assertIn("Fix:", message)
        self.assertNotIn("\n", message.strip())
        for needle in needles:
            self.assertIn(needle, message)


class ScopeTest(GuardCase):
    def test_no_workspace(self):
        self.assertAllowed(self.judge("pre-no-workspace"))
        outside = dict(self.payload("pre-execute-production"), cwd=str(self.tmp))
        self.assertAllowed(hook_guard.judge(outside))

    def test_unbound_prefix_is_ignored(self):
        self.assertAllowed(self.judge("pre-unbound-prefix"))

    def test_any_prefix_is_judged_when_nothing_is_bound(self):
        config = self.tw.ws.config
        config["instances"]["main"]["connector_prefix"] = None
        self.tw.ws.save_config()
        self.assertDenied(self.judge("pre-unbound-prefix"))

    def test_unmanaged_workflow_is_allowed(self):
        self.assertAllowed(self.judge("pre-unmanaged"))
        self.assertAllowed(self.judge("pre-execute-production", workflowId="wfOther999"))

    def test_other_tools_are_allowed(self):
        payload = self.payload("pre-execute-production")
        payload["tool_name"] = support.PREFIX + "get_workflow_details"
        self.assertAllowed(hook_guard.judge(payload))

    def test_missing_workflow_id_is_denied(self):
        payload = self.payload("pre-execute-production")
        del payload["tool_input"]["workflowId"]
        self.assertDenied(hook_guard.judge(payload), "workflowId")


class PublishTest(GuardCase):
    def deliver_job(self, approve: bool = True):
        self.channel_ready()
        job = self.make_job()
        self.write_gate(job, {"main": sd.make_export(version="ver-002")})
        if approve:
            self.approve(job)
        return job

    def test_allowed_when_deliver_lists_exactly_that_version(self):
        self.deliver_job()
        self.assertAllowed(self.judge("pre-publish-workflow"))

    def test_denied_for_another_version(self):
        self.deliver_job()
        self.assertDenied(self.judge("pre-publish-workflow", versionId="ver-003"), "ver-003")

    def test_denied_without_version(self):
        self.deliver_job()
        self.assertDenied(self.judge("pre-publish-no-version"), "versionId")

    def test_denied_without_a_job_at_deliver(self):
        self.assertDenied(self.judge("pre-publish-workflow"), "no job of this agent is at stage deliver")

    def test_denied_while_deliver_waits_for_a_person(self):
        self.deliver_job(approve=False)
        self.assertDenied(self.judge("pre-publish-workflow"), "wait-for-human")

    def test_denied_when_the_gate_must_run_again(self):
        self.deliver_job()
        self.update_capture(ago=5)
        self.assertDenied(self.judge("pre-publish-workflow"), "changed after the gate")


class UnpublishArchiveTest(GuardCase):
    def test_allowed_when_not_published(self):
        self.assertAllowed(self.judge("pre-unpublish-workflow"))
        self.assertAllowed(self.judge("pre-archive-workflow"))

    def test_denied_when_published_without_an_approved_job_at_deliver(self):
        self.set_published("main", "ver-001")
        self.assertDenied(self.judge("pre-unpublish-workflow"), "published")
        self.assertDenied(self.judge("pre-archive-workflow"), "published")
        job = self.make_job()
        self.assertDenied(self.judge("pre-archive-workflow"))
        self.approve(job)
        self.assertAllowed(self.judge("pre-unpublish-workflow"))
        self.assertAllowed(self.judge("pre-archive-workflow"))

    def test_published_seen_in_a_capture_counts(self):
        self.read_capture("ver-002", "ver-001", ago=3)
        self.assertDenied(self.judge("pre-unpublish-workflow"))


class ExecuteTest(GuardCase):
    def setUp(self):
        super().setUp()
        self.add_workflow("tools", "utility", sd.WF_UTIL)

    def test_production_is_never_allowed(self):
        self.assertDenied(self.judge("pre-execute-production"), "production")
        self.assertDenied(self.judge("pre-execute-production", workflowId=sd.WF_UTIL), "production")

    def test_missing_mode_is_judged_as_production(self):
        self.assertDenied(self.judge("pre-execute-no-mode"), "careful side")

    def test_manual_through_the_test_door(self):
        self.assertAllowed(self.judge("pre-execute-manual"))
        self.assertDenied(self.judge("pre-execute-manual", triggerNodeName="Webhook"), "Test Door")
        payload = self.payload("pre-execute-manual")
        del payload["tool_input"]["triggerNodeName"]
        self.assertDenied(hook_guard.judge(payload))

    def test_manual_without_a_test_door(self):
        self.set_agent(test_door=None)
        self.assertDenied(self.judge("pre-execute-manual"), "none is declared")

    def test_manual_on_a_utility_workflow(self):
        self.assertAllowed(self.judge("pre-execute-manual", workflowId=sd.WF_UTIL, triggerNodeName="Manual"))


class UpdateTest(GuardCase):
    def test_settings_on_a_live_agent_need_an_approved_holder(self):
        self.set_agent(status="live")
        self.assertDenied(self.judge("pre-update-settings"), "no job of this agent holds the draft")
        job = self.make_job(stage="build")
        self.assertDenied(self.judge("pre-update-settings"), "no settings approval")
        self.approve(job, scope="settings")
        self.assertAllowed(self.judge("pre-update-settings"))

    def test_settings_on_an_agent_that_is_not_live(self):
        self.assertAllowed(self.judge("pre-update-settings"))

    def test_any_other_update_is_allowed(self):
        self.set_agent(status="live")
        self.assertAllowed(self.judge("pre-update-workflow"))
        self.assertAllowed(self.judge("pre-update-workflow", operations=[{"type": "updateNode"}]))


class FailClosedTest(GuardCase):
    def test_internal_error_inside_a_workspace(self):
        with mock.patch.object(agents, "managed_workflows", side_effect=RuntimeError("disk on fire")):
            allowed, message = self.judge("pre-update-workflow")
        self.assertFalse(allowed)
        self.assertIn("agentfactory doctor", message)

    def test_corrupt_agent_file_fails_closed(self):
        (self.agent_dir / "agent.json").write_text("{not json", encoding="utf-8")
        payload = self.payload("pre-execute-manual")
        with mock.patch.object(agents, "managed_workflows", return_value={sd.WF: {
                "client": self.client.slug, "agent": "sales", "key": "main", "role": "main"}}):
            allowed, message = hook_guard.judge(payload)
        self.assertFalse(allowed)
        self.assertIn("agentfactory doctor", message)

    def test_unreadable_agent_file_is_not_treated_as_unmanaged(self):
        # No mock: the broken file hides its workflows from managed_workflows, and the guard must not let them through.
        (self.agent_dir / "agent.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(agents.managed_workflows(self.tw.ws), {})
        allowed, message = hook_guard.judge(self.payload("pre-execute-manual"))
        self.assertFalse(allowed)
        self.assertIn("agent.json", message)
        self.assertIn("agentfactory doctor", message)

    def test_malformed_input(self):
        payload = self.payload("pre-update-workflow")
        payload["tool_input"] = "not an object"
        allowed, message = hook_guard.judge(payload)
        self.assertFalse(allowed)
        self.assertIn("agentfactory doctor", message)
        with mock.patch.object(hook_guard.os, "getcwd", return_value=str(self.tw.root)):
            self.assertFalse(hook_guard.judge(None)[0])
        with mock.patch.object(hook_guard.os, "getcwd", return_value=str(self.tmp)):
            self.assertEqual(hook_guard.judge(None), (True, ""))


class CliTest(GuardCase):
    def test_real_cli_entry(self):
        code, out, err = support.run_cli(["hook", "guard"], self.tw.root,
                                         stdin=support.hook_payload("pre-execute-production", self.tw.root))
        self.assertEqual(code, 2)
        self.assertIsNone(out)
        self.assertIn("Agents Factory blocked execute_workflow on workflow wfDemo001", err)
        self.assertIn("Fix:", err)
        code, out, err = support.run_cli(["hook", "guard"], self.tw.root,
                                         stdin=support.hook_payload("pre-execute-manual", self.tw.root))
        self.assertEqual((code, out, err), (0, None, ""))

    def test_real_cli_malformed_stdin(self):
        code, _, err = support.run_cli(["hook", "guard"], self.tw.root, stdin="{garbage")
        self.assertEqual(code, 2)
        self.assertIn("agentfactory doctor", err)
        code, _, err = support.run_cli(["hook", "guard"], self.tmp, stdin="{garbage")
        self.assertEqual((code, err), (0, ""))

    def test_fast_outside_a_workspace(self):
        payload = support.hook_payload("pre-no-workspace", self.tw.root, outside=self.tmp)
        start = time.perf_counter()
        code, _, err = support.run_cli(["hook", "guard"], self.tmp, stdin=payload)
        elapsed = time.perf_counter() - start
        self.assertEqual((code, err), (0, ""))
        self.assertLess(elapsed, 5.0)


if __name__ == "__main__":
    unittest.main()
