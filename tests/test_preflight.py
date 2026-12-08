"""Context status, touch, and every preflight status."""

from __future__ import annotations

import datetime as _dt

import support
from agentfactory import context, preflight
from agentfactory.util import iso, utc_now

TODAY = _dt.date(2026, 12, 8)


class ContextTests(support.WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        self.tw = self.make_workspace()
        self.client = self.tw.add_client()

    def status(self, key):
        return context.evaluate(self.client.dir, key, self.client.project, TODAY)

    def test_statuses(self):
        self.assertEqual(self.status("business")["status"], "partial")  # template: _TODO_ under comments
        self.tw.fill_context(self.client, "business", status="draft", last_reviewed=TODAY)
        self.assertEqual(self.status("business")["status"], "draft")
        self.tw.fill_context(self.client, "business", status="confirmed", last_reviewed=TODAY)
        self.assertEqual(self.status("business")["status"], "present")
        self.tw.fill_context(self.client, "business", status="confirmed", last_reviewed=TODAY - _dt.timedelta(days=200))
        item = self.status("business")
        self.assertEqual(item["status"], "stale")
        self.tw.fill_context(self.client, "business", status="draft", last_reviewed=TODAY - _dt.timedelta(days=200))
        self.assertEqual(self.status("business")["flags"], ["draft", "stale"])
        (self.client.dir / "context" / "business.md").unlink()
        self.assertEqual(self.status("business")["status"], "missing")

    def test_unknown_entry_answers_empty_section(self):
        path = self.tw.fill_context(self.client, "status", last_reviewed=TODAY)
        text = path.read_text(encoding="utf-8").replace("Invented answer for known problems.", "_TODO_")
        path.write_text(text, encoding="utf-8")
        self.assertEqual(self.status("status")["status"], "partial")
        path.write_text(text.replace("unknown: []", "unknown: [known problems]"), encoding="utf-8")
        self.assertEqual(self.status("status")["status"], "present")

    def test_missing_heading_is_partial(self):
        path = self.tw.fill_context(self.client, "voice", last_reviewed=TODAY)
        path.write_text(path.read_text(encoding="utf-8").replace("## Tone", "## Mood"), encoding="utf-8")
        item = self.status("voice")
        self.assertEqual(item["status"], "partial")
        self.assertIn("Section 'Tone' is missing", item["problems"])

    def test_touch(self):
        self.tw.fill_context(self.client, "voice", status="draft", last_reviewed=TODAY - _dt.timedelta(days=400))
        context.touch(self.client, "voice", confirm=True, day=TODAY)
        item = self.status("voice")
        self.assertEqual((item["status"], item["last_reviewed"]), ("present", TODAY.isoformat()))


class PreflightTests(support.WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        self.tw = self.make_workspace()
        self.client = self.tw.add_client()
        self.flows = support.load_flows()

    def run_pf(self, work_type="bugfix", agent=None, now=None):
        return preflight.run(self.client, self.flows, work_type, agent, templates=support.TEMPLATES,
                             day=utc_now().date(), now=now)

    def items(self, report):
        return {it["key"]: it for it in report["items"]}

    def ready_client(self):
        for key in ("business", "audience", "operations", "systems", "voice", "status"):
            self.tw.fill_context(self.client, key)
        self.tw.add_rule(self.client, 1)
        self.tw.add_decision(self.client, 1)
        self.tw.add_agent(self.client, "sales")
        self.tw.bind_workflow(self.client, "sales")
        design = self.client.agent_dir("sales") / "design.md"
        design.write_text("# Design\n\n## Pipeline\nWebhook to agent.\n\n## Model\nOne model.\n\n## Tools\nNone.\n",
                          encoding="utf-8")

    def test_fresh_client_not_ready(self):
        report = self.run_pf()
        self.assertFalse(report["ready"])
        items = self.items(report)
        self.assertEqual(items["business"]["status"], "partial")
        self.assertEqual(items["rules"]["status"], "missing")  # BR-000 template is ignored
        self.assertEqual(items["decisions"]["status"], "missing")
        self.assertEqual(items["agent"]["status"], "missing")
        self.assertEqual(items["backup"]["status"], "missing")
        self.assertEqual(sorted(report["blocking"]), ["agent", "business"])
        self.assertIn("backup: no backup configured for this workspace", report["warnings"])
        self.assertTrue(report["questions"])

    def test_ready_bugfix(self):
        self.ready_client()
        report = self.run_pf(agent="sales")
        self.assertTrue(report["ready"], report["blocking"])
        items = self.items(report)
        self.assertEqual(items["agent"]["status"], "present")
        self.assertEqual(items["n8n"]["status"], "present")
        self.assertEqual(items["rules"]["status"], "present")
        self.assertEqual(items["scenarios"]["status"], "missing")  # not required for bugfix
        self.assertEqual(report["harness"]["base_scenarios_missing"], ["handoff-on-request", "admits-unknown"])

    def test_agent_partial_without_workflow_or_design(self):
        self.tw.add_agent(self.client, "sales")
        item = self.items(self.run_pf(agent="sales"))["agent"]
        self.assertEqual(item["status"], "partial")
        self.assertTrue(any("No workflow is bound" in p for p in item["problems"]))
        self.assertTrue(any("design.md" in p for p in item["problems"]))

    def test_n8n_statuses(self):
        now = utc_now()
        items = self.items(self.run_pf(now=now))
        self.assertEqual(items["n8n"]["status"], "present")
        config = self.tw.ws.config
        config["instances"]["main"]["probed_at"] = iso(now - _dt.timedelta(hours=30))
        self.tw.ws.save_config()
        self.tw.ws.reload()
        self.assertEqual(self.items(self.run_pf(now=now))["n8n"]["status"], "stale")
        config = self.tw.ws.config
        config["instances"]["main"]["probed_at"] = None
        self.tw.ws.save_config()
        self.tw.ws.reload()
        self.assertEqual(self.items(self.run_pf(now=now))["n8n"]["status"], "stale")
        config = self.tw.ws.config
        config["instances"] = {}
        self.tw.ws.save_config()
        self.tw.ws.reload()
        report = self.run_pf(now=now)
        self.assertEqual(self.items(report)["n8n"]["status"], "missing")
        self.assertIn("n8n", report["blocking"])

    def test_rules_partial(self):
        path = self.tw.add_rule(self.client, 1)
        path.write_text(path.read_text(encoding="utf-8").replace("status: active", "status: maybe"), encoding="utf-8")
        self.assertEqual(self.items(self.run_pf())["rules"]["status"], "partial")

    def test_draft_and_stale_warn_but_do_not_block(self):
        self.ready_client()
        self.tw.fill_context(self.client, "business", status="draft")
        report = self.run_pf(agent="sales")
        self.assertTrue(report["ready"])
        self.assertIn("business: draft", report["warnings"])
        self.tw.fill_context(self.client, "business", last_reviewed=utc_now().date() - _dt.timedelta(days=365))
        report = self.run_pf(agent="sales")
        self.assertTrue(report["ready"])
        self.assertIn("business: stale", report["warnings"])

    def test_customer_facing_requires_audience_and_voice(self):
        self.ready_client()
        (self.client.dir / "context" / "voice.md").unlink()
        report = self.run_pf("enhancement", agent="sales")
        self.assertIn("voice", report["blocking"])
        self.assertTrue(self.items(report)["voice"]["required"])

    def test_scenarios_channel_credentials_test_door(self):
        self.ready_client()
        report = self.run_pf("go-live", agent="sales")
        items = self.items(report)
        for key in ("scenarios", "test-door"):
            self.assertEqual(items[key]["status"], "missing", key)
        self.assertEqual(items["channel"]["status"], "partial")
        self.assertEqual(items["credentials"]["status"], "present")
        self.assertTrue({"scenarios", "test-door", "channel"} <= set(report["blocking"]))
        folder = self.client.agent_dir("sales")
        from agentfactory.agents import load_agent, save_agent

        agent = load_agent(self.client.dir, "sales")
        agent["credentials_required"] = ["openAiApi", "slackApi"]
        agent["test_door"] = {"workflow_key": "main"}
        save_agent(self.client.dir, "sales", agent)
        (folder / "go-live.md").write_text("---\nstatus: confirmed\n---\n<!-- - [ ] guidance -->\n- [x] done\n",
                                           encoding="utf-8")
        path = folder / "tests" / "SC-001-handoff-on-request.md"
        path.write_text(path.read_text(encoding="utf-8").replace("status: draft", "status: active"), encoding="utf-8")
        items = self.items(self.run_pf("go-live", agent="sales"))
        self.assertEqual(items["scenarios"]["status"], "present")
        self.assertEqual(items["test-door"]["status"], "present")
        self.assertEqual(items["channel"]["status"], "present")
        self.assertEqual(items["credentials"]["status"], "partial")
        self.assertIn("slackApi", items["credentials"]["problems"][0])

    def test_agent_required_without_flag(self):
        item = self.items(self.run_pf("bugfix"))["agent"]
        self.assertEqual((item["status"], item["required"]), ("missing", True))
        item = self.items(self.run_pf("decision"))["agent"]
        self.assertEqual((item["status"], item["required"]), ("missing", False))

    def test_bootstrap_never_blocks(self):
        report = self.run_pf("new-client")
        self.assertTrue(report["ready"])
        self.assertTrue(report["discovery"])
        self.assertTrue(report["questions"])

    def test_not_initialized_and_cli(self):
        self.assertFalse(preflight.not_initialized("bugfix")["initialized"])
        code, out, _ = support.run_main(["preflight", "--type", "bugfix"], self.tmp)
        self.assertEqual(code, 2)
        self.assertFalse(out["initialized"])
        code, out, _ = support.run_main(["preflight", "--type", "new-client"], self.client.dir)
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    import unittest

    unittest.main()
