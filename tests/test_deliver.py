"""Delivery (SPEC 9.5): each action, release records, snapshots, adopt, hold, record, rollback ending,
the activeVersionId check, idempotent record and debt shrink."""

from __future__ import annotations

import unittest
from unittest import mock

import support
import support_deliver as sd
from agentfactory import debt, deliver, releases, rollback
from agentfactory.errors import Refused
from agentfactory.util import atomic_write_json, read_json


class PlanTest(sd.DeliverCase):
    def test_refused_when_not_at_deliver(self):
        job = self.make_job(stage="build")
        with self.assertRaises(Refused) as cm:
            deliver.plan(self.store, job["id"])
        self.assertIn("not deliver", cm.exception.message)

    def test_report_allowed_at_the_stage_before_deliver(self):
        # PROTOCOL 12: `deliver <id>` is asked while the job is still at the stage before deliver.
        job = self.make_job(stage="verify")
        with self.assertRaises(Refused) as cm:
            deliver.plan(self.store, job["id"])
        self.assertNotIn("not deliver", cm.exception.message)
        with self.assertRaises(Refused) as cm:
            deliver.record(self.store, job["id"])
        self.assertIn("not deliver", cm.exception.message)

    def test_refused_without_a_passing_gate(self):
        job = self.make_job()
        with self.assertRaises(Refused) as cm:
            deliver.plan(self.store, job["id"])
        self.assertIn("no gate verdict", cm.exception.message)
        self.write_gate(job, {"main": sd.make_export()}, passed=False)
        with self.assertRaises(Refused) as cm:
            deliver.plan(self.store, job["id"])
        self.assertIn("did not pass", cm.exception.message)

    def test_refused_when_the_draft_changed_after_the_gate(self):
        job = self.make_job()
        self.write_gate(job, {"main": sd.make_export()})
        self.approve(job)
        self.update_capture(ago=10)
        with self.assertRaises(Refused) as cm:
            deliver.plan(self.store, job["id"])
        self.assertIn("changed after the gate", cm.exception.message)

    def test_refused_when_a_read_shows_another_draft_version(self):
        job = self.make_job()
        self.write_gate(job, {"main": sd.make_export(version="ver-002")})
        self.approve(job)
        self.read_capture("ver-077", None, ago=10)
        with self.assertRaises(Refused) as cm:
            deliver.plan(self.store, job["id"])
        self.assertIn("ver-077", cm.exception.message)

    def test_wait_for_human(self):
        job = self.make_job()
        self.write_gate(job, {"main": sd.make_export()})
        result = deliver.plan(self.store, job["id"])
        self.assertEqual(result["action"], "wait-for-human")
        self.assertFalse(result["allowed"])
        self.assertEqual(result["versions"]["main"], {"workflow_id": sd.WF, "version_id": "ver-002"})

    def test_policy_auto_publish_needs_no_approval(self):
        job = self.make_job()
        self.write_exports(job, {"main": sd.make_export(version="ver-001", active="ver-001", variant=1)}, "live")
        self.write_gate(job, {"main": sd.make_export()}, can_auto_publish=True)
        result = deliver.plan(self.store, job["id"])
        self.assertTrue(result["allowed"])
        self.assertEqual(result["action"], "publish")

    def test_publish_lists_the_gated_version(self):
        job = self.make_job()
        self.write_exports(job, {"main": sd.make_export(version="ver-001", active="ver-001", variant=1)}, "live")
        self.write_gate(job, {"main": sd.make_export(version="ver-002", active="ver-001")})
        self.approve(job)
        result = deliver.plan(self.store, job["id"])
        self.assertEqual(result["action"], "publish")
        self.assertEqual(result["publish"], [{"key": "main", "workflow_id": sd.WF, "version_id": "ver-002"}])

    def test_record_when_nothing_differs(self):
        job = self.make_job()
        self.write_exports(job, {"main": sd.make_export(version="ver-001", active="ver-001")}, "live")
        self.write_gate(job, {"main": sd.make_export(version="ver-002", active="ver-001")})
        self.approve(job)
        self.assertEqual(deliver.plan(self.store, job["id"])["action"], "record")

    def test_published_content_from_the_last_release_snapshot(self):
        self.release({"main": sd.make_export(version="ver-001", active="ver-001")})
        job = self.make_job()
        self.write_gate(job, {"main": sd.make_export(version="ver-002")})
        self.approve(job)
        self.assertEqual(deliver.plan(self.store, job["id"])["action"], "record")
        job2 = self.make_job(title="Other change")
        with self.store.mutate(job["id"]) as data:
            data["status"] = "cancelled"
        self.write_gate(job2, {"main": sd.make_export(version="ver-003", variant=2)})
        self.approve(job2)
        self.assertEqual(deliver.plan(self.store, job2["id"])["action"], "publish")

    def test_hold_when_never_published_and_channel_not_ready(self):
        job = self.make_job()
        self.write_gate(job, {"main": sd.make_export()})
        self.approve(job)
        result = deliver.plan(self.store, job["id"])
        self.assertEqual(result["action"], "hold")
        self.assertEqual(result["publish"], [])
        self.channel_ready()
        self.assertEqual(deliver.plan(self.store, job["id"])["action"], "publish")

    def test_order_error_sub_main_and_never_utility(self):
        self.add_workflow("subflow", "sub", "wfDemoSub")
        self.add_workflow("errors", "error", sd.WF_ERR)
        self.add_workflow("tools", "utility", sd.WF_UTIL)
        self.channel_ready()
        job = self.make_job()
        drafts = {"main": sd.make_export(),
                  "subflow": sd.make_export("subflow", "wfDemoSub", version="sub-002"),
                  "errors": sd.make_export("errors", sd.WF_ERR, version="err-002"),
                  "tools": sd.make_export("tools", sd.WF_UTIL, version="util-002")}
        self.write_gate(job, drafts)
        self.approve(job)
        result = deliver.plan(self.store, job["id"])
        self.assertEqual([p["key"] for p in result["publish"]], ["errors", "subflow", "main"])
        self.assertNotIn("tools", result["versions"])

    def test_cli_report_and_refusal(self):
        job = self.make_job()
        self.write_gate(job, {"main": sd.make_export()})
        code, out, _ = support.run_main(["deliver", job["id"]], self.client.dir)
        self.assertEqual(code, 0)
        self.assertEqual(out["action"], "wait-for-human")
        other = self.make_job(title="Not there yet", stage="build")
        code, out, _ = support.run_main(["deliver", other["id"]], self.client.dir)
        self.assertEqual(code, 2)
        self.assertTrue(out["refused"])
        code, _, _ = support.run_main(["deliver", "record"], self.client.dir)
        self.assertEqual(code, 1)


class PublishRecordTest(sd.DeliverCase):
    def prepare_publish(self, structure=None):
        self.set_agent(status="live")
        self.set_published("main", "ver-001")
        job = self.make_job()
        self.write_exports(job, {"main": sd.make_export(version="ver-001", active="ver-001", variant=1)}, "live")
        self.write_gate(job, {"main": sd.make_export(version="ver-002", active="ver-001")}, structure=structure)
        self.approve(job)
        return job

    def test_needs_publish_capture_then_fresh_read(self):
        job = self.prepare_publish()
        with self.assertRaises(Refused) as cm:
            deliver.record(self.store, job["id"])
        self.assertIn("publish_workflow", cm.exception.message)
        self.assertEqual(cm.exception.details.get("call"), "publish_workflow")
        self.publish_capture("ver-002", ago=10)
        with self.assertRaises(Refused) as cm:
            deliver.record(self.store, job["id"])
        self.assertEqual(cm.exception.details.get("call"), "get_workflow_details")
        self.read_capture("ver-002", "ver-001", ago=9)
        with self.assertRaises(Refused) as cm:
            deliver.record(self.store, job["id"])
        self.assertIn("ver-001", cm.exception.message)
        self.assertEqual(releases.read(self.agent_dir), [])

    def test_publication_writes_snapshot_release_agent_and_delivery(self):
        job = self.prepare_publish()
        self.publish_capture("ver-002", ago=10)
        self.read_capture("ver-002", "ver-002", ago=9)
        result = deliver.record(self.store, job["id"])
        self.assertEqual(result["delivery"], "published")
        [release] = releases.read(self.agent_dir)
        for field in ("n", "at", "job", "kind", "workflows", "snapshot", "gate", "approval"):
            self.assertIn(field, release)
        self.assertEqual(release["kind"], "release")
        self.assertEqual(release["job"], job["id"])
        self.assertEqual(release["snapshot"], "snapshots/r001")
        self.assertEqual(set(release["workflows"]["main"]), {"id", "version_id", "sha256", "settings_sha256"})
        self.assertEqual(release["workflows"]["main"]["version_id"], "ver-002")
        self.assertEqual(release["gate"], {"mode": "light", "risk": "yellow", "scenarios": 4, "passed": 4,
                                           "tokens": {"input": 1000, "output": 100, "cache_read": None}})
        self.assertEqual(release["approval"]["by"], "Owner Demo")
        snap = releases.load_snapshot(self.agent_dir, 1, "main")
        self.assertEqual(snap["sha256"], sd.make_export()["sha256"])
        self.assertIsNotNone(releases.snapshot_agent(self.agent_dir, 1))
        agent = self.agent()
        self.assertEqual(agent["status"], "live")
        self.assertEqual(agent["workflows"][0]["published_version"], "ver-002")
        self.assertTrue(agent["workflows"][0]["published_at"])
        self.assertEqual(self.reload(job)["delivery"], "published")
        # After the release the job's own release is what is published: nothing left to publish.
        self.assertEqual(deliver.plan(self.store, job["id"])["action"], "record")

    def test_record_twice_writes_one_release(self):
        job = self.prepare_publish()
        self.publish_capture("ver-002", ago=10)
        self.read_capture("ver-002", "ver-002", ago=9)
        deliver.record(self.store, job["id"])
        history = len(self.reload(job)["history"])
        deliver.record(self.store, job["id"])
        self.assertEqual(len(releases.read(self.agent_dir)), 1)
        self.assertEqual(len(self.reload(job)["history"]), history)

    def test_crash_after_the_release_line_is_repeated_safely(self):
        job = self.prepare_publish()
        self.publish_capture("ver-002", ago=10)
        self.read_capture("ver-002", "ver-002", ago=9)
        with mock.patch.object(deliver, "_update_agent", side_effect=RuntimeError("power cut")):
            with self.assertRaises(RuntimeError):
                deliver.record(self.store, job["id"])
        self.assertEqual(len(releases.read(self.agent_dir)), 1)
        self.assertIsNone(self.reload(job)["delivery"])
        result = deliver.record(self.store, job["id"])
        self.assertEqual(result["delivery"], "published")
        self.assertEqual(len(releases.read(self.agent_dir)), 1)
        self.assertEqual(self.agent()["workflows"][0]["published_version"], "ver-002")

    def test_crash_after_the_snapshot_rewrites_it(self):
        job = self.prepare_publish()
        self.publish_capture("ver-002", ago=10)
        self.read_capture("ver-002", "ver-002", ago=9)
        with mock.patch.object(releases, "append_release", side_effect=RuntimeError("power cut")):
            with self.assertRaises(RuntimeError):
                deliver.record(self.store, job["id"])
        self.assertTrue((self.agent_dir / "snapshots" / "r001").is_dir())
        deliver.record(self.store, job["id"])
        self.assertEqual([r["n"] for r in releases.read(self.agent_dir)], [1])

    def test_debt_shrinks(self):
        atomic_write_json(self.agent_dir / "debt.json", {"schema_version": 1, "findings": [
            {"rule": "error-workflow", "workflow": "main", "node": None, "since": "2026-12-01", "job": "x"},
            {"rule": "overview-note", "workflow": "main", "node": None, "since": "2026-12-01", "job": "x"}]})
        structure = [
            {"rule": "error-workflow", "workflow": "main", "node": None, "severity": "error", "pass": True},
            {"rule": "overview-note", "workflow": "main", "node": None, "severity": "error", "pass": False,
             "known": True}]
        job = self.prepare_publish(structure=structure)
        self.publish_capture("ver-002", ago=10)
        self.read_capture("ver-002", "ver-002", ago=9)
        result = deliver.record(self.store, job["id"])
        self.assertEqual([d["rule"] for d in result["debt_removed"]], ["error-workflow"])
        self.assertEqual([d["rule"] for d in debt.load(self.client.dir, "sales")["findings"]], ["overview-note"])

    def test_record_refuses_wait_and_hold(self):
        job = self.make_job()
        self.write_gate(job, {"main": sd.make_export()})
        with self.assertRaises(Refused):
            deliver.record(self.store, job["id"])
        self.approve(job)
        with self.assertRaises(Refused) as cm:
            deliver.record(self.store, job["id"])
        self.assertIn("deliver hold", cm.exception.fix)

    def test_cli_record(self):
        job = self.prepare_publish()
        self.publish_capture("ver-002", ago=10)
        self.read_capture("ver-002", "ver-002", ago=9)
        code, out, _ = support.run_main(["deliver", "record", job["id"]], self.client.dir)
        self.assertEqual(code, 0, out)
        self.assertEqual(out["delivery"], "published")


class OtherEndingsTest(sd.DeliverCase):
    def test_record_in_a_flow_that_changes_n8n(self):
        self.set_agent(status="live")
        job = self.make_job()
        self.write_exports(job, {"main": sd.make_export(version="ver-001", active="ver-001")}, "live")
        self.write_gate(job, {"main": sd.make_export(version="ver-002", active="ver-001")})
        self.approve(job)
        result = deliver.record(self.store, job["id"])
        self.assertEqual(result["action"], "record")
        self.assertEqual(result["delivery"], "recorded")
        [release] = releases.read(self.agent_dir)
        self.assertEqual(release["kind"], "record")
        self.assertIsNotNone(releases.load_snapshot(self.agent_dir, release, "main"))
        self.assertEqual(self.agent()["workflows"][0]["published_version"], None)
        self.assertEqual(self.reload(job)["delivery"], "recorded")

    def test_record_in_a_flow_that_does_not_change_n8n(self):
        job = self.make_job("review", title="Audit the agent")
        self.write_gate(job, {"main": sd.make_export()}, mode="audit", risk="unknown")
        result = deliver.record(self.store, job["id"])
        self.assertEqual(result["delivery"], "recorded")
        self.assertIsNone(result["release"])
        self.assertEqual(releases.read(self.agent_dir), [])

    def test_hold(self):
        job = self.make_job()
        self.write_gate(job, {"main": sd.make_export()})
        self.approve(job)
        result = deliver.hold(self.store, job["id"])
        self.assertEqual(result["delivery"], "held")
        [release] = releases.read(self.agent_dir)
        self.assertEqual(release["kind"], "held")
        self.assertEqual(releases.load_snapshot(self.agent_dir, 1, "main")["version_id"], "ver-002")
        self.assertEqual(self.agent()["status"], "ready")
        self.assertEqual(self.reload(job)["delivery"], "held")
        deliver.hold(self.store, job["id"])
        self.assertEqual(len(releases.read(self.agent_dir)), 1)

    def test_hold_refused_when_the_action_is_not_hold(self):
        self.channel_ready()
        job = self.make_job()
        self.write_gate(job, {"main": sd.make_export()})
        self.approve(job)
        with self.assertRaises(Refused) as cm:
            deliver.hold(self.store, job["id"])
        self.assertEqual(cm.exception.details.get("action"), "publish")

    def adopt_job(self):
        job = self.make_job("adopt", title="Adopt the agent")
        return job

    def test_adopt_published(self):
        job = self.adopt_job()
        live = sd.make_export(version="ver-001", active="ver-001", variant=1)
        self.write_exports(job, {"main": live}, "live")
        structure = [{"rule": "error-workflow", "workflow": "main", "node": None, "severity": "error", "pass": False},
                     {"rule": "overview-note", "workflow": "main", "node": None, "severity": "warning", "pass": False}]
        self.write_gate(job, {"main": sd.make_export(version="ver-002", active="ver-001")}, mode="audit",
                        risk="unknown", structure=structure)
        self.assertEqual(deliver.plan(self.store, job["id"])["action"], "wait-for-human")
        self.approve(job)
        self.assertEqual(deliver.plan(self.store, job["id"])["action"], "record")
        result = deliver.record(self.store, job["id"])
        [release] = releases.read(self.agent_dir)
        self.assertEqual((release["n"], release["kind"]), (1, "adopted"))
        self.assertEqual(release["workflows"]["main"]["sha256"], live["sha256"])
        self.assertEqual(releases.load_snapshot(self.agent_dir, 1, "main")["version_id"], "ver-001")
        agent = self.agent()
        self.assertEqual((agent["status"], agent["adopted"]), ("live", True))
        self.assertEqual(agent["workflows"][0]["published_version"], "ver-001")
        findings = read_json(self.agent_dir / "debt.json")["findings"]
        self.assertEqual([(f["rule"], f["job"]) for f in findings], [("error-workflow", job["id"])])
        self.assertEqual(result["delivery"], "recorded")
        deliver.record(self.store, job["id"])
        self.assertEqual(len(releases.read(self.agent_dir)), 1)

    def test_adopt_unpublished(self):
        job = self.adopt_job()
        structure = [{"rule": "caller-policy", "workflow": "main", "node": None, "severity": "error", "pass": False}]
        self.write_gate(job, {"main": sd.make_export()}, mode="audit", risk="unknown", structure=structure)
        self.approve(job)
        result = deliver.record(self.store, job["id"])
        self.assertIsNone(result["release"])
        self.assertEqual(releases.read(self.agent_dir), [])
        self.assertEqual(self.agent()["status"], "draft")
        self.assertEqual([f["rule"] for f in read_json(self.agent_dir / "debt.json")["findings"]], ["caller-policy"])
        self.assertEqual(self.reload(job)["delivery"], "recorded")

    def test_rollback_ending(self):
        first = sd.make_export(version="ver-001", active="ver-001")
        second = sd.make_export(version="ver-003", active="ver-003", variant=1)
        self.release({"main": first})
        self.release({"main": second})
        self.set_agent(status="live")
        self.set_published("main", "ver-003")
        job = self.make_job("rollback", title="Return to release one", stage="understand")
        rollback.plan(self.store, job["id"])
        with self.store.mutate(job["id"]) as data:
            data["stage"] = "deliver"
        job = self.reload(job)
        self.write_exports(job, {"main": second}, "live")
        self.write_gate(job, {"main": sd.make_export(version="ver-004", active="ver-003")}, mode="restore",
                        risk="unknown")
        self.approve(job)
        plan = deliver.plan(self.store, job["id"])
        self.assertEqual(plan["publish"], [{"key": "main", "workflow_id": sd.WF, "version_id": "ver-004"}])
        self.publish_capture("ver-004", ago=10)
        self.read_capture("ver-004", "ver-004", ago=9)
        result = deliver.record(self.store, job["id"])
        release = releases.last(self.agent_dir)
        self.assertEqual((release["n"], release["kind"], release["returns_to"]), (3, "rollback", 1))
        self.assertIsNone(release["gate"]["scenarios"])
        self.assertEqual(result["delivery"], "published")
        self.assertEqual(self.agent()["workflows"][0]["published_version"], "ver-004")

    def test_publishing_the_second_workflow_keeps_the_plan(self):
        """Publishing one workflow does not change the plan for the next (the guard depends on it)."""
        self.add_workflow("errors", "error", sd.WF_ERR)
        self.channel_ready()
        job = self.make_job()
        self.write_gate(job, {"main": sd.make_export(), "errors": sd.make_export("errors", sd.WF_ERR, "err-002")})
        self.approve(job)
        before = deliver.plan(self.store, job["id"])["publish"]
        self.publish_capture("err-002", ago=10, workflow_id=sd.WF_ERR)
        self.read_capture("err-003", "err-002", ago=9, workflow_id=sd.WF_ERR)
        self.assertEqual(deliver.plan(self.store, job["id"])["publish"], before)
        self.publish_capture("ver-002", ago=8)
        self.read_capture("ver-002", "ver-002", ago=7)
        result = deliver.record(self.store, job["id"])
        self.assertEqual([p["key"] for p in result["published"]], ["errors", "main"])


if __name__ == "__main__":
    unittest.main()
