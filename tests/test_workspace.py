"""Workspace and client resolution, init commands, agent init and bind, n8n bind and probe."""

from __future__ import annotations

import datetime as _dt
import json

import support
from agentfactory import agents, n8n, workspace
from agentfactory.errors import Refused, UsageError
from agentfactory.util import read_json, today, utc_now


class WorkspaceTests(support.WorkspaceTestCase):
    def test_find_root_walks_up(self):
        tw = self.make_workspace()
        client = tw.add_client()
        deep = client.dir / "context"
        self.assertEqual(workspace.find_root(deep), tw.root.resolve())
        self.assertIsNone(workspace.find_root(self.tmp))

    def test_open_workspace_outside_is_usage_error(self):
        with self.assertRaises(UsageError):
            workspace.open_workspace(None, cwd=self.tmp)

    def test_init_never_overwrites(self):
        tw = self.make_workspace(bind=False)
        again = workspace.init_workspace(tw.root, support.REPO, templates=support.TEMPLATES)
        self.assertTrue(again["already_initialized"])
        self.assertIn("agentfactory.json", again["kept"])
        self.assertTrue((tw.root / "clients").is_dir())

    def test_templates_root_override_and_env(self):
        self.assertEqual(workspace.templates_root(None, self.tmp), self.tmp)
        with support.mock_env({workspace.TEMPLATES_ENV: str(support.TEMPLATES)}):
            self.assertEqual(workspace.templates_root(None), support.TEMPLATES)
        with support.mock_env({workspace.TEMPLATES_ENV: None}):
            self.assertEqual(workspace.templates_root(support.REPO), support.REPO / "templates")

    def test_client_init_fills_identity_and_stamps(self):
        tw = self.make_workspace()
        result = workspace.init_client(tw.ws, "Demo Shop", support.REPO, templates=support.TEMPLATES)
        self.assertEqual(result["client"], "demo-shop")
        project = read_json(tw.root / "clients" / "demo-shop" / "project.json")
        self.assertEqual((project["name"], project["slug"], project["language"]), ("Demo Shop", "demo-shop", "en"))
        self.assertIn("context/business.md", result["last_reviewed_set"])
        text = (tw.root / "clients" / "demo-shop" / "context" / "business.md").read_text(encoding="utf-8")
        # ``last_reviewed`` is the owner's local day (util.today), not the UTC date.
        self.assertIn(f"last_reviewed: {today().isoformat()}", text)
        with self.assertRaises(Refused):
            workspace.init_client(tw.ws, "Demo Shop", support.REPO, templates=support.TEMPLATES)

    def test_resolve_client(self):
        tw = self.make_workspace()
        with self.assertRaises(UsageError):
            workspace.resolve_client(tw.ws, cwd=tw.root)  # no clients
        first = tw.add_client("Demo Shop", "demo-shop")
        self.assertEqual(workspace.resolve_client(tw.ws, cwd=tw.root).slug, "demo-shop")  # the only one
        tw.add_client("Other Shop", "other-shop")
        with self.assertRaises(UsageError) as ctx:
            workspace.resolve_client(tw.ws, cwd=tw.root)
        self.assertEqual(ctx.exception.details.get("clients"), ["demo-shop", "other-shop"])
        self.assertEqual(workspace.resolve_client(tw.ws, cwd=first.dir / "context").slug, "demo-shop")
        self.assertEqual(workspace.resolve_client(tw.ws, "other-shop", cwd=first.dir).slug, "other-shop")
        with self.assertRaises(Exception):
            workspace.resolve_client(tw.ws, "missing", cwd=tw.root)

    def test_client_instance_label(self):
        tw = self.make_workspace()
        client = tw.add_client()
        self.assertEqual(client.instance_label, "main")
        self.assertEqual(client.instance["connector_prefix"], support.PREFIX)


class AgentTests(support.WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        self.tw = self.make_workspace()
        self.client = self.tw.add_client()

    def test_init_agent(self):
        result = self.tw.add_agent(self.client, "sales")
        folder = self.client.agent_dir("sales")
        agent = read_json(folder / "agent.json")
        self.assertEqual((agent["slug"], agent["name"], agent["archetype"]), ("sales", "Sales", "customer-chat"))
        self.assertFalse((folder / "base.json").exists())
        for name in ("debt.json", "releases.jsonl"):
            self.assertTrue((folder / name).is_file())
        for sub in ("prompts/tools", "data/migrations", "tests/fixtures", "snapshots"):
            self.assertTrue((folder / sub).is_dir(), sub)
        self.assertEqual(result["problems"], [])  # null ai fields, {} controls and null test_door are fine
        with self.assertRaises(Refused):
            self.tw.add_agent(self.client, "sales")
        with self.assertRaises(UsageError):
            self.tw.add_agent(self.client, "Bad Slug")
        with self.assertRaises(UsageError):
            self.tw.add_agent(self.client, "x", archetype="robot")

    def test_base_ids_read_at_run_time(self):
        self.assertEqual(agents.base_ids(support.TEMPLATES, "customer-chat"), ["handoff-on-request", "admits-unknown"])
        self.assertEqual(agents.base_ids(support.TEMPLATES, "other"), [])
        self.assertIsNone(agents.base_ids(support.TEMPLATES, "missing"))

    def test_resolve_pointer(self):
        doc = {"a": {"b/c": [10, {"~k": 2}]}}
        self.assertEqual(agents.resolve_pointer(doc, "/a/b~1c/1/~0k"), (True, 2))
        self.assertEqual(agents.resolve_pointer(doc, ""), (True, doc))
        self.assertEqual(agents.resolve_pointer(doc, "/a/missing")[0], False)
        self.assertEqual(agents.resolve_pointer(doc, "/a/b~1c/9")[0], False)

    def test_bind_refused_without_capture(self):
        self.tw.add_agent(self.client, "sales")
        with self.assertRaises(Refused) as ctx:
            agents.bind_workflow(self.client, "sales", "main", "main", "wfDemo001")
        self.assertIn("No capture", ctx.exception.message)

    def test_bind_refused_with_failed_capture(self):
        self.tw.add_agent(self.client, "sales")
        self.tw.capture("get_workflow_details", ok=False)
        with self.assertRaises(Refused):
            agents.bind_workflow(self.client, "sales", "main", "main", "wfDemo001")

    def test_bind_with_capture_and_conflicts(self):
        self.tw.add_agent(self.client, "sales")
        self.tw.add_agent(self.client, "support", archetype="other", name="Support")
        self.tw.capture("search_workflows")  # shows wfDemo001 and wfDemo002
        result = agents.bind_workflow(self.client, "sales", "main", "main", "wfDemo001")
        self.assertTrue(result["evidence"].startswith(".agentfactory/captures/"))
        self.assertEqual(agents.load_agent(self.client.dir, "sales")["workflows"][0]["id"], "wfDemo001")
        with self.assertRaises(Refused):  # managed by another agent
            agents.bind_workflow(self.client, "support", "main", "main", "wfDemo001")
        with self.assertRaises(Refused):  # key already bound to another id
            agents.bind_workflow(self.client, "sales", "main", "main", "wfDemo002")
        agents.bind_workflow(self.client, "sales", "errors", "error", "wfDemo002")
        self.assertEqual(sorted(agents.managed_workflows(self.tw.ws)), ["wfDemo001", "wfDemo002"])

    def test_bind_ignores_capture_of_other_instance(self):
        self.tw.add_agent(self.client, "sales")
        self.tw.capture("get_workflow_details", instance="elsewhere")
        with self.assertRaises(Refused):
            agents.bind_workflow(self.client, "sales", "main", "main", "wfDemo001")


class N8nTests(support.WorkspaceTestCase):
    def test_bind_validates_and_refuses_duplicate_prefix(self):
        tw = self.make_workspace(bind=False)
        n8n.bind(tw.ws, "main", support.PREFIX)
        with self.assertRaises(UsageError):
            n8n.bind(tw.ws, "x", "not-a-prefix")
        with self.assertRaises(Refused):
            n8n.bind(tw.ws, "second", support.PREFIX)
        self.assertEqual(tw.ws.bound_prefixes(), [support.PREFIX])
        self.assertEqual(tw.ws.instance_for_prefix(support.PREFIX), "main")

    def test_probe_requires_fresh_captures(self):
        tw = self.make_workspace(bind=False)
        n8n.bind(tw.ws, "main", support.PREFIX)
        with self.assertRaises(Refused) as ctx:
            n8n.probe(tw.ws, "main")
        self.assertEqual(sorted(ctx.exception.details["missing"]), ["list_credentials", "search_workflows"])
        old = utc_now() - _dt.timedelta(minutes=30)
        tw.capture("search_workflows", at=old)
        tw.capture("list_credentials", at=old)
        with self.assertRaises(Refused):
            n8n.probe(tw.ws, "main")
        now = utc_now()
        tw.capture("search_workflows", at=now - _dt.timedelta(minutes=2))
        tw.capture("list_credentials", at=now - _dt.timedelta(minutes=1))
        result = n8n.probe(tw.ws, "main", version="1.0", now=now)
        self.assertEqual(result["credential_types"], ["openAiApi", "postgres"])
        self.assertEqual(result["not_available_in_mcp"], ["wfDemo002"])
        stored = json.loads((tw.root / "agentfactory.json").read_text(encoding="utf-8"))["instances"]["main"]
        self.assertEqual(stored["probed_at"], result["probed_at"])
        self.assertEqual(stored["version"], "1.0")


if __name__ == "__main__":
    import unittest

    unittest.main()
