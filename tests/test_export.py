"""Exports (start, draft, live, staleness, dirty draft, freshness, outline) and releases."""

from __future__ import annotations

import support
import support_export as sx
from agentfactory import export, jobs, releases
from agentfactory.errors import AFError, Refused, UsageError
from agentfactory.util import read_jsonl

EXPORT_KEYS = {"v", "workflow_id", "key", "name", "as", "version_id", "active_version_id", "nodes", "connections",
               "node_groups", "settings", "sha256", "settings_sha256", "captured_at", "capture"}


class ContentHashTests(sx.ExportCase):
    def test_hash_is_content_only(self):
        a = sx.make_export(version="ver-001")
        b = sx.make_export(version="ver-009", nodes=list(reversed(sx.base_nodes())))
        self.assertEqual(a["sha256"], b["sha256"])  # same content, other version id and node order
        self.assertEqual(a["sha256"], export.content_hash(a["nodes"], a["connections"], a["node_groups"]))
        c = sx.make_export(settings={"executionOrder": "v1"})
        self.assertEqual(a["sha256"], c["sha256"])  # settings are hashed apart
        self.assertNotEqual(a["settings_sha256"], c["settings_sha256"])
        self.assertEqual(c["settings_sha256"], export.settings_hash({"executionOrder": "v1"}))
        nodes = sx.base_nodes()
        sx.find(nodes, "Format")["parameters"]["mode"] = "other"
        self.assertNotEqual(a["sha256"], sx.make_export(nodes=nodes)["sha256"])
        self.assertEqual([n["id"] for n in a["nodes"]], sorted(n["id"] for n in a["nodes"]))


class TakeTests(sx.ExportCase):
    def test_draft_export_format(self):
        ref = self.full(when=10, version="ver-002", active=None)
        report = export.take(self.store, self.job, "draft")
        data = export.load_export(self.job_dir, "main", "draft")
        self.assertEqual(set(data), EXPORT_KEYS)
        self.assertEqual((data["v"], data["workflow_id"], data["key"], data["as"], data["version_id"]),
                         (1, sx.WF, "main", "draft", "ver-002"))
        self.assertEqual(data["capture"], ref.rel)
        self.assertTrue(data["capture"].startswith(".agentfactory/captures/"))
        self.assertEqual(data["captured_at"], support.iso(sx.at(10)))
        self.assertEqual(data["sha256"], export.content_hash(data["nodes"], data["connections"], data["node_groups"]))
        self.assertEqual(report["exports"][0]["path"], "raw/export-main-draft.json")
        self.assertEqual(report["live"], [])
        self.assertFalse(export.export_path(self.job_dir, "main", "live").exists())

    def test_newest_full_capture_wins(self):
        self.full(when=1, version="ver-001")
        self.light("ver-002", when=2)  # an execution-level read is not an export source...
        self.full(when=3, version="ver-002")  # ...the newer full one is
        export.take(self.store, self.job, "draft")
        self.assertEqual(export.load_export(self.job_dir, "main", "draft")["version_id"], "ver-002")

    def test_missing_capture_names_the_call(self):
        with self.assertRaises(Refused) as ctx:
            export.take(self.store, self.job, "draft")
        self.assertIn('get_workflow_details with {"workflowId": "wfDemo001", "detailLevel": "full"}',
                      ctx.exception.message)
        self.light("ver-002", when=1)
        with self.assertRaises(Refused):
            export.take(self.store, self.job, "draft")  # level execution has no nodes
        self.tw.capture("get_workflow_details", {"workflowId": sx.WF}, sx.workflow_response(), at=sx.at(2), ok=False)
        with self.assertRaises(Refused):
            export.take(self.store, self.job, "draft")  # a failed call does not count
        self.assertFalse(export.export_path(self.job_dir, "main", "draft").exists())

    def test_no_agent_or_workflows(self):
        other = jobs.create(self.store, "decision", "Pick a tool", weight="standard")
        with self.assertRaises(Refused):
            export.take(self.store, other, "draft")
        self.tw.add_agent(self.client, "empty")
        job = jobs.create(self.store, "enhancement", "Empty agent", agent="empty", weight="standard")
        with self.assertRaises(Refused) as ctx:
            export.take(self.store, job, "draft")
        self.assertIn("no bound workflow", ctx.exception.message)
        with self.assertRaises(UsageError):
            export.take(self.store, self.job, "live")

    def test_start_is_taken_once(self):
        self.full(when=1)
        report = export.take(self.store, self.job, "start")
        self.assertEqual(report["dirty_draft"], [])
        self.assertIsNone(report["release"])
        with self.assertRaises(Refused) as ctx:
            export.take(self.store, self.job["id"], "start")
        self.assertIn("taken once", ctx.exception.message)
        export.take(self.store, self.job, "draft")  # drafts can be taken again and again
        export.take(self.store, self.job, "draft")


class LiveTests(sx.ExportCase):
    def test_live_copy_when_published_version_is_the_draft(self):
        self.full(when=1, version="ver-002", active="ver-002")
        report = export.take(self.store, self.job, "draft")
        live = export.load_export(self.job_dir, "main", "live")
        draft = export.load_export(self.job_dir, "main", "draft")
        self.assertEqual(live["as"], "live")
        self.assertEqual({k: v for k, v in live.items() if k != "as"}, {k: v for k, v in draft.items() if k != "as"})
        self.assertEqual(len(report["live"]), 1)

    def test_live_from_version_capture(self):
        nodes = sx.base_nodes()
        sx.find(nodes, "Config: Hours")["parameters"]["hours"] = "10-17"
        self.version("ver-001", when=0, nodes=nodes)
        self.full(when=5, version="ver-002", active="ver-001", settings={"executionOrder": "v1", "timezone": "UTC"})
        export.take(self.store, self.job, "draft")
        live = export.load_export(self.job_dir, "main", "live")
        draft = export.load_export(self.job_dir, "main", "draft")
        self.assertEqual((live["version_id"], live["active_version_id"]), ("ver-001", "ver-001"))
        self.assertEqual(live["settings"], {"executionOrder": "v1", "timezone": "UTC"})  # from the full capture
        self.assertEqual(live["name"], "Demo chat")
        self.assertNotEqual(live["sha256"], draft["sha256"])
        self.assertEqual(sx.find(live["nodes"], "Config: Hours")["parameters"]["hours"], "10-17")
        self.assertIsNone(export.stale_reason(self.tw.ws, live))

    def test_missing_version_capture_refuses_everything(self):
        self.full(when=1, version="ver-002", active="ver-001")
        with self.assertRaises(Refused) as ctx:
            export.take(self.store, self.job, "draft")
        self.assertIn('get_workflow_version with {"workflowId": "wfDemo001", "versionId": "ver-001"}',
                      ctx.exception.message)
        self.assertFalse(export.export_path(self.job_dir, "main", "draft").exists())

    def test_unpublished_removes_old_live(self):
        self.full(when=1, version="ver-002", active="ver-002")
        export.take(self.store, self.job, "draft")
        self.assertTrue(export.export_path(self.job_dir, "main", "live").exists())
        self.full(when=2, version="ver-002", active=None)
        export.take(self.store, self.job, "draft")
        self.assertFalse(export.export_path(self.job_dir, "main", "live").exists())

    def test_live_staleness(self):
        self.full(when=1, version="ver-002", active="ver-002")
        export.take(self.store, self.job, "draft")
        live = export.load_export(self.job_dir, "main", "live")
        self.tw.capture("update_workflow", {"workflowId": sx.WF, "operations": [{"type": "addNode"}]}, at=sx.at(2))
        self.assertIsNone(export.stale_reason(self.tw.ws, live))  # a draft edit leaves production alone
        self.light("ver-003", when=3, active="ver-003")
        self.assertIn("published version ver-003", export.stale_reason(self.tw.ws, live))


class StalenessTests(sx.ExportCase):
    def take_draft(self):
        self.full(when=10, version="ver-002")
        export.take(self.store, self.job, "draft")
        return export.load_export(self.job_dir, "main", "draft")

    def test_fresh_export_is_not_stale(self):
        data = self.take_draft()
        self.assertIsNone(export.stale_reason(self.tw.ws, data))
        self.light("ver-002", when=20)  # same version: still current
        self.tw.capture("test_workflow", {"workflowId": sx.WF, "pinData": {}}, at=sx.at(21))  # a run changes nothing
        self.assertIsNone(export.stale_reason(self.tw.ws, data))

    def test_draft_changing_call_makes_it_stale(self):
        data = self.take_draft()
        self.tw.capture("update_workflow", {"workflowId": sx.WF, "operations": [{"type": "addNode"}]}, at=sx.at(20))
        self.assertIn("update_workflow", export.stale_reason(self.tw.ws, data))

    def test_settings_only_call_is_not_draft_changing(self):
        data = self.take_draft()
        self.tw.capture("update_workflow", {"workflowId": sx.WF, "operations": [{"type": "setWorkflowSettings"}]},
                        response={"success": True}, at=sx.at(20))
        self.assertIsNone(export.stale_reason(self.tw.ws, data))

    def test_newer_read_with_another_version(self):
        data = self.take_draft()
        self.light("ver-003", when=20)
        self.assertIn("ver-003", export.stale_reason(self.tw.ws, data))

    def test_older_captures_do_not_count(self):
        self.tw.capture("update_workflow", {"workflowId": sx.WF, "operations": [{"type": "addNode"}]}, at=sx.at(1))
        self.light("ver-001", when=2)
        data = self.take_draft()
        self.assertIsNone(export.stale_reason(self.tw.ws, data))

    def test_take_refuses_a_stale_read(self):
        self.full(when=10, version="ver-002")
        self.tw.capture("update_workflow", {"workflowId": sx.WF, "operations": [{"type": "addNode"}]}, at=sx.at(20))
        with self.assertRaises(Refused) as ctx:
            export.take(self.store, self.job, "draft")
        self.assertIn("stale", ctx.exception.message)
        self.full(when=30, version="ver-003")
        self.assertEqual(export.take(self.store, self.job, "draft")["exports"][0]["version_id"], "ver-003")


class FreshTests(sx.ExportCase):
    def test_confirm_fresh(self):
        self.full(when=10, version="ver-002")
        export.take(self.store, self.job, "draft")
        data = export.load_export(self.job_dir, "main", "draft")
        ok, why = export.confirm_fresh(self.tw.ws, data, now=sx.at(10 + 5 * 60))
        self.assertTrue(ok, why)
        ok, why = export.confirm_fresh(self.tw.ws, data, now=sx.at(10 + 16 * 60))
        self.assertFalse(ok)
        self.assertIn("older than 15 minutes", why)
        self.light("ver-002", when=15 * 60)  # a cheap fresh read confirms it again
        self.assertTrue(export.confirm_fresh(self.tw.ws, data, now=sx.at(16 * 60))[0])
        self.light("ver-009", when=16 * 60)  # an edit made in the n8n editor
        ok, why = export.confirm_fresh(self.tw.ws, data, now=sx.at(17 * 60))
        self.assertFalse(ok)
        self.assertIn("ver-009", why)

    def test_no_read_at_all(self):
        data = sx.make_export()
        ok, why = export.confirm_fresh(self.tw.ws, data, now=sx.at(0))
        self.assertFalse(ok)
        self.assertIn("detailLevel", why)


class DirtyDraftTests(sx.ExportCase):
    def test_dirty_when_start_differs_from_last_release(self):
        nodes = sx.base_nodes()
        sx.find(nodes, "Format")["parameters"]["mode"] = "edited outside the factory"
        self.release(sx.make_export(version="ver-001", active="ver-001"))
        self.full(when=1, version="ver-002", active="ver-001", nodes=nodes)
        self.version("ver-001", when=0)
        report = export.take(self.store, self.job, "start")
        self.assertEqual(report["dirty_draft"], ["main"])
        self.assertEqual(report["release"], 1)
        job = self.reload_job()
        self.assertEqual(job["dirty_draft"], ["main"])
        self.assertEqual(job["history"][-1]["event"], "dirty-draft")

    def test_clean_when_start_equals_last_release(self):
        self.release(sx.make_export(version="ver-001", active="ver-001"))
        self.full(when=1, version="ver-002", active="ver-002")  # other version id, same content
        report = export.take(self.store, self.job, "start")
        self.assertEqual(report["dirty_draft"], [])
        self.assertEqual(self.reload_job()["dirty_draft"], [])

    def test_held_release_counts_too(self):
        self.release(sx.make_export(version="ver-001"), kind="held")
        self.full(when=1, nodes=sx.base_nodes()[:5])
        self.assertEqual(export.take(self.store, self.job, "start")["dirty_draft"], ["main"])


class OutlineTests(sx.ExportCase):
    def test_outline(self):
        nodes = sx.base_nodes()
        sx.find(nodes, "Format")["parameters"]["header"] = "Bearer " + "a1B2c3D4" * 5
        sx.find(nodes, "Format")["parameters"]["long"] = "word " * 100
        sx.find(nodes, "Format")["notes"] = "Formats the reply."
        self.full(when=1, nodes=nodes)
        export.take(self.store, self.job, "draft")
        report = export.outline(self.store, self.job["id"], "draft")
        self.assertEqual(report["outlines"], [{"key": "main", "as": "draft", "path": "raw/outline-main.md"}])
        text = (self.job_dir / "raw" / "outline-main.md").read_text(encoding="utf-8")
        self.assertIn("### Entry", text)  # the sticky note's heading is the section
        entry = text.split("### Entry", 1)[1].split("###", 1)[0]
        self.assertIn("**Webhook**", entry)
        self.assertNotIn("**Format**", entry)
        self.assertIn("credentials: openAiApi", text)
        self.assertNotIn("cred-0001", text)
        self.assertNotIn("Demo key", text)
        self.assertNotIn("hook-0000", text)
        self.assertIn("[redacted]", text)
        self.assertNotIn("a1B2c3D4a1B2", text)
        self.assertIn("...", text)
        self.assertIn("note: Formats the reply.", text)
        self.assertIn("Webhook → Verify signature", text)
        self.assertIn("Is test? → Send reply [main 1]", text)
        self.assertIn("search_catalog → Agent [ai_tool 0]", text)
        self.assertIn("- errorWorkflow: wfError01", text)

    def test_outline_needs_the_export(self):
        with self.assertRaises(Refused) as ctx:
            export.outline(self.store, self.job, "start")
        self.assertIn("--as start", ctx.exception.fix)
        self.full(when=1, active=None)
        export.take(self.store, self.job, "draft")
        report = export.outline(self.store, self.job, "live")
        self.assertEqual((report["outlines"], report["unpublished"]), ([], ["main"]))


class CliTests(sx.ExportCase):
    def test_commands(self):
        code, out, _ = support.run_main(["export", "take", "--job", self.job["id"], "--as", "draft"], self.tw.root)
        self.assertEqual(code, 2)
        self.assertTrue(out["refused"])
        self.full(when=1)
        code, out, _ = support.run_main(["export", "take", "--job", self.job["id"], "--as", "start"], self.tw.root)
        self.assertEqual(code, 0, out)
        self.assertEqual(out["dirty_draft"], [])
        code, out, _ = support.run_main(["export", "outline", "--job", self.job["id"], "--as", "start"], self.tw.root)
        self.assertEqual(code, 0, out)
        self.assertTrue((self.job_dir / "raw" / "outline-main.md").is_file())


class ReleaseTests(sx.ExportCase):
    def test_read_write(self):
        self.assertEqual((releases.read(self.agent_dir), releases.last(self.agent_dir)), ([], None))
        self.assertEqual(releases.next_number(self.agent_dir), 1)
        self.assertEqual(releases.baseline_exports(self.agent_dir), {})
        self.assertEqual(releases.snapshot_dir(self.agent_dir, 7).name, "r007")
        first = self.release(kind="adopted")
        self.assertEqual((first["n"], first["snapshot"], first["kind"]), (1, "snapshots/r001", "adopted"))
        self.assertTrue(first["at"].endswith("Z"))
        changed = sx.make_export(version="ver-005", nodes=sx.base_nodes()[:4])
        second = self.release(changed, kind="record")
        self.assertEqual(second["n"], 2)
        self.assertEqual(releases.get(self.agent_dir, 1)["kind"], "adopted")
        self.assertEqual(releases.last(self.agent_dir)["n"], 2)
        self.assertEqual(releases.last(self.agent_dir, kinds=["adopted", "release"])["n"], 1)
        self.assertEqual(releases.load_snapshot(self.agent_dir, 2, "main")["version_id"], "ver-005")
        self.assertEqual(releases.load_snapshot(self.agent_dir, first, "main")["version_id"], "ver-001")
        self.assertIsNone(releases.load_snapshot(self.agent_dir, 1, "../agent"))
        self.assertEqual(releases.snapshot_agent(self.agent_dir, 1)["slug"], "sales")
        self.assertEqual(releases.baseline_exports(self.agent_dir)["main"]["sha256"], changed["sha256"])
        lines = read_jsonl(self.agent_dir / "releases.jsonl")
        self.assertEqual([r["n"] for r in lines], [1, 2])

    def test_refusals(self):
        self.release()
        with self.assertRaises(AFError):
            releases.append_release(self.agent_dir, {"n": 1, "kind": "release"})
        with self.assertRaises(AFError):
            releases.write_snapshot(self.agent_dir, 1, {}, {})
        with self.assertRaises(UsageError):
            releases.append_release(self.agent_dir, {"kind": "published"})
        with self.assertRaises(UsageError):
            releases.write_snapshot(self.agent_dir, 2, {"../x": {}}, {})
        rollback = releases.append_release(self.agent_dir, {"kind": "rollback", "returns_to": 1})
        self.assertEqual((rollback["n"], rollback.get("snapshot")), (2, None))
