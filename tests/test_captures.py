"""Captures (store, queries, freshness, import, prune, scrubbing) and the recorder hook."""

from __future__ import annotations

import datetime as _dt
import json
import os

import support
from agentfactory import captures, hook_record
from agentfactory.errors import Refused, UsageError
from agentfactory.util import utc_now


def only_capture(tw):
    refs = list(captures.iter_captures(tw.ws))
    return refs


class ResponseShapeTests(support.WorkspaceTestCase):
    def test_every_shape_parses(self):
        details = support.connector_sample("get_workflow_details_full")
        text = json.dumps(details)
        for raw in (details, text, [{"type": "text", "text": text}], {"content": [{"type": "text", "text": text}]},
                    {"structuredContent": details}, "  " + text + "\n"):
            parsed, ok = captures.parse_response(raw)
            self.assertEqual(parsed, details, raw)
            self.assertTrue(ok)

    def test_failures(self):
        self.assertEqual(captures.parse_response(None), (None, False))
        self.assertEqual(captures.parse_response("plain text"), (None, False))
        parsed, ok = captures.parse_response({"content": [{"type": "text", "text": "{\"a\": 1}"}], "isError": True})
        self.assertEqual(parsed, {"a": 1})
        self.assertFalse(ok)
        self.assertFalse(captures.parse_response({"success": False})[1])
        self.assertFalse(captures.parse_response({"error": "nope"})[1])
        self.assertTrue(captures.parse_response({"workflow": {"id": "x"}, "error": None})[1])

    def test_scrub(self):
        sample = support.connector_sample("get_workflow_execution")
        scrubbed = captures.scrub("get_workflow_execution", sample)
        self.assertNotIn("resumeToken", json.dumps(scrubbed))
        self.assertEqual(scrubbed["data"]["executionData"],
                         {"runtimeData": {"source": "webhook", "triggerNode": "Chat Trigger"}})
        other = captures.scrub("get_workflow_details", {"a": [{"resumeToken": "x", "b": 1}]})
        self.assertEqual(other, {"a": [{"b": 1}]})
        self.assertEqual(captures.scrub_raw('{"resumeToken": "abc\\"d", "x": 1}'), '{"resumeToken": "[removed]", "x": 1}')

    def test_raw_kept_when_unparsed_and_cut(self):
        doc = captures.build_capture("get_workflow_details", {"workflowId": "w"}, "x" * (captures.RAW_LIMIT + 10))
        self.assertIsNone(doc["response"])
        self.assertFalse(doc["ok"])
        self.assertEqual(len(doc["response_raw"]), captures.RAW_LIMIT)


class StoreTests(support.WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        self.tw = self.make_workspace()

    def test_name_time_key_and_collision(self):
        at = _dt.datetime(2026, 12, 8, 10, 11, 12, 345000, tzinfo=_dt.timezone.utc)
        a = self.tw.capture("get_workflow_details", at=at)
        b = self.tw.capture("get_workflow_details", at=at)
        self.assertEqual(a.path.name, "101112345-get_workflow_details-wfDemo001.json")
        self.assertEqual(b.path.name, "101112345-get_workflow_details-wfDemo001~2.json")
        self.assertEqual(a.path.parent.name, "20261208")
        self.assertEqual(a.at, at)
        newest = captures.newest(self.tw.ws, tool="get_workflow_details", key="wfDemo001")
        self.assertEqual(newest.path, b.path)

    def test_key_for_input(self):
        self.assertEqual(captures.key_for_input({"workflowId": "a/b c"}), captures.sanitize_key("a/b c"))
        self.assertEqual(captures.key_for_input({"executionId": "e1"}), "e1")
        self.assertNotIn("/", captures.key_for_input({"workflowId": "a/b"}))

    def test_partial_input_finds_a_capture_named_after_another_id(self):
        """A real ``get_workflow_execution`` input carries both ids and is named after the workflow; a partial
        input with the execution id alone must still find it."""
        real = {"workflowId": "wfDemo001", "executionId": "exec-501", "includeData": True}
        made = self.tw.capture("get_workflow_execution", real)
        self.assertEqual(made.key, "wfDemo001")
        found = captures.find_by_input(self.tw.ws, "get_workflow_execution", {"executionId": "exec-501"}, exact=False)
        self.assertEqual(found.path, made.path)
        found = captures.find_by_input(self.tw.ws, "get_workflow_execution", {"workflowId": "wfDemo001"}, exact=False)
        self.assertEqual(found.path, made.path)
        self.assertEqual(captures.find_by_input(self.tw.ws, "get_workflow_execution", real).path, made.path)
        self.assertIsNone(captures.find_by_input(self.tw.ws, "get_workflow_execution", {"executionId": "exec-999"},
                                                 exact=False))

    def test_since_is_exclusive_and_freshness(self):
        now = utc_now().replace(microsecond=0)
        old = self.tw.capture("search_workflows", at=now - _dt.timedelta(minutes=20))
        mid = self.tw.capture("search_workflows", at=now - _dt.timedelta(minutes=15))
        new = self.tw.capture("search_workflows", at=now - _dt.timedelta(minutes=1))
        since = [r.path for r in captures.captures_since(self.tw.ws, mid.at)]
        self.assertEqual(since, [new.path])
        self.assertFalse(captures.is_fresh(old, now))
        self.assertTrue(captures.is_fresh(mid, now))  # exactly 15 minutes is fresh
        self.assertTrue(captures.is_fresh(new, now))

    def test_queries(self):
        self.tw.capture("get_workflow_details", agent_type="agentfactory:builder")
        self.tw.capture("get_workflow_version")
        ref = captures.find_by_input(self.tw.ws, "get_workflow_version", {"workflowId": "wfDemo001"}, exact=False)
        self.assertIsNotNone(ref)
        self.assertIsNone(captures.find_by_input(self.tw.ws, "get_workflow_version", {"workflowId": "wfDemo001"}))
        self.assertEqual(len(captures.by_agent_type(self.tw.ws, "agentfactory:builder")), 1)
        details = captures.newest(self.tw.ws, tool="get_workflow_details")
        self.assertEqual(captures.draft_version_of(details), "ver-002")
        self.assertEqual(captures.active_version_of(details), (True, "ver-001"))
        self.assertIsNone(captures.draft_version_of(captures.newest(self.tw.ws, tool="get_workflow_version")))

    def test_call_classes(self):
        self.assertEqual(captures.call_classes("get_workflow_details", {}), {"read"})
        self.assertIn("draft-changing", captures.call_classes("update_workflow", {"operations": [{"type": "updateNode"}]}))
        settings = {"operations": [{"type": "setWorkflowSettings"}]}
        self.assertTrue(captures.changes_settings("update_workflow", settings))
        self.assertFalse(captures.changes_draft("update_workflow", settings))
        self.assertIn("run", captures.call_classes("execute_workflow", {"executionMode": "manual"}))
        self.assertIn("production-changing", captures.call_classes("execute_workflow", {"executionMode": "production"}))
        self.assertIn("production-changing", captures.call_classes("publish_workflow", {}))

    def test_prune(self):
        now = utc_now()
        old = self.tw.capture("search_workflows", at=now - _dt.timedelta(days=20))
        keep = self.tw.capture("search_workflows", at=now - _dt.timedelta(days=1))
        self.assertEqual(captures.count_older_than_retention(self.tw.ws, now), 1)
        result = captures.prune(self.tw.ws, now)
        self.assertFalse(old.path.exists())
        self.assertTrue(keep.path.exists())
        self.assertEqual(result["removed"], 1)
        self.assertTrue(captures.maybe_prune(self.tw.ws, now) in (True, False))
        self.assertFalse(captures.maybe_prune(self.tw.ws, now))  # at most once a day


class ImportTests(support.WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        self.tw = self.make_workspace()

    def test_import_matches_content(self):
        file = support.CONNECTOR / "get_workflow_details_full.json"
        result = captures.import_capture(self.tw.ws, "get_workflow_details", {"workflowId": "wfDemo001"}, file)
        self.assertTrue(result["imported"])
        ref = captures.newest(self.tw.ws, tool="get_workflow_details")
        self.assertTrue(ref.data["imported"])
        self.assertEqual(ref.data["instance"], "main")
        with self.assertRaises(Refused):
            captures.import_capture(self.tw.ws, "get_workflow_details", {"workflowId": "other"}, file)
        exec_file = support.CONNECTOR / "get_workflow_execution.json"
        real = '{"workflowId": "wfDemo001", "executionId": "exec-501", "includeData": true}'
        captures.import_capture(self.tw.ws, "get_workflow_execution", real, exec_file)
        stored = captures.newest(self.tw.ws, tool="get_workflow_execution").data
        self.assertNotIn("resumeToken", json.dumps(stored))
        self.assertEqual(captures.newest(self.tw.ws, tool="get_workflow_execution", key="wfDemo001").data["input"],
                         {"workflowId": "wfDemo001", "executionId": "exec-501", "includeData": True})
        with self.assertRaises(Refused):
            captures.import_capture(self.tw.ws, "get_workflow_execution",
                                    {"workflowId": "wfDemo001", "executionId": "exec-999"}, exec_file)

    def test_import_of_an_old_form_fetch_is_named_after_the_execution(self):
        """The input with the execution id alone still imports; the real input (both ids) is named after the
        workflow, because ``workflowId`` comes first in ``key_for_input``."""
        exec_file = support.CONNECTOR / "get_workflow_execution.json"
        captures.import_capture(self.tw.ws, "get_workflow_execution", '{"executionId": "exec-501"}', exec_file)
        self.assertEqual(captures.newest(self.tw.ws, tool="get_workflow_execution").key, "exec-501")
        self.assertEqual(captures.key_for_input({"workflowId": "wfDemo001", "executionId": "exec-501",
                                                 "includeData": True}), "wfDemo001")

    def test_import_refusals(self):
        bad = self.tmp / "bad.txt"
        bad.write_text("not json", encoding="utf-8")
        with self.assertRaises(Refused):
            captures.import_capture(self.tw.ws, "search_workflows", {}, bad)
        with self.assertRaises(UsageError):
            captures.import_capture(self.tw.ws, "search_nodes", {}, bad)
        with self.assertRaises(UsageError):
            captures.import_capture(self.tw.ws, "search_workflows", "[1]", bad)
        with self.assertRaises(UsageError):
            captures.import_capture(self.tw.ws, "search_workflows", {}, self.tmp / "missing.json")

    def test_import_through_cli(self):
        client = self.tw.add_client()
        code, out, _ = support.run_main(["captures", "import", "--tool", "search_workflows", "--input", "{}",
                                         "--file", str(support.CONNECTOR / "search_workflows.json")], client.dir)
        self.assertEqual(code, 0, out)
        code, out, _ = support.run_main(["captures", "list"], client.dir)
        self.assertEqual(code, 0)
        self.assertEqual(len(out["captures"]), 1)


class RecorderTests(support.WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        self.tw = self.make_workspace()

    def record(self, name, **kw):
        return hook_record.record(support.hook_payload(name, self.tw.root, **kw))

    def test_every_response_shape(self):
        expected = {"object": True, "string": True, "blocks": True, "content_envelope": True, "structured": True,
                    "error_envelope": False, "not_json": False, "success_false": False}
        for shape, ok in expected.items():
            with self.subTest(shape=shape):
                for path in self.tw.ws.captures_dir.rglob("*.json"):
                    path.unlink()
                self.assertEqual(self.record(f"post-{shape}"), 0)
                refs = list(captures.iter_captures(self.tw.ws))
                self.assertEqual(len(refs), 1)
                data = refs[0].data
                self.assertEqual(data["ok"], ok)
                self.assertEqual(data["tool"], "get_workflow_details")
                self.assertEqual(data["instance"], "main")
                self.assertEqual(data["connector_prefix"], support.PREFIX)
                self.assertEqual(data["session_id"], "session-demo")
                if ok:
                    self.assertEqual(data["response"]["workflow"]["id"], "wfDemo001")
                if shape == "not_json":
                    self.assertIsNone(data["response"])
                    self.assertIn("Workflow not found", data["response_raw"])

    def test_scrubbing_on_record(self):
        self.record("post-execution")
        data = captures.newest(self.tw.ws, tool="get_workflow_execution").data
        self.assertNotIn("resumeToken", json.dumps(data))
        self.assertEqual(list(data["response"]["data"]["executionData"]), ["runtimeData"])

    def test_no_workspace_fast_exit(self):
        outside = self.tmp / "elsewhere"
        outside.mkdir()
        self.assertEqual(self.record("post-no-workspace", outside=outside), 0)
        self.assertEqual(list(captures.iter_captures(self.tw.ws)), [])
        self.assertFalse((outside / ".agentfactory").exists())

    def test_unbound_prefix_and_unrecorded_tool_are_ignored(self):
        self.assertEqual(self.record("post-unbound-prefix"), 0)
        self.assertEqual(self.record("post-unrecorded-tool"), 0)
        self.assertEqual(list(captures.iter_captures(self.tw.ws)), [])

    def test_any_prefix_recorded_when_nothing_is_bound(self):
        tw = support.TempWorkspace(self.tmp / "second", bind=False)
        hook_record.record(support.hook_payload("post-unbound-prefix", tw.root))
        refs = list(captures.iter_captures(tw.ws))
        self.assertEqual(len(refs), 1)
        self.assertIsNone(refs[0].data["instance"])

    def test_garbage_never_fails(self):
        for text in ("", "not json", "[]", json.dumps({"cwd": 5}), json.dumps({"cwd": str(self.tw.root)})):
            self.assertEqual(hook_record.record(text), 0)

    def test_cli_fast_path(self):
        code, out, err = support.run_cli(["hook", "record"], self.tmp, stdin=support.hook_payload("post-object", self.tw.root))
        self.assertEqual((code, out, err), (0, None, ""))
        self.assertEqual(len(list(captures.iter_captures(self.tw.ws))), 1)
        code, out, err = support.run_cli(["hook", "record"], self.tmp, stdin="garbage")
        self.assertEqual(code, 0)

    def test_guard_missing_fails_closed_inside_workspace(self):
        payload = support.hook_payload("pre-update-workflow", self.tw.root)
        code, _, err = support.run_cli(["hook", "guard"], self.tmp, stdin=payload)
        if (support.LIB / "agentfactory" / "hook_guard.py").exists():
            self.skipTest("hook_guard is built; its own tests cover it")
        self.assertEqual(code, 2)
        self.assertIn("guard", err)
        outside = json.loads(payload)
        outside["cwd"] = str(self.tmp)
        code, _, _ = support.run_cli(["hook", "guard"], self.tmp, stdin=json.dumps(outside))
        self.assertEqual(code, 0)


if __name__ == "__main__":
    import unittest

    unittest.main()
