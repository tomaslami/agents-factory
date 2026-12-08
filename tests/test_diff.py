"""The diff: every change kind of SPEC 8.3, for workflows and for files."""

from __future__ import annotations

import support
import support_export as sx
from agentfactory import agents, baseline, diff
from agentfactory.errors import Refused
from agentfactory.util import atomic_write_json, atomic_write_text, read_json


def kinds(changes):
    return sorted((c["kind"], c["node"]) for c in changes)


def one(changes, kind, node=None):
    found = [c for c in changes if c["kind"] == kind and (node is None or c["node"] == node)]
    assert len(found) == 1, (kind, node, kinds(changes))
    return found[0]


def scenario(sid: str, slug: str, status: str = "active", then: int = 2, judge: int = 1) -> tuple[str, str]:
    checks = "\n".join(f"- replies_count: >={i + 1}" for i in range(then))
    questions = "\n".join(f"- Is answer {i + 1} polite?" for i in range(judge))
    text = (f"---\nid: {sid}\ntitle: Demo {slug}\nrules: []\ntags: [demo]\nlevel: behavior\nstatus: {status}\n---\n"
            f"## Given\nA new customer.\n\n## When\n- user: \"Hello\"\n\n## Then\n{checks}\n\n## Judge\n{questions}\n")
    return f"{sid}-{slug}.md", text


class CompareExportsTests(sx.ExportCase):
    def compare(self, fn=None, settings=None, groups=None):
        base = sx.make_export(version="ver-001")
        nodes, conns = sx.mutated(fn or (lambda n, c: None))
        draft = sx.make_export(version="ver-002", nodes=nodes, conns=conns, settings=settings)
        if groups is not None:
            draft["node_groups"] = groups
        return diff.compare_exports(base, draft, "main")

    def test_identical(self):
        self.assertEqual(self.compare(), [])

    def test_node_added_and_removed(self):
        def fn(nodes, conns):
            nodes.append(sx.node("Log", id_="n99", position=(1800, -100)))
            nodes.remove(sx.find(nodes, "Format"))
            conns["Capture"] = {"main": [[{"node": "Log", "type": "main", "index": 0}]]}
        changes = self.compare(fn)
        added = one(changes, "node-added", "Log")
        self.assertEqual((added["workflow"], added["file"], added["detail"]["node_id"]), ("main", None, "n99"))
        self.assertEqual(one(changes, "node-removed", "Format")["detail"]["node_id"], "n13")
        self.assertEqual(one(changes, "connection-added", "Capture")["detail"]["to"], "Log")
        self.assertEqual(one(changes, "connection-removed", "Capture")["detail"]["to"], "Format")

    def test_rename_keeps_connections(self):
        def fn(nodes, conns):
            sx.find(nodes, "Format")["name"] = "Format reply"
            conns["Capture"]["main"][0][0]["node"] = "Format reply"
        changes = self.compare(fn)
        self.assertEqual(kinds(changes), [("node-renamed", "Format reply")])
        self.assertEqual(changes[0]["detail"]["from"], "Format")

    def test_moved_parameters_type_version_settings_notes(self):
        def fn(nodes, conns):
            sx.find(nodes, "Format")["position"] = [1700, -50]
            sx.find(nodes, "Agent")["parameters"]["options"]["systemMessage"] = "Changed."
            sx.find(nodes, "Config: Hours")["parameters"]["closed"] = "sunday"
            sx.find(nodes, "Has order?")["typeVersion"] = 2
            sx.find(nodes, "Send reply")["retryOnFail"] = True
            sx.find(nodes, "Capture")["notes"] = "Captures the reply."
            sx.find(nodes, "Overview")["parameters"]["content"] = "## Entry\nRewritten."
        changes = self.compare(fn)
        self.assertEqual(kinds(changes), sorted([
            ("node-moved", "Format"), ("node-parameters", "Agent"), ("node-parameters", "Config: Hours"),
            ("node-type-version", "Has order?"), ("node-settings", "Send reply"), ("notes", "Capture"),
            ("notes", "Overview")]))
        self.assertEqual(one(changes, "node-parameters", "Agent")["detail"]["pointers"], ["/options/systemMessage"])
        self.assertEqual(one(changes, "node-parameters", "Config: Hours")["detail"]["pointers"], ["/closed"])
        self.assertEqual(one(changes, "node-settings")["detail"]["keys"], ["retryOnFail"])
        self.assertEqual(one(changes, "node-type-version")["detail"]["version_after"], 2)
        self.assertTrue(one(changes, "notes", "Overview")["detail"]["sticky"])

    def test_credentials(self):
        def fn(nodes, conns):
            sx.find(nodes, "Model")["credentials"]["openAiApi"]["id"] = "cred-0009"
            sx.find(nodes, "Send reply").pop("credentials")
            sx.find(nodes, "Format")["credentials"] = {"postgres": {"id": "cred-0003", "name": "Demo db"}}
        changes = self.compare(fn)
        self.assertEqual(one(changes, "node-credentials", "Model")["detail"]["swapped"], ["openAiApi"])
        self.assertEqual(one(changes, "node-credentials", "Send reply")["detail"]["removed"], ["httpHeaderAuth"])
        self.assertEqual(one(changes, "node-credentials", "Format")["detail"]["added"], ["postgres"])

    def test_connections(self):
        def fn(nodes, conns):
            conns["Is test?"]["main"][1] = []
            conns["Format"] = {"main": [[{"node": "Send reply", "type": "main", "index": 0}]]}
        changes = self.compare(fn)
        self.assertEqual(kinds(changes), [("connection-added", "Format"), ("connection-removed", "Is test?")])
        self.assertEqual(one(changes, "connection-removed")["detail"]["output"], 1)

    def test_workflow_settings_and_groups(self):
        settings = sx.base_settings()
        settings["timezone"] = "UTC"
        settings.pop("executionTimeout")
        settings["errorWorkflow"] = "wfError02"
        changes = self.compare(settings=settings, groups=[{"name": "Entry", "nodes": ["n01"]}])
        self.assertEqual(one(changes, "workflow-settings")["detail"]["keys"],
                         ["errorWorkflow", "executionTimeout", "timezone"])
        self.assertTrue(one(changes, "notes")["detail"]["node_groups"])

    def test_sticky_added_is_notes(self):
        changes = self.compare(lambda n, c: n.append(sx.node("Note 2", sx.STICKY, "n98", (0, 600), {"content": "x"})))
        self.assertEqual(kinds(changes), [("notes", "Note 2")])

    def test_fallback_to_name(self):
        base_nodes = [{k: v for k, v in n.items() if k != "id"} for n in sx.base_nodes()]
        draft_nodes = [{k: v for k, v in n.items() if k != "id"} for n in sx.base_nodes()]
        draft_nodes[3]["parameters"] = {"value": "other"}
        base = sx.make_export(nodes=base_nodes)
        draft = sx.make_export(nodes=draft_nodes)
        self.assertEqual(kinds(diff.compare_exports(base, draft, "main")),
                         [("node-parameters", draft_nodes[3]["name"])])

    def test_empty_baseline_adds_everything(self):
        draft = sx.make_export()
        changes = diff.compare_exports(None, draft, "main")
        self.assertEqual(len([c for c in changes if c["kind"] == "node-added"]), len(sx.base_nodes()) - 1)
        self.assertEqual(len([c for c in changes if c["kind"] == "notes"]), 1)
        self.assertEqual(len([c for c in changes if c["kind"] == "connection-added"]), 14)
        self.assertEqual(len([c for c in changes if c["kind"] == "connection-removed"]), 0)
        settings = one(changes, "workflow-settings")
        self.assertEqual(settings["detail"]["keys"], sorted(sx.base_settings()))
        # Never released: the settings are new with the workflow.
        self.assertTrue(settings["detail"]["new_workflow"])

    def test_changed_pointers(self):
        self.assertEqual(diff.changed_pointers({"a": {"b/c": 1, "d": [1, 2]}}, {"a": {"b/c": 2, "d": [1, 3]}}),
                         ["/a/b~1c", "/a/d/1"])
        self.assertEqual(diff.changed_pointers({"l": [1]}, {"l": [1, 2]}), ["/l"])
        self.assertEqual(diff.changed_pointers(1, 1.0), ["/"])


class FileChangeTests(sx.ExportCase):
    def prepare(self):
        folder = self.agent_dir
        for sid, slug, status in (("SC-010", "weaken", "active"), ("SC-011", "retire", "active"),
                                  ("SC-012", "remove", "active"), ("SC-013", "grow", "active"),
                                  ("SC-014", "unrecorded", "active"), ("SC-015", "draft-to-active", "draft")):
            name, text = scenario(sid, slug, status)
            self.tw.write_scenario(self.client, "sales", name, text)
        atomic_write_text(folder / "prompts" / "tools" / "search_catalog.md", "Searches the demo catalog.\n")
        atomic_write_text(folder / "data" / "schema.sql", "create table demo (id int);\n")
        atomic_write_text(folder / "tests" / "fixtures" / "old.json", "{}\n")
        atomic_write_text(folder / "tests" / "judge-labels.jsonl", "")
        self.tw.add_rule(self.client, 1)
        self.tw.add_decision(self.client, 1)

    def edit(self):
        folder = self.agent_dir
        atomic_write_text(folder / "prompts" / "system.md", "You are a changed demo assistant.\n")
        atomic_write_text(folder / "prompts" / "tools" / "search_catalog.md", "Searches better.\n")
        atomic_write_text(folder / "data" / "schema.sql", "create table demo (id int, name text);\n")
        atomic_write_text(folder / "tests" / "fixtures" / "new.json", "{\"a\": 1}\n")
        (folder / "tests" / "fixtures" / "old.json").unlink()
        atomic_write_text(folder / "tests" / "judge-labels.jsonl", '{"scenario": "SC-010", "q": 1}\n')
        atomic_write_text(folder / "design.md", "# Design\n\nChanged.\n")
        for sid, slug, status, then, judge in (("SC-010", "weaken", "active", 1, 1), ("SC-011", "retire", "retired", 2, 1),
                                               ("SC-013", "grow", "active", 3, 1), ("SC-014", "unrecorded", "active", 3, 1),
                                               ("SC-015", "draft-to-active", "active", 2, 1), ("SC-020", "new", "draft", 1, 1)):
            name, text = scenario(sid, slug, status, then, judge)
            self.tw.write_scenario(self.client, "sales", name, text)
        (folder / "tests" / "SC-012-remove.md").unlink()
        rule = next((self.client.dir / "rules").glob("BR-001-*.md"))
        atomic_write_text(rule, rule.read_text(encoding="utf-8") + "\nMore.\n")
        decision = next((self.client.dir / "decisions").glob("0001-*.md"))
        atomic_write_text(decision, decision.read_text(encoding="utf-8") + "\nMore.\n")
        base = baseline.load(self.job_dir)
        base["scenarios"].pop("agents/sales/tests/SC-014-unrecorded.md")
        atomic_write_json(baseline.path_for(self.job_dir), base)

    def file_changes(self):
        return diff.file_changes(self.client.dir, baseline.load(self.job_dir), "sales")

    def test_every_file_kind(self):
        self.edit()
        changes = self.file_changes()
        by_file = {}
        for c in changes:
            by_file.setdefault(c["file"], []).append(c)
        a = "agents/sales/"
        expect = {
            a + "prompts/system.md": "prompt-file", a + "prompts/tools/search_catalog.md": "tool-file",
            a + "data/schema.sql": "data-file", a + "tests/judge-labels.jsonl": "labels-file",
            a + "design.md": "design-file",
        }
        for path, kind in expect.items():
            self.assertEqual([c["kind"] for c in by_file[path]], [kind], path)
        self.assertEqual(by_file[next(p for p in by_file if p.startswith("rules/"))][0]["kind"], "rule-file")
        self.assertEqual(by_file[next(p for p in by_file if p.startswith("decisions/"))][0]["kind"], "decision-file")
        scenarios = {c["file"].rsplit("/", 1)[-1]: c["detail"]["change"] for c in changes if c["kind"] == "scenario-file"
                     and not c["detail"]["fixture"]}
        self.assertEqual(scenarios, {"SC-010-weaken.md": "weakened", "SC-011-retire.md": "retired",
                                     "SC-012-remove.md": "removed", "SC-013-grow.md": "changed",
                                     "SC-014-unrecorded.md": "weakened", "SC-015-draft-to-active.md": "changed",
                                     "SC-020-new.md": "added"})
        fixtures = {c["file"].rsplit("/", 1)[-1]: c["detail"]["change"] for c in changes if c["kind"] == "scenario-file"
                    and c["detail"]["fixture"]}
        self.assertEqual(fixtures, {"new.json": "added", "old.json": "removed"})
        self.assertNotIn("labels-file", [c["kind"] for c in changes if c["file"].endswith(".md")])

    def test_policy_files(self):
        project = read_json(self.client.dir / "project.json")
        project["publish"]["auto_publish_risks"] = ["green", "yellow"]
        atomic_write_json(self.client.dir / "project.json", project)
        atomic_write_json(self.client.dir / "risk-map.json", {"schema_version": 1, "rules": [
            {"risk": "green", "nodes": ["*"], "reason": "Everything is green"}]})
        atomic_write_json(self.agent_dir / "debt.json", {"schema_version": 1, "findings": [{"rule": "x"}]})
        policy = sorted(c["file"] for c in self.file_changes() if c["kind"] == "policy-file")
        self.assertEqual(policy, ["agents/sales/debt.json", "project.json", "risk-map.json"])

    def test_releases_file_and_templates_are_not_changes(self):
        atomic_write_text(self.agent_dir / "releases.jsonl", '{"n": 1}\n')
        atomic_write_text(self.agent_dir / "tests" / "SC-000-template.md", "changed\n")
        self.assertEqual(self.file_changes(), [])

    def test_agent_declarations(self):
        data = agents.load_agent(self.client.dir, "sales")
        data["status"] = "live"  # written by deliveries: not a declaration
        data["entry"]["dedup"] = {"workflow": "main", "node": "Format"}
        data["ai"]["tools"][0]["effect"] = "write"
        data["ai"]["tools"].append({"name": "track_parcel", "workflow": "main", "node": "track_parcel",
                                    "effect": "read", "file": "prompts/tools/track_parcel.md",
                                    "parameter": "/toolDescription", "approval": None})
        data["ai"]["model_nodes"] = ["Model", "Backup model"]
        agents.save_agent(self.client.dir, "sales", data)
        self.release(agent_json=agents.load_agent(self.client.dir, "sales"))  # snapshot = current: nothing differs
        decls = [c for c in self.file_changes() if c["kind"] == "agent-declaration"]
        self.assertEqual([c["detail"]["area"] for c in decls], [None])
        data["name"] = "Renamed"
        data["test_door"]["gates"] = []
        agents.save_agent(self.client.dir, "sales", data)
        decls = [c["detail"] for c in self.file_changes() if c["kind"] == "agent-declaration"]
        self.assertEqual(sorted(d["area"] for d in decls), ["name", "test_door"])

    def test_agent_declarations_against_no_release(self):
        data = agents.load_agent(self.client.dir, "sales")
        data["ai"]["tools"][0]["approval"] = {"kind": "human-review", "node": "Approve"}
        agents.save_agent(self.client.dir, "sales", data)
        areas = {c["detail"]["area"] for c in self.file_changes() if c["kind"] == "agent-declaration"}
        self.assertTrue({"ai.tools", "entry.verify", "entry.tenant", "test_door", "ai.model_nodes"} <= areas)


class ComputeTests(sx.ExportCase):
    def test_refuses_without_draft_export(self):
        with self.assertRaises(Refused) as ctx:
            diff.compute(self.store, self.job)
        self.assertIn("export take --job", ctx.exception.fix)

    def test_against_last_release(self):
        base = sx.make_export(version="ver-001", active="ver-001")
        self.release(base)
        nodes = sx.base_nodes()
        sx.find(nodes, "Config: Hours")["parameters"]["hours"] = "8-20"
        sx.find(nodes, "Format")["position"] = [0, 900]
        draft = sx.make_export(version="ver-002", active="ver-001", nodes=nodes)
        self.write_draft(draft)
        atomic_write_text(self.agent_dir / "design.md", "# Design\n\nHours changed.\n")
        result = diff.compute(self.store, self.job["id"])
        self.assertEqual(set(result), {"changes", "counts", "workflows"})
        self.assertEqual(kinds(result["changes"]), [("design-file", None), ("node-moved", "Format"),
                                                    ("node-parameters", "Config: Hours")])
        self.assertEqual(result["counts"], {"nodes_changed": 1, "files_changed": 1})
        self.assertEqual(result["workflows"], {"main": {"baseline": True, "sha256_before": base["sha256"],
                                                        "sha256_after": draft["sha256"]}})

    def test_no_release_is_an_empty_baseline(self):
        self.write_draft(sx.make_export())
        result = diff.compute(self.store, self.job)
        self.assertFalse(result["workflows"]["main"]["baseline"])
        self.assertIsNone(result["workflows"]["main"]["sha256_before"])
        self.assertEqual(result["counts"]["nodes_changed"], len(sx.base_nodes()))

    def test_cli(self):
        code, out, _ = support.run_main(["diff", "--job", self.job["id"]], self.tw.root)
        self.assertEqual(code, 2)
        self.write_draft(sx.make_export())
        code, out, _ = support.run_main(["diff", "--job", self.job["id"]], self.tw.root)
        self.assertEqual(code, 0, out)
        self.assertIn("counts", out)
