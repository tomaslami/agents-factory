"""Declared prompts versus files: match, every problem, the hint, `prompts check` and `prompts sync`."""

from __future__ import annotations

import support
import support_lint as sl
from agentfactory import prompts
from agentfactory.errors import Refused
from agentfactory.util import atomic_write_json, atomic_write_text


class PromptsCase(support.WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        self.fx = sl.LintFixture(self)

    def compare(self, export=None):
        return prompts.compare(self.fx.agent(), {"main": export or sl.good_export()}, self.fx.agent_dir)

    def item(self, items, kind):
        return next(i for i in items if i["kind"] == kind)


class CompareTests(PromptsCase):
    def test_match(self):
        items = self.compare()
        self.assertEqual([(i["kind"], i["name"], i["match"], i["problem"]) for i in items],
                         [("prompt", "system", True, ""), ("tool", "find_products", True, "")])
        self.assertEqual(items[0]["file"], "prompts/system.md")
        self.assertEqual((items[1]["workflow"], items[1]["node"]), ("main", "find_products"))

    def test_normalization(self):
        self.assertEqual(prompts.normalize("a  \r\nb\t\r\n\r\n"), "a\nb")
        (self.fx.agent_dir / "prompts" / "system.md").write_bytes(
            (sl.SYSTEM_PROMPT.replace("\n", " \r\n") + "\r\n\r\n").encode("utf-8"))
        self.assertTrue(self.item(self.compare(), "prompt")["match"])

    def test_file_missing(self):
        (self.fx.agent_dir / "prompts" / "system.md").unlink()
        item = self.item(self.compare(), "prompt")
        self.assertFalse(item["match"])
        self.assertIn("missing", item["problem"])

    def test_file_outside_agent_folder(self):
        self.fx.edit_agent(lambda a: a["ai"]["prompts"][0].update(file="../../project.json"))
        self.assertIn("outside", self.item(self.compare(), "prompt")["problem"])

    def test_node_missing(self):
        export = sl.good_export()
        sl.rename_node(export, "find_products", "search_catalog")
        item = self.item(self.compare(export), "tool")
        self.assertFalse(item["match"])
        self.assertIn("node 'find_products' is missing", item["problem"])

    def test_pointer_does_not_resolve(self):
        self.fx.edit_agent(lambda a: a["ai"]["prompts"][0].update(parameter="/options/nothing"))
        item = self.item(self.compare(), "prompt")
        self.assertIn("does not resolve", item["problem"])

    def test_no_export_of_workflow(self):
        items = prompts.compare(self.fx.agent(), {}, self.fx.agent_dir)
        self.assertTrue(all("has no export" in i["problem"] for i in items))

    def test_value_differs_with_a_short_hint(self):
        long_tail = "x" * 500
        export = sl.good_export()
        sl.node(export, "Sales Agent")["parameters"]["options"]["systemMessage"] = (
            sl.SYSTEM_PROMPT.replace("Never promise", "Always promise") + long_tail)
        item = self.item(self.compare(export), "prompt")
        self.assertFalse(item["match"])
        self.assertIn("line 2, column 36", item["problem"])
        self.assertNotIn(long_tail, item["problem"])
        self.assertLess(len(item["problem"]), 200)

    def test_value_not_text(self):
        export = sl.good_export()
        sl.node(export, "Sales Agent")["parameters"]["options"]["systemMessage"] = {"x": 1}
        self.assertIn("not text", self.item(self.compare(export), "prompt")["problem"])

    def test_expression_marker_is_compared_as_is(self):
        export = sl.good_export()
        sl.node(export, "Sales Agent")["parameters"]["options"]["systemMessage"] = "=" + sl.SYSTEM_PROMPT
        self.assertFalse(self.item(self.compare(export), "prompt")["match"])

    def test_tools_without_file_are_not_compared(self):
        self.fx.edit_agent(lambda a: a["ai"]["tools"][0].pop("file"))
        self.assertEqual([i["kind"] for i in self.compare()], ["prompt"])


class CheckCommandTests(PromptsCase):
    def test_check_passes_and_fails(self):
        job = self.fx.new_job()
        self.fx.write_export(job, sl.good_export())
        code, out, _ = support.run_main(["prompts", "check", "--job", job["id"]], self.fx.tw.root)
        self.assertEqual((code, out["mismatches"]), (0, 0), out)
        atomic_write_text(self.fx.agent_dir / "prompts" / "tools" / "find_products.md", "Changed description.\n")
        code, out, _ = support.run_main(["prompts", "check", "--job", job["id"]], self.fx.tw.root)
        self.assertEqual((code, out["mismatches"]), (2, 1), out)
        self.assertEqual([i["name"] for i in out["items"] if not i["match"]], ["find_products"])

    def test_check_without_export_names_the_command(self):
        job = self.fx.new_job()
        code, out, _ = support.run_main(["prompts", "check", "--job", job["id"]], self.fx.tw.root)
        self.assertEqual(code, 2)
        self.assertIn(f"agentfactory export take --job {job['id']} --as draft", out["fix"])


class SyncTests(PromptsCase):
    def write(self, export):
        path = self.tmp / "export.json"
        atomic_write_json(path, export)
        return path

    def test_sync_writes_declared_files_and_keeps_expression_marker(self):
        export = sl.good_export()
        sl.node(export, "Sales Agent")["parameters"]["options"]["systemMessage"] = "=Hello {{ $json.name }}\r\nBye"
        other = self.fx.agent_dir / "prompts" / "notes.md"
        atomic_write_text(other, "Not declared.\n")
        code, out, _ = support.run_main(["prompts", "sync", "--agent", "sales", "--from-export",
                                         str(self.write(export))], self.fx.tw.root)
        self.assertEqual(code, 0, out)
        self.assertEqual([w["file"] for w in out["written"]], ["prompts/system.md"])
        self.assertEqual([u["file"] for u in out["unchanged"]], ["prompts/tools/find_products.md"])
        self.assertEqual((self.fx.agent_dir / "prompts" / "system.md").read_bytes(),
                         b"=Hello {{ $json.name }}\nBye\n")
        self.assertEqual(other.read_text(encoding="utf-8"), "Not declared.\n")
        # After a sync, check matches.
        items = prompts.compare(self.fx.agent(), {"main": export}, self.fx.agent_dir)
        self.assertTrue(all(i["match"] for i in items))

    def test_sync_restores_a_missing_file(self):
        (self.fx.agent_dir / "prompts" / "tools" / "find_products.md").unlink()
        result = prompts.sync_from_export(self.fx.client.dir, "sales", sl.good_export())
        self.assertEqual([w["file"] for w in result["written"]], ["prompts/tools/find_products.md"])
        self.assertEqual((self.fx.agent_dir / "prompts" / "tools" / "find_products.md").read_text(encoding="utf-8"),
                         sl.TOOL_DESCRIPTION + "\n")

    def test_sync_reports_what_it_could_not_write(self):
        export = sl.good_export()
        sl.remove_node(export, "find_products")
        code, out, _ = support.run_main(["prompts", "sync", "--agent", "sales", "--from-export",
                                         str(self.write(export))], self.fx.tw.root)
        self.assertEqual(code, 2)
        self.assertEqual([s["name"] for s in out["skipped"]], ["find_products"])
        self.assertTrue((self.fx.agent_dir / "prompts" / "tools" / "find_products.md").is_file())

    def test_sync_refuses_an_export_of_another_workflow(self):
        with self.assertRaises(Refused):
            prompts.sync_from_export(self.fx.client.dir, "sales", sl.good_export(key="other"))
        with self.assertRaises(Refused):
            prompts.sync_from_export(self.fx.client.dir, "sales", sl.good_export(workflow_id="wfSomeoneElse"))
