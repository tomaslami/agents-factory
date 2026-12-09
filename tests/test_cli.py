"""The dispatcher, launchers, doctor, rules, context, queue, weight, scan and checkpoint commands."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import support
from agentfactory import checkpoint, cli, doctor, rules
from agentfactory.errors import Refused
from agentfactory.util import atomic_write_json


class DispatcherTests(support.WorkspaceTestCase):
    def test_help_goes_to_stderr(self):
        code, out, err = support.run_cli(["--help"], self.tmp)
        self.assertEqual(code, 0)
        self.assertEqual(out["ok"], True)
        self.assertIn("workspace", err)

    def test_usage_error_is_exit_1_with_json(self):
        code, out, err = support.run_cli(["job", "create", "--bogus"], self.tmp)
        self.assertEqual(code, 1)
        self.assertFalse(out["ok"])
        self.assertTrue(err.startswith("agentfactory: "))
        self.assertNotIn("agentfactory: agentfactory", err)

    def test_missing_module_is_not_available(self):
        commands = {module: command for command, module in cli.COMMANDS}
        missing = [name for name in cli.RESERVED if name in commands
                   and not (support.LIB / "agentfactory" / f"{name}.py").exists()]
        if not missing:
            self.skipTest("every reserved module is built")
        for module in missing:
            command = commands.get(module, module)
            code, out, err = support.run_main([command, "anything", "--x"], self.tmp)
            self.assertEqual(code, 1, module)
            self.assertIn("not available in this build", err)

    def test_reserved_names_are_listed(self):
        self.assertEqual(set(cli.RESERVED), {"export", "diff", "risk", "lint", "prompts", "debt", "releases",
                                             "evidence", "exam", "gate", "deliver", "rollback", "hook_guard"})
        modules = {module for _, module in cli.COMMANDS}
        self.assertTrue({"export", "diff", "risk", "lint", "prompts", "debt", "exam", "gate", "deliver",
                         "rollback"} <= modules)

    def test_hook_usage(self):
        code, out, err = support.run_cli(["hook"], self.tmp)
        self.assertEqual(code, 1)

    def test_outside_workspace(self):
        code, out, err = support.run_main(["job", "list"], self.tmp)
        self.assertEqual(code, 1)
        self.assertIn("agentfactory.json", err)


class LauncherTests(unittest.TestCase):
    def test_launchers_exist(self):
        self.assertTrue((support.REPO / "cli" / "agentfactory").is_file())
        cmd = (support.REPO / "cli" / "agentfactory.cmd").read_bytes()
        self.assertIn(b"\r\n", cmd)
        sh = (support.REPO / "cli" / "agentfactory").read_bytes()
        self.assertNotIn(b"\r\n", sh)

    def test_hooks_json_matches_spec_shape(self):
        data = json.loads((support.REPO / "hooks" / "hooks.json").read_text(encoding="utf-8"))
        hooks = data["hooks"]
        self.assertEqual(set(hooks), {"PreToolUse", "PostToolUse"})
        text = json.dumps(data)
        self.assertIn("hook guard", text)
        self.assertIn("hook record", text)


class ManualDriveTests(support.WorkspaceTestCase):
    def test_init_to_refusal_through_cli(self):
        root = self.tmp / "agency"
        root.mkdir()
        code, out, err = support.run_cli(["workspace", "init"], root)
        self.assertEqual(code, 0, err)
        code, out, err = support.run_cli(["client", "init", "--name", "Demo Shop"], root)
        self.assertEqual(code, 0, err)
        client = root / "clients" / "demo-shop"
        code, out, err = support.run_cli(["agent", "init", "--slug", "sales", "--name", "Sales", "--archetype",
                                          "customer-chat"], client)
        self.assertEqual(code, 0, err)
        code, out, err = support.run_cli(["job", "create", "--type", "bugfix", "--title", "Wrong price",
                                          "--agent", "sales", "--estimated-risk", "green", "--estimated-nodes", "1"], client)
        self.assertEqual(code, 0, err)
        job_id = (out.get("job") or out)["id"]
        code, out, err = support.run_cli(["job", "advance", job_id], client)
        self.assertEqual(code, 2)
        self.assertTrue(out["refused"])
        code, out, err = support.run_cli(["preflight", "--type", "bugfix", "--agent", "sales", "--job", job_id], client)
        self.assertEqual(code, 2)
        self.assertTrue((client / "jobs" / job_id / "preflight.json").is_file())
        code, out, err = support.run_cli(["job", "advance", job_id], client)
        self.assertEqual(code, 2)
        self.assertIn("Preflight is not ready", err)


class DoctorTests(support.WorkspaceTestCase):
    def test_doctor_never_crashes(self):
        report = doctor.run(support.REPO, None, support.TEMPLATES)
        self.assertIn("checks", report)
        tw = self.make_workspace()
        report = doctor.run(support.REPO, tw.ws, support.TEMPLATES)
        statuses = {c["status"] for c in report["checks"]}
        self.assertTrue(statuses <= {"ok", "missing", "problem", "warning"}, statuses)
        broken = self.tmp / "broken-plugin"
        broken.mkdir()
        report = doctor.run(broken, None, broken / "templates")
        self.assertFalse(report["ok"])
        code, out, _ = support.run_main(["doctor"], tw.root)
        self.assertIn(code, (0, 2))

    def test_board_page(self):
        from agentfactory import board

        page = support.REPO / "dashboard" / "index.html"
        self.assertEqual(support.REPO / board.PAGE, page)  # the page `dashboard` copies
        real_is_file = Path.is_file

        def run_with_page(present):
            fake = lambda path: present if path == page else real_is_file(path)  # noqa: E731
            with mock.patch.object(Path, "is_file", fake):
                report = doctor.run(support.REPO, None)  # the plugin's own templates
            return report, next(c for c in report["checks"] if c["check"] == "board page")

        report, check = run_with_page(True)
        self.assertEqual((check["status"], check["detail"]), ("ok", ""))
        self.assertTrue(report["ok"], report)
        report, check = run_with_page(False)
        self.assertEqual((check["status"], check["detail"]), ("missing", "dashboard/index.html"))
        self.assertFalse(report["ok"])
        self.assertIn("dashboard/index.html", report["missing"])


class RulesCommandTests(support.WorkspaceTestCase):
    def test_index_and_check(self):
        tw = self.make_workspace()
        client = tw.add_client()
        tw.add_rule(client, 1)
        tw.add_rule(client, 2, scenarios="[SC-001]")
        result = rules.check(client.dir)
        self.assertEqual(result.get("unenforced"), ["BR-001"])
        rules.write_index(client.dir)
        index = (client.dir / "rules" / "INDEX.md").read_text(encoding="utf-8")
        self.assertIn("BR-002", index)
        self.assertNotIn("BR-000", index)
        self.assertEqual(rules.norm_decision_id(7), "0007")
        self.assertEqual(rules.norm_decision_id("0007"), "0007")
        tw.add_decision(client, 7)
        self.assertTrue(rules.decision_exists(client.dir, 7))
        self.assertNotIn("0000", rules.decision_ids(client.dir))


class ContextQueueWeightCommands(support.WorkspaceTestCase):
    def test_commands(self):
        tw = self.make_workspace()
        client = tw.add_client()
        code, out, _ = support.run_main(["context", "status"], client.dir)
        self.assertEqual(code, 0)
        code, out, _ = support.run_main(["queue", "add", "--type", "bugfix", "Old prices"], client.dir)
        self.assertEqual(code, 0, out)
        code, out, _ = support.run_main(["queue", "add", "Second request"], client.dir)
        self.assertEqual(code, 0, out)
        code, out, _ = support.run_main(["queue", "list"], client.dir)
        first, second = out["open"]
        # The owner chooses the order: the second request can be taken first, by its line.
        code, out, _ = support.run_main(["queue", "next", "--line", "999"], client.dir)
        self.assertEqual(code, 2)
        code, out, _ = support.run_main(["queue", "next", "--peek", "--line", str(second["line"])], client.dir)
        self.assertEqual((code, out["item"]["text"], out["taken"]), (0, "Second request", False))
        code, out, _ = support.run_main(["queue", "next", "--line", str(second["line"])], client.dir)
        self.assertEqual((code, out["item"]["text"], out["item"]["taken"]), (0, "Second request", True))
        code, out, _ = support.run_main(["queue", "next", "--line", str(second["line"])], client.dir)
        self.assertEqual(code, 2)  # already taken
        code, out, _ = support.run_main(["queue", "list"], client.dir)
        self.assertEqual([i["text"] for i in out["open"]], [first["text"]])
        code, out, _ = support.run_main(["queue", "next", "--peek"], client.dir)
        self.assertEqual(code, 0, out)
        code, out, _ = support.run_main(["weight", "--type", "bugfix", "--risk", "red"], client.dir)
        self.assertEqual((code, out["weight"]), (0, "full"))
        code, out, _ = support.run_main(["scan"], client.dir)
        self.assertEqual(code, 0, out)
        (client.dir / "notes.md").write_text("-----BEGIN PRIVATE KEY-----\n", encoding="utf-8")
        code, out, _ = support.run_main(["scan"], client.dir)
        self.assertEqual(code, 2)
        code, out, _ = support.run_main(["n8n", "status"], client.dir)
        self.assertEqual(code, 0)
        code, out, _ = support.run_main(["client", "list"], tw.root)
        self.assertEqual(out["clients"][0]["slug"], "demo-shop")


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class CheckpointTests(support.WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        self.git_env = support.mock_env({"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
                                         "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid",
                                         "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull})
        self.git_env.__enter__()

    def tearDown(self):
        self.git_env.__exit__(None, None, None)
        super().tearDown()

    def test_skipped_unless_git_mode(self):
        tw = self.make_workspace()
        client = tw.add_client()
        self.assertTrue(checkpoint.run(client)["skipped"])

    def test_commit_only_client_folder(self):
        tw = self.make_workspace()
        client = tw.add_client()
        config = tw.ws.config
        config["backup"] = {"mode": "git", "auto_commit": True, "auto_push": False}
        tw.ws.save_config()
        tw.ws.reload()
        with self.assertRaises(Refused):  # not a repository yet
            checkpoint.run(client)
        subprocess.run(["git", "init", "-q"], cwd=tw.root, check=True)
        (tw.root / "outside.txt").write_text("not committed\n", encoding="utf-8")
        result = checkpoint.run(client, job_id="20261208-001-x")
        self.assertTrue(result["committed"], result)
        files = subprocess.run(["git", "show", "--name-only", "--format=", "HEAD"], cwd=tw.root, capture_output=True,
                               text=True).stdout.split()
        self.assertTrue(all(f.startswith("clients/demo-shop/") for f in files), files)
        self.assertEqual(checkpoint.run(client)["reason"], "nothing to commit")
        (client.dir / "leak.md").write_text("-----BEGIN PRIVATE KEY-----\n", encoding="utf-8")
        with self.assertRaises(Refused):
            checkpoint.run(client)

    # -- a checkpoint takes only what its own job may take (SPEC 5.1) ---------

    def repo(self):
        tw = self.make_workspace()
        client = tw.add_client()
        tw.add_agent(client, "sales")
        tw.ws.config["backup"] = {"mode": "git", "auto_commit": True, "auto_push": False}
        tw.ws.save_config()
        tw.ws.reload()
        subprocess.run(["git", "init", "-q"], cwd=tw.root, check=True)
        self.assertTrue(checkpoint.run(client)["committed"])
        return tw, client

    def committed(self, tw):
        out = subprocess.run(["git", "show", "--name-only", "--format=", "HEAD"], cwd=tw.root, capture_output=True,
                             text=True).stdout
        return [line for line in out.splitlines() if line]

    def holder_and_other(self, client):
        from agentfactory import jobs

        store = jobs.JobStore(client, support.load_flows())
        holder = jobs.create(store, "enhancement", "Change that holds the draft", agent="sales", weight="standard")
        data = store.load(holder["id"])
        data["stage"] = "build"  # the stage where a job takes its agent's draft
        atomic_write_json(store.job_dir(holder["id"]) / "job.json", data)
        other = jobs.create(store, "decision", "Choose a thing", weight="standard")
        self.assertTrue(jobs.holds_draft(store.flows, store.load(holder["id"])))
        checkpoint.run(client)  # both jobs' first files are backed up: what follows is what changes next
        return store, holder["id"], other["id"]

    def test_job_checkpoint_leaves_other_jobs_files_alone(self):
        tw, client = self.repo()
        store, holder, mine = self.holder_and_other(client)
        agent = client.agent_dir("sales")
        (agent / "prompts" / "system.md").write_text("A prompt the holder is editing.\n", encoding="utf-8")
        (client.jobs_dir / holder / "notes.md").write_text("The holder's notes.\n", encoding="utf-8")
        (client.jobs_dir / mine / "notes.md").write_text("My notes.\n", encoding="utf-8")
        (client.dir / "queue.md").write_text("- [ ] Something for later\n", encoding="utf-8")
        result = checkpoint.run(client, job_id=mine, store=store)
        self.assertTrue(result["committed"], result)
        base = "clients/demo-shop/"
        self.assertEqual(sorted(self.committed(tw)), [base + f"jobs/{mine}/notes.md", base + "queue.md"])
        self.assertEqual(sorted(result["files"]), [base + f"jobs/{mine}/notes.md", base + "queue.md"])
        self.assertEqual(sorted((h["path"], h["job"], h["files"]) for h in result["held_back"]),
                         [("agents/sales", holder, 1), (f"jobs/{holder}", holder, 1)])
        # The holder's own checkpoint takes its folder and the agent's.
        result = checkpoint.run(client, job_id=holder, store=store)
        self.assertEqual(sorted(self.committed(tw)), [base + "agents/sales/prompts/system.md",
                                                      base + f"jobs/{holder}/notes.md"])
        self.assertEqual(result["held_back"], [])

    def test_also_takes_a_held_file_on_purpose(self):
        tw, client = self.repo()
        store, holder, mine = self.holder_and_other(client)
        (client.agent_dir("sales") / "tests" / "SC-001-handoff-on-request.md").write_text("changed\n", encoding="utf-8")
        (client.agent_dir("sales") / "prompts" / "system.md").write_text("still being edited\n", encoding="utf-8")
        rel = "agents/sales/tests/SC-001-handoff-on-request.md"
        result = checkpoint.run(client, job_id=mine, store=store, also=[rel])
        self.assertEqual(self.committed(tw), ["clients/demo-shop/" + rel])
        self.assertEqual([(h["path"], h["files"]) for h in result["held_back"]], [("agents/sales", 1)])
        with self.assertRaises(Refused):
            checkpoint.run(client, job_id=mine, store=store, also=["../outside.txt"])

    def test_without_a_job_nothing_is_held_back(self):
        tw, client = self.repo()
        store, holder, mine = self.holder_and_other(client)
        (client.agent_dir("sales") / "prompts" / "system.md").write_text("edited\n", encoding="utf-8")
        result = checkpoint.run(client)
        self.assertEqual(result["held_back"], [])
        self.assertIn("clients/demo-shop/agents/sales/prompts/system.md", self.committed(tw))

    def test_cli_reports_what_it_held_back(self):
        tw, client = self.repo()
        store, holder, mine = self.holder_and_other(client)
        (client.jobs_dir / holder / "notes.md").write_text("The holder's notes.\n", encoding="utf-8")
        (client.dir / "queue.md").write_text("- [ ] Something\n", encoding="utf-8")
        code, out, _ = support.run_main(["checkpoint", "--job", mine], client.dir)
        self.assertEqual(code, 0, out)
        self.assertEqual([h["job"] for h in out["held_back"]], [holder])


class ScanTests(support.WorkspaceTestCase):
    def test_reserved_example_addresses_are_not_personal_data(self):
        from agentfactory import scan

        lines = ["Write to ana@example.com or ana@mail.example.org", "or ana@shop.test", "or ana@x.invalid",
                 "or ana@localhost.localhost", "or ana@real-shop.com.ar", "or ana@myexample.com"]
        found = [f["line"] for f in scan.scan_text("\n".join(lines)) if f["pattern"] == "email-address"]
        self.assertEqual(found, [5, 6])

    def test_personal_warnings_are_grouped_by_file(self):
        tw = self.make_workspace()
        client = tw.add_client()
        (client.dir / "notes.md").write_text("Call +54 11 5555 1234\nMail ana@real-shop.com.ar\n", encoding="utf-8")
        (client.dir / "other.md").write_text("Mail bo@real-shop.com.ar\n", encoding="utf-8")
        code, out, _ = support.run_main(["scan"], client.dir)
        self.assertEqual(code, 0, out)
        self.assertEqual(len(out["personal"]), 3)
        self.assertEqual([(f["file"], f["count"]) for f in out["personal_files"]], [("notes.md", 2), ("other.md", 1)])
        self.assertEqual(out["personal_files"][0]["patterns"], ["phone-number", "email-address"])


if __name__ == "__main__":
    unittest.main()
