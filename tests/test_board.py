"""The board writer (SPEC section 16): triggers, incremental == rebuild, redaction, the allow-list,
best effort, schema change and week assignment."""

from __future__ import annotations

import datetime as _dt
import io
import json
import os
import shutil
import subprocess
import sys
import types
import unicodedata
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import support
import support_board as sb

from agentfactory import board, cli, jobs, workspace
from agentfactory.lock import FileLock
from agentfactory.util import atomic_write_json, atomic_write_text, iso

STAGE_FILES = {"understand": "understanding.md", "decide": "decision.md", "specify": "spec.md",
               "explore": "impact.md", "build": "build.md", "learn": "learnings.md", "deliver": "delivery.md"}


class BoardCase(support.WorkspaceTestCase):
    """A workspace with client ``demo-shop`` (agent ``sales``) whose board exists."""

    def setUp(self) -> None:
        super().setUp()
        self.tw = self.make_workspace()
        self.root = self.tw.root
        self.client = self.tw.add_client()
        self.tw.add_agent(self.client, "sales", name="Sales assistant")
        self.tw.bind_workflow(self.client, "sales", "main", "wfDemo001")
        board.rebuild(self.tw.ws, plugin_root=support.REPO)

    def cli(self, *args: str, cwd: Path | None = None) -> tuple[int, object, str]:
        return support.run_main(list(args), cwd or self.client.dir)

    def ok(self, *args: str) -> object:
        code, out, err = self.cli(*args)
        self.assertEqual(code, 0, f"{args}: {out} {err}")
        self.assertNotIn("board not updated", err)
        return out

    def state(self) -> dict:
        return sb.payload(sb.board_dir(self.root) / "c" / "demo-shop" / "state.js")

    def create(self, title: str = "Change the greeting", work_type: str = "enhancement") -> str:
        out = self.ok("job", "create", "--type", work_type, "--title", title, "--agent", "sales")
        return out["id"]

    def ready_preflight(self, jid: str) -> None:
        support.write_json(self.client.jobs_dir / jid / "preflight.json", {"ready": True, "blocking": []})

    def artifact(self, jid: str, stage: str) -> None:
        atomic_write_text(self.client.jobs_dir / jid / STAGE_FILES[stage], f"# {stage}\n\nWritten for the test.\n")


# ---------------------------------------------------------------------------


class RedactTests(unittest.TestCase):
    def test_masks_urls_secrets_and_personal_data(self) -> None:
        text = ("see https://hooks.example.com/abc?x=1 and http://x.example call +54 9 11 5555-0199 "
                "or write to someone@example.com; key sk-ant-ABCDEFGHIJKLMNOPQRSTUV token: "
                "Bearer abcdefghijklmnopqrstuvwxyz012345")
        out = board.redact(text)
        for leaked in ("hooks.example.com", "http://", "5555-0199", "someone@example.com", "sk-ant-", "abcdefghijklmnop"):
            self.assertNotIn(leaked, out)
        self.assertIn(board.MASK, out)

    def test_key_value_and_jwt(self) -> None:
        out = board.redact('password = "0123456789abcdef0123456789abcdef" and '
                           "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJlLXZhbHVl")
        self.assertNotIn("0123456789abcdef0123456789abcdef", out)
        self.assertNotIn("eyJhbGciOiJIUzI1NiJ9", out)

    def test_ids_dates_and_plain_words_survive(self) -> None:
        text = "Job 20261207-001-no-price-promises on 2026-12-07, release 7, SC-012 and BR-004"
        self.assertEqual(board.redact(text), text)

    def test_cut_and_none(self) -> None:
        self.assertEqual(len(board.redact("a" * 1000)), 400)
        self.assertIsNone(board.redact(None))


class FileTests(support.WorkspaceTestCase):
    def test_render_and_read_call_are_ascii(self) -> None:
        path = self.tmp / "x.js"
        board.write_file(path, board.render_call("__af_client", "acme", {"name": "Clínica ñandú •••"}))
        raw = path.read_bytes()
        raw.decode("ascii")  # pure ASCII
        self.assertTrue(raw.startswith(b"__af_client(") and raw.rstrip().endswith(b");"))
        self.assertEqual(board.read_call(path, "__af_client"), ["acme", {"name": "Clínica ñandú •••"}])
        self.assertIsNone(board.read_call(path, "__af_week"))
        self.assertIsNone(board.read_call(self.tmp / "missing.js", "__af_client"))

    def test_replace_is_retried_then_gives_up(self) -> None:
        path = self.tmp / "y.js"
        real = os.replace
        calls = {"n": 0}

        def flaky(src, dst):
            calls["n"] += 1
            if calls["n"] < 3:
                raise PermissionError("held")
            return real(src, dst)

        with mock.patch("agentfactory.board.os.replace", flaky):
            board.write_file(path, b"__af_version(\"1\");\n")
        self.assertEqual(calls["n"], 3)
        self.assertTrue(path.is_file())
        with mock.patch("agentfactory.board.os.replace", side_effect=PermissionError("held")), \
                mock.patch.object(board, "REPLACE_RETRY_SECONDS", 0.2):
            with self.assertRaises(board.BoardError):
                board.write_file(path, b"x")
        self.assertEqual([p.name for p in self.tmp.iterdir() if p.name.endswith(".tmp")], [])


# ---------------------------------------------------------------------------


class TriggerTests(BoardCase):
    """Every trigger of SPEC 16.7 writes what it should; other commands write nothing."""

    def assert_written(self, *args: str, expect_code: int | None = 0) -> object:
        before = sb.token(self.root)
        code, out, err = self.cli(*args)
        if expect_code is not None:
            self.assertEqual(code, expect_code, f"{args}: {out} {err}")
        self.assertNotIn("board not updated", err)
        self.assertNotEqual(sb.token(self.root), before, f"{args} did not write the board")
        return out

    def assert_not_written(self, *args: str) -> None:
        before = sb.token(self.root)
        self.cli(*args)
        self.assertEqual(sb.token(self.root), before, f"{args} wrote the board")

    def test_job_saves(self) -> None:
        jid = self.assert_written("job", "create", "--type", "enhancement", "--title", "Change the greeting",
                                  "--agent", "sales")["id"]
        self.assertEqual([j["id"] for j in self.state()["jobs"]], [jid])
        self.ready_preflight(jid)
        self.assert_written("job", "advance", jid)
        self.assertEqual(self.state()["jobs"][0]["stage"], "understand")
        self.assert_written("job", "set-status", jid, "needs-info", "--reason", "Which hours?")
        job = self.state()["jobs"][0]
        self.assertEqual((job["status"], job["kind"], job["reason"]), ("needs-info", "question", "Which hours?"))
        self.assertIsNotNone(job["waiting_since"])
        self.assert_written("job", "set-status", jid, "waiting-human", "--reason", "Approve", "--kind", "owner-step")
        self.assertEqual(self.state()["jobs"][0]["kind"], "owner-step")
        self.assert_written("job", "resume", jid)
        self.assertIsNone(self.state()["jobs"][0]["kind"])
        self.assert_written("job", "set", jid, "--areas", "hours")
        self.assert_written("job", "approve", jid, "--by", "Invented Approver")
        self.assertTrue(self.state()["jobs"][0]["approved"])
        out = self.assert_written("job", "split", jid, "--titles", "First half", "Second half")
        state = self.state()
        self.assertNotIn(jid, [j["id"] for j in state["jobs"]])
        self.assertEqual(len(state["jobs"]), 2)
        week = state["weeks"][0]
        self.assertEqual(week["finished"], 1)
        record = sb.payload(sb.board_dir(self.root) / "c" / "demo-shop" / "w" / f"{week['id']}.js")["jobs"][0]
        self.assertEqual((record["id"], record["outcome"], record["children"]), (jid, "split", out["children"]))

    def test_job_review_and_back(self) -> None:
        jid = self.create()
        job_dir = self.client.jobs_dir / jid
        with jobs.JobStore(self.client, support.load_flows()).mutate(jid) as job:
            job["stage"] = "review"
            job["gate"] = {"pass": True, "mode": "light", "risk": "yellow", "versions": {}, "can_auto_publish": False,
                           "reviews_required": ["workflow"], "at": job["created_at"]}
        atomic_write_text(job_dir / "review-workflow.md", "Verdict: pass\n\nNothing to fix.\n")
        self.assert_written("job", "review", jid, "--lens", "workflow")
        self.assertEqual(self.state()["jobs"][0]["reviews"], {"workflow": "pass"})
        self.assert_written("job", "back", jid, "--to", "build", "--reason", "Try again")
        job = self.state()["jobs"][0]
        self.assertEqual((job["stage"], job["attempt"]), ("build", 2))

    def test_terminal_job_writes_its_week(self) -> None:
        jid = self.create()
        self.assert_written("job", "set-status", jid, "cancelled", "--reason", "Not needed")
        state = self.state()
        self.assertEqual(state["jobs"], [])
        path = sb.board_dir(self.root) / "c" / "demo-shop" / "w" / f"{state['weeks'][0]['id']}.js"
        record = sb.payload(path)["jobs"][0]
        self.assertEqual((record["status"], record["outcome"], record["reason"]), ("cancelled", "not-delivered", "Not needed"))

    def test_client_level_triggers(self) -> None:
        self.assert_written("queue", "add", "Answer in English too", "--type", "enhancement")
        self.assertEqual(self.state()["queue"], [{"type": "enhancement", "text": "Answer in English too", "from": None,
                                                  "from_title": None, "from_week": None}])
        self.assert_not_written("queue", "next", "--peek")
        self.assert_written("queue", "next")
        self.assertEqual(self.state()["queue"], [])
        self.tw.fill_context(self.client, "business", last_reviewed="2020-01-01")
        self.assert_written("context", "touch", "business")
        brief = {b["key"]: b for b in self.state()["brief"]}
        self.assertEqual(brief["business"]["last_reviewed"], _dt.date.today().isoformat())
        self.tw.add_rule(self.client, 3)
        self.assert_written("rules", "index")
        self.assertEqual([r["id"] for r in self.state()["rules"]], ["BR-003"])
        self.assert_written("preflight", expect_code=None)

    def test_agent_and_engine_triggers(self) -> None:
        self.assert_written("agent", "init", "--slug", "support", "--name", "Support", "--archetype", "other")
        self.assertTrue((sb.board_dir(self.root) / "c" / "demo-shop" / "a" / "support.js").is_file())
        # Refused commands (exit 2) still update: a failed gate writes gate.json and job.gate.
        jid = self.create()
        self.assert_written("agent", "bind", "--agent", "support", "--key", "main", "--role", "main",
                            "--workflow-id", "wfNotCaptured", expect_code=None)
        self.assert_written("gate", jid, expect_code=None)
        self.assert_written("deliver", "record", jid, expect_code=None)
        self.assert_written("deliver", "hold", jid, expect_code=None)
        self.assert_written("debt", "sync", "--job", jid, expect_code=None)
        self.assert_written("exam", "record-manual", "--job", jid, "--scenario", "SC-001", "--result", "pass",
                            "--by", "Invented Person", expect_code=None)

    def test_workspace_level_triggers(self) -> None:
        self.assert_written("n8n", "bind", "--instance", "second", "--tool-prefix", "mcp__other_n8n__")
        names = [i["instance"] for i in sb.payload(sb.board_dir(self.root) / "workspace.js")["n8n"]]
        self.assertEqual(names, ["main", "second"])
        self.assert_written("n8n", "probe", "--instance", "second", expect_code=None)
        before = sb.token(self.root)
        code, out, _ = support.run_main(["client", "init", "--name", "Other Shop"], self.root)
        self.assertEqual(code, 0)
        self.assertNotEqual(sb.token(self.root), before)
        clients = sb.payload(sb.board_dir(self.root) / "workspace.js")["clients"]
        self.assertEqual([c["slug"] for c in clients], ["demo-shop", "other-shop"])
        self.assertTrue((sb.board_dir(self.root) / "c" / "other-shop" / "state.js").is_file())

    def test_workspace_init(self) -> None:
        target = self.tmp / "fresh"
        code, out, err = support.run_main(["--workspace", str(target), "workspace", "init"], self.tmp)
        self.assertEqual(code, 0, err)
        self.assertEqual(sb.files(target), ["version.js", "workspace.js"])
        self.assertEqual(sb.payload(sb.board_dir(target) / "workspace.js")["clients"], [])

    def test_readers_write_nothing(self) -> None:
        jid = self.create()
        for args in (("job", "show", jid), ("job", "list"), ("queue", "list"), ("context", "status"),
                     ("rules", "check"), ("client", "list"), ("n8n", "status"), ("deliver", jid),
                     ("scenarios", "list", "--agent", "sales")):
            self.assert_not_written(*args)

    def test_outside_a_workspace_nothing_is_written(self) -> None:
        outside = self.tmp / "elsewhere"
        outside.mkdir()
        code, _, err = support.run_main(["preflight"], outside)
        self.assertNotIn("board not updated", err)
        self.assertEqual(list(outside.iterdir()), [])

    def test_trigger_table(self) -> None:
        def args(command, action=None, **extra):
            return types.SimpleNamespace(command=command, action=action, **extra)

        for action in board.JOB_ACTIONS:
            self.assertEqual(board._trigger(args("job", action), {}), "client")
        for command, action in (("gate", None), ("debt", "sync"), ("exam", "record-manual"), ("queue", "add"),
                                ("preflight", None), ("context", "touch"), ("rules", "index"),
                                ("debt", "mark-scenario"), ("debt", "unmark-scenario"),
                                ("scenarios", "pause"), ("scenarios", "resume")):
            self.assertEqual(board._trigger(args(command, action), {}), "client", (command, action))
        self.assertEqual(board._trigger(args("queue", "next", peek=False), {}), "client")
        self.assertIsNone(board._trigger(args("queue", "next", peek=True), {}))
        self.assertEqual(board._trigger(args("deliver", words=["record", "x"]), {}), "client")
        self.assertEqual(board._trigger(args("deliver", words=["hold", "x"]), {}), "client")
        self.assertIsNone(board._trigger(args("deliver", words=["x"]), {}))
        for command, action in (("workspace", "init"), ("n8n", "bind"), ("n8n", "probe")):
            self.assertEqual(board._trigger(args(command, action), {}), "workspace")
        for command, action in (("client", "init"), ("agent", "init"), ("agent", "bind")):
            self.assertEqual(board._trigger(args(command, action), {}), "both")
        for command, action in (("job", "show"), ("job", "list"), ("exam", "status"), ("scan", None)):
            self.assertIsNone(board._trigger(args(command, action), {}))


# ---------------------------------------------------------------------------


class RebuildTests(BoardCase):
    def build_history(self) -> list[str]:
        """Jobs in several states, all through the CLI (so every update was incremental)."""
        a = self.create("First change")
        self.ready_preflight(a)
        self.ok("job", "advance", a)
        self.ok("job", "set-status", a, "waiting-human", "--reason", "Check the wording", "--kind", "proposal")
        b = self.create("Second change", "bugfix")
        self.ok("job", "set-status", b, "blocked", "--reason", "No access to the channel")
        c = self.create("Third change")
        self.ok("job", "set-status", c, "rejected", "--reason", "Out of scope")
        d = self.create("Fourth change")
        self.ok("job", "split", d, "--titles", "Part one", "Part two")
        self.ok("queue", "add", "Something for later")
        self.tw.add_rule(self.client, 2)
        self.ok("rules", "index")
        return [a, b, c, d]

    def test_incremental_equals_rebuild(self) -> None:
        self.build_history()
        incremental = sb.snapshot(self.root)
        self.ok("board", "rebuild")
        self.assertEqual(sb.snapshot(self.root), incremental)
        # And from nothing at all.
        shutil.rmtree(sb.board_dir(self.root))
        self.ok("board", "rebuild")
        self.assertEqual(sb.snapshot(self.root), incremental)

    def test_rebuild_one_client_and_stale_files(self) -> None:
        self.build_history()
        folder = sb.board_dir(self.root) / "c"
        atomic_write_text(folder / "gone" / "state.js", "__af_client(\"gone\", {});\n")
        atomic_write_text(folder / "demo-shop" / "a" / "retired.js", "__af_agent(\"demo-shop\", \"retired\", {});\n")
        atomic_write_text(folder / "demo-shop" / "w" / "2001-W01.js", "__af_week(\"demo-shop\", \"2001-W01\", {});\n")
        out = self.ok("board", "rebuild", "--client", "demo-shop")
        self.assertEqual(out["clients"], ["demo-shop"])
        self.assertFalse((folder / "demo-shop" / "a" / "retired.js").exists())
        self.assertFalse((folder / "demo-shop" / "w" / "2001-W01.js").exists())
        self.assertTrue((folder / "gone").exists())  # one client only
        self.ok("board", "rebuild")
        self.assertFalse((folder / "gone").exists())

    def test_unreadable_client(self) -> None:
        atomic_write_text(self.client.dir.parent / "broken" / "project.json", "{ not json")
        (self.client.dir.parent / "no-project").mkdir()
        self.ok("board", "rebuild")
        clients = {c["slug"]: c for c in sb.payload(sb.board_dir(self.root) / "workspace.js")["clients"]}
        self.assertEqual(clients["broken"], {"slug": "broken", "name": "broken", "readable": False})
        self.assertFalse(clients["no-project"]["readable"])
        self.assertFalse((sb.board_dir(self.root) / "c" / "broken").exists())

    def test_backfill_without_event_log(self) -> None:
        ids = self.build_history()
        with_log = sb.snapshot(self.root)
        self.client.events_path.unlink()
        self.ok("board", "rebuild")
        without = sb.snapshot(self.root)
        weeks = [k for k in with_log if "/w/" in k]
        self.assertEqual(weeks, [k for k in without if "/w/" in k])
        finished = {j["id"] for k in weeks for j in without[k][2]["jobs"]}
        self.assertEqual(finished, {ids[2], ids[3]})
        state = without["c/demo-shop/state.js"][1]
        self.assertTrue(state["events"])  # replayed from the job histories

    def test_week_files_survive_deleted_job_folders(self) -> None:
        ids = self.build_history()
        before = sb.snapshot(self.root)
        shutil.rmtree(self.client.jobs_dir / ids[2])
        self.ok("board", "rebuild")
        after = sb.snapshot(self.root)
        week = next(k for k in before if "/w/" in k)
        self.assertEqual([j["id"] for j in after[week][2]["jobs"]], [j["id"] for j in before[week][2]["jobs"]])


class SchemaTests(BoardCase):
    def test_workspace_file_with_another_schema_rebuilds_everything(self) -> None:
        jid = self.create()
        self.ok("job", "set-status", jid, "cancelled", "--reason", "No")
        expected = sb.snapshot(self.root)
        folder = sb.board_dir(self.root)
        for week in (folder / "c" / "demo-shop" / "w").iterdir():
            week.unlink()
        atomic_write_text(folder / "workspace.js", "__af_workspace({\"schema\": 0});\n")
        self.ok("queue", "add", "Anything")
        expected["c/demo-shop/state.js"][1]["queue"] = [{"type": None, "text": "Anything", "from": None,
                                                          "from_title": None, "from_week": None}]
        self.assertEqual(sb.snapshot(self.root), expected)

    def test_client_file_unreadable_or_old_rebuilds_that_client(self) -> None:
        jid = self.create()
        self.ok("job", "set-status", jid, "cancelled", "--reason", "No")
        expected = sb.snapshot(self.root)
        folder = sb.board_dir(self.root) / "c" / "demo-shop"
        for bad in ("__af_client(\"demo-shop\", {\"schema\": 0});\n", "garbage", None):
            for week in (folder / "w").iterdir():
                week.unlink()
            if bad is None:
                (folder / "state.js").unlink()
            else:
                atomic_write_text(folder / "state.js", bad)
            self.ok("queue", "list")  # not a trigger: nothing happens
            self.ok("context", "touch", "glossary")
            current = sb.snapshot(self.root)
            self.assertEqual(sorted(current), sorted(expected))

    def test_dashboard_rebuilds_an_old_board(self) -> None:
        plugin = sb.stub_plugin(self.tmp)
        atomic_write_text(sb.board_dir(self.root) / "workspace.js", "__af_workspace({\"schema\": 0});\n")
        code, out, err = self.dashboard(plugin)
        self.assertEqual(code, 0, err)
        self.assertEqual(sb.payload(sb.board_dir(self.root) / "workspace.js")["schema"], board.SCHEMA)

    def dashboard(self, plugin: Path, *extra: str) -> tuple[int, object, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["dashboard", *extra], plugin_root=plugin, cwd=self.root)
        return code, json.loads(out.getvalue()), err.getvalue()


class DashboardTests(SchemaTests):
    def test_copies_the_page_and_says_where(self) -> None:
        plugin = sb.stub_plugin(self.tmp)
        code, out, err = self.dashboard(plugin)
        self.assertEqual(code, 0, err)
        page = sb.board_dir(self.root) / "index.html"
        self.assertEqual(page.read_text(encoding="utf-8"), sb.STUB_PAGE)
        self.assertEqual(set(out), {"dir", "page", "url"})
        self.assertEqual(out["page"], page.as_posix())
        self.assertTrue(out["url"].startswith("file:///"))

    def test_open_uses_webbrowser(self) -> None:
        plugin = sb.stub_plugin(self.tmp)
        with mock.patch("agentfactory.board.webbrowser.open", return_value=True) as opened:
            code, out, _ = self.dashboard(plugin, "--open")
        self.assertEqual(code, 0)
        opened.assert_called_once_with(out["url"])

    def test_refuses_without_the_page(self) -> None:
        plugin = sb.stub_plugin(self.tmp, page=False)
        code, out, err = self.dashboard(plugin)
        self.assertEqual(code, 2)
        self.assertTrue(out["refused"])
        self.assertIn("dashboard/index.html", out["reason"])

    def test_creates_a_missing_board(self) -> None:
        shutil.rmtree(sb.board_dir(self.root))
        code, _, err = self.dashboard(sb.stub_plugin(self.tmp))
        self.assertEqual(code, 0, err)
        self.assertIn("c/demo-shop/state.js", sb.files(self.root))


# ---------------------------------------------------------------------------


class BestEffortTests(BoardCase):
    def run_both(self, args: list[str], breaker) -> None:
        """The same command with a working and a broken board: same stdout and exit code."""
        twin = self.tmp / "twin"
        shutil.copytree(self.root, twin / "ws")
        client_twin = twin / "ws" / "clients" / "demo-shop"
        code_ok, out_ok, err_ok = support.run_main(args, client_twin)
        with breaker():
            code_bad, out_bad, err_bad = support.run_main(args, self.client.dir)
        self.assertEqual((code_bad, out_bad), (code_ok, out_ok))
        self.assertNotIn("board not updated", err_ok)
        self.assertIn("agentfactory: board not updated:", err_bad)

    def test_writer_error(self) -> None:
        self.run_both(["queue", "add", "Fix the hours"],
                      lambda: mock.patch.object(board.Writer, "update", side_effect=RuntimeError("disk full")))

    def test_board_folder_is_a_file(self) -> None:
        def breaker():
            shutil.rmtree(sb.board_dir(self.root))
            atomic_write_text(sb.board_dir(self.root), "not a folder")
            return mock.patch.object(board, "LOCK_WAIT_SECONDS", 0.1)
        self.run_both(["queue", "add", "Fix the hours"], breaker)

    def test_lock_held(self) -> None:
        def breaker():
            lock = FileLock(sb.board_dir(self.root) / board.LOCK_FILE, wait_seconds=0)
            lock.acquire()
            self.addCleanup(lock.release)
            return mock.patch.object(board, "LOCK_WAIT_SECONDS", 0.2)
        self.run_both(["queue", "add", "Fix the hours"], breaker)

    def test_missing_module_does_not_break_commands(self) -> None:
        import agentfactory

        delattr(agentfactory, "board")
        self.addCleanup(setattr, agentfactory, "board", board)
        with mock.patch.dict("sys.modules", {"agentfactory.board": None}):
            code, out, err = support.run_main(["queue", "add", "Fix the hours"], self.client.dir)
        self.assertEqual(code, 0)
        self.assertTrue(out["ok"])
        self.assertIn("board not updated", err)

    def test_job_save_survives_a_broken_board(self) -> None:
        store = jobs.JobStore(self.client, support.load_flows())
        with mock.patch.object(board, "mark_job_saved", side_effect=RuntimeError("boom")):
            job = jobs.create(store, "enhancement", "Still saved", agent="sales")
        self.assertTrue((self.client.jobs_dir / job["id"] / "job.json").is_file())


# ---------------------------------------------------------------------------


PLANTS = {
    "secret": "sk-ant-PLANTEDsecret0123456789abcdef",
    "bearer": "PLANTEDbearer0123456789abcdefghij",
    "url": "https://planted-hooks.example.com/webhook/PLANTEDpath",
    "phone": "+54 9 11 4321-0987",
    "email": "planted.person@example.com",
    "workflow_id": "wfPLANTEDworkflow77",
    "version_id": "verPLANTEDversion88",
    "execution_id": "execPLANTED99",
    "credential": "PLANTEDcredentialName",
    "prefix": "mcp__planted_prefix__",
    "approver": "PLANTEDApproverName",
    "when": "PLANTEDwhenLine",
    "judge": "PLANTEDjudgeQuestion",
    "quote": "PLANTEDjudgeQuote",
    "prompt": "PLANTEDpromptText",
    "transcript": "PLANTEDtranscriptText",
    "webhook_path": "PLANTEDwebhookPath",
}


class AllowListTests(BoardCase):
    def plant(self) -> None:
        tw, client, p = self.tw, self.client, PLANTS
        config = tw.ws.config
        config["instances"]["main"]["connector_prefix"] = p["prefix"]
        config["instances"]["main"]["credential_types"] = [p["credential"]]
        tw.ws.save_config()
        agent_dir = client.agent_dir("sales")
        data = json.loads((agent_dir / "agent.json").read_text(encoding="utf-8"))
        data["workflows"][0]["id"] = p["workflow_id"]
        data["workflows"][0]["published_version"] = p["version_id"]
        data["ai"] = {"agent_nodes": ["Agent"], "model_nodes": [], "memory_node": None, "prompts": [],
                      "tools": [{"name": "lookup", "workflow": "main", "node": "lookup", "effect": "read",
                                 "file": "prompts/tools/lookup.md", "parameter": "/toolDescription", "approval": None}],
                      "controls": {}}
        data["test_door"] = {"workflow": "main", "trigger_node": "Door", "input": "webhook", "capture_node": "Out",
                             "reply_field": "text", "gates": [], "live_only_nodes": [], "tenant": "test",
                             "protection": f"Header auth on {p['webhook_path']} {p['url']}"}
        data["credentials_required"] = [p["credential"]]
        data["status"] = "live"
        atomic_write_json(agent_dir / "agent.json", data)
        atomic_write_text(agent_dir / "prompts" / "tools" / "lookup.md",
                          f"Looks things up for {p['approver']}; call {p['phone']} or {p['url']} ({p['email']}).\n"
                          f"{p['prompt']}\n")
        atomic_write_text(agent_dir / "prompts" / "system.md", p["prompt"] + "\n")
        atomic_write_text(agent_dir / "tests" / "SC-020-planted.md",
                          "---\nid: SC-020\ntitle: Planted mail " + p["email"] + "\nrules: []\ntags: []\n"
                          "level: behavior\nstatus: active\n---\n## Given\nA customer.\n\n## When\n"
                          f"- user: \"{p['when']}\"\n\n## Then\n- replies_count: >=1\n\n## Judge\n- {p['judge']}?\n")
        atomic_write_text(agent_dir / "tests" / "judge-labels.jsonl",
                          json.dumps({"scenario": "SC-020", "q": 1, "question": p["judge"], "judge": "yes",
                                      "owner": "yes", "job": "x", "run": 1, "by": p["approver"], "at": "x"}) + "\n")
        atomic_write_text(agent_dir / "go-live.md", "---\nstatus: draft\n---\n- [ ] Call " + p["phone"] + "\n"
                          "- [ ] " + p["approver"] + " confirms the number\n")
        atomic_write_json(agent_dir / "debt.json", {"schema_version": 1, "findings": [
            {"rule": "error-workflow", "workflow": "main", "node": "Send to " + p["url"], "since": "2026-12-01",
             "job": "x"}]})
        releases = [{"n": 1, "at": iso(_dt.datetime.now(_dt.timezone.utc)), "job": "20261201-001-x", "kind": "release",
                     "workflows": {"main": {"id": p["workflow_id"], "version_id": p["version_id"],
                                            "sha256": "ab" * 32, "settings_sha256": "cd" * 32}},
                     "snapshot": "snapshots/r001", "gate": {"mode": "full", "risk": "red", "scenarios": 1,
                                                            "passed": 1, "tokens": {}},
                     "approval": {"by": p["approver"], "at": "2026-12-01T00:00:00.000Z"}}]
        atomic_write_text(agent_dir / "releases.jsonl", "".join(json.dumps(r) + "\n" for r in releases))
        tw.fill_context(client, "business")
        business = client.dir / "context" / "business.md"
        text = business.read_text(encoding="utf-8").replace(
            "Invented answer for what it is.",
            f"We sell plants. Call {p['phone']}, {p['url']}, {p['email']}. {p['approver']} runs it.")
        atomic_write_text(business, text)
        atomic_write_text(client.dir / "queue.md", f"# Queue\n\n- [ ] Write to {p['email']} about {p['url']}\n"
                                                   f"- [ ] Ask {p['approver']} about the hours\n")
        tw.add_rule(client, 4)
        rule = client.dir / "rules" / "BR-004-demo-rule.md"
        atomic_write_text(rule, rule.read_text(encoding="utf-8").replace(
            "Demo rule 4", f"Never share {p['phone']} without {p['approver']}"))

        jid = self.create(f"Send the bearer Bearer {p['bearer']}")
        job_dir = client.jobs_dir / jid
        self.ok("job", "set-status", jid, "waiting-human", "--reason", f"Key {p['secret']} at {p['url']}")
        self.ok("job", "approve", jid, "--by", p["approver"])
        self.ok("job", "set-status", jid, "needs-info", "--reason", f"{p['approver']} wants to read it again")
        self.create(f"Show {p['approver']} the new greeting")
        gate = {"pass": False, "mode": "full", "risk": "red",
                "versions": {"main": {"workflow_id": p["workflow_id"], "version_id": p["version_id"], "sha256": "ef" * 32}},
                "can_auto_publish": False, "reviews_required": [], "warnings": [f"workflow {p['workflow_id']}"],
                "reasons": [f"The export of main is of workflow {p['workflow_id']} version {p['version_id']}"],
                "rules": [], "structure": [{"rule": "no-secrets", "workflow": "main", "node": p["phone"],
                                            "severity": "error", "pass": False, "known": False,
                                            "detail": f"secret {p['secret']}"}],
                "changes": [{"workflow": "main", "kind": "node-credentials", "node": "HTTP", "risk": "red",
                             "reason": f"credential {p['credential']}"}],
                "counts": {"nodes_changed": 1, "files_changed": 1},
                "exam": {"mode": "full", "scenarios": 1, "passed": 1, "failed": [], "skipped": [],
                         "manual": [{"scenario": "SC-020", "result": "pass", "by": p["approver"]}],
                         "executions": 1, "tokens": {"input": 1, "output": 1, "cache_read": None},
                         "budget_exhausted": False, "imported_evidence": 0, "untested_behavior": False,
                         "uncalibrated_questions": [{"scenario": "SC-020", "q": 1, "question": p["judge"]}],
                         "results": [{"scenario": "SC-020", "level": "behavior", "runs": 1, "passed": 1, "result": "pass"}]},
                "at": "2026-12-01T00:00:00.000Z"}
        atomic_write_json(job_dir / "gate.json", gate)
        store = jobs.JobStore(client, support.load_flows())
        jobs.record_gate(store, jid, {"pass": False, "mode": "full", "risk": "red",
                                      "versions": {"main": p["version_id"]}, "can_auto_publish": False,
                                      "reviews_required": [], "at": gate["at"]},
                         f"failed: workflow {p['workflow_id']}")
        (job_dir / "raw" / "evidence").mkdir(parents=True, exist_ok=True)
        atomic_write_json(job_dir / "raw" / "evidence" / "SC-020-run1.json",
                          {"turns": [{"execution_id": p["execution_id"], "replies": [p["transcript"]]}]})
        atomic_write_text(job_dir / "raw" / "transcripts" / "SC-020-run1.md", p["transcript"] + "\n")
        atomic_write_text(job_dir / "judgments.jsonl", json.dumps({"scenario": "SC-020", "quote": p["quote"]}) + "\n")
        self.ok("job", "set-status", jid, "cancelled", "--reason", f"Mail {p['email']}")

    def test_nothing_planted_reaches_the_board(self) -> None:
        self.plant()
        self.ok("board", "rebuild")
        text = sb.all_text(self.root)
        for name, value in PLANTS.items():
            self.assertNotIn(value, text, f"planted {name} reached the board")
        for fragment in ("4321-0987", "planted-hooks", "PLANTEDsecret", "planted.person"):
            self.assertNotIn(fragment, text)
        self.assertNotIn(PLANTS["approver"].lower(), text.lower())  # also in job ids, which are lowercase
        self.assertIn(board.MASK, text)

    def test_redacted_fields_keep_their_place(self) -> None:
        self.plant()
        self.ok("board", "rebuild")
        state = sb.payload(sb.board_dir(self.root) / "c" / "demo-shop" / "state.js")
        self.assertIn(board.MASK, state["client"]["summary"])
        self.assertEqual(state["queue"][0]["text"], f"Write to {board.MASK} about {board.MASK}")
        self.assertEqual(state["queue"][1]["text"], f"Ask {board.MASK} about the hours")
        agent = sb.payload(sb.board_dir(self.root) / "c" / "demo-shop" / "a" / "sales.js")
        self.assertEqual(agent["agent"]["live"]["approved"], True)
        self.assertEqual(agent["releases"][0]["gate"]["scenarios"], 1)
        self.assertIn(board.MASK, agent["tools"][0]["summary"])
        for event in state["events"]:
            if event["event"] in ("approved", "gate"):
                self.assertEqual(event["note"], "")


# ---------------------------------------------------------------------------


def _folded(text: str) -> str:
    """Lowercase, without accents: how a name is searched for on the board."""
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()


class ApproverNameTests(BoardCase):
    """Every recorded approver name is masked in every text of the client's board, ids included (16.2)."""

    NAME = "Marisol Echeverría"

    def test_approver_name_never_reaches_the_board(self) -> None:
        jid = self.create()
        self.ok("job", "approve", jid, "--by", self.NAME)
        self.ready_preflight(jid)
        self.ok("job", "advance", jid, "--note", f"Aprobado por {self.NAME} en la conversación")
        self.artifact(jid, "understand")
        self.ok("job", "advance", jid, "--note", "Marisol prefiere el tono formal")
        self.ok("job", "set-status", jid, "waiting-human", "--reason", "ECHEVERRIA lo revisa el lunes")
        later = self.create("Mostrarle a Marisol el saludo nuevo")
        self.assertNotIn("marisol", later)
        self.ok("job", "set-status", later, "cancelled", "--reason", "Marisol prefiere esperar")
        text = _folded(sb.all_text(self.root))
        for word in ("marisol", "echeverria"):
            self.assertNotIn(word, text)
        state = self.state()
        notes = [e["note"] for e in state["events"] if e["job"] == jid and e["event"] == "advanced"]
        self.assertIn(f"Aprobado por {board.MASK} en la conversación", notes)
        self.assertIn(f"{board.MASK} prefiere el tono formal", notes)
        job = next(j for j in state["jobs"] if j["id"] == jid)
        self.assertEqual(job["reason"], f"{board.MASK} lo revisa el lunes")
        before = sb.snapshot(self.root)
        self.ok("board", "rebuild")
        self.assertEqual(sb.snapshot(self.root), before)

    def test_a_later_approver_is_masked_in_older_weeks(self) -> None:
        old = self.create()
        self.ok("job", "set-status", old, "cancelled", "--reason", "Lo pidió Ramiro por teléfono")
        self.assertIn("ramiro", _folded(sb.all_text(self.root)))  # not an approver yet: plain text
        jid = self.create("Change the farewell")
        self.ok("job", "approve", jid, "--by", "Ramiro Quintana")  # incremental update
        self.assertNotIn("ramiro", _folded(sb.all_text(self.root)))
        before = sb.snapshot(self.root)
        self.ok("board", "rebuild")
        self.assertEqual(sb.snapshot(self.root), before)

    def test_every_source_of_names(self) -> None:
        from agentfactory import people

        jid = self.create()
        self.ok("job", "approve", jid, "--by", "Delfina Arce")
        self.ok("job", "approve", jid, "--by", "Bautista Ledesma", "--scope", "settings")
        job_dir = self.client.jobs_dir / jid
        atomic_write_json(job_dir / "gate.json", {"exam": {"manual": [{"scenario": "SC-001", "by": "Celeste Ibarra"}]}})
        atomic_write_json(job_dir / "raw" / "exam-state.json", {"manual": {"SC-002": {"by": "Joaquín Ferro"}}})
        agent_dir = self.client.agent_dir("sales")
        atomic_write_text(agent_dir / "releases.jsonl", json.dumps({"n": 1, "approval": {"by": "Lucía Benítez"}}) + "\n")
        atomic_write_text(agent_dir / "tests" / "judge-labels.jsonl", json.dumps({"by": "Tobías Sanz"}) + "\n")
        project = json.loads((self.client.dir / "project.json").read_text(encoding="utf-8"))
        project.setdefault("publish", {})["approvers"] = ["Ofelia Ruiz"]
        atomic_write_json(self.client.dir / "project.json", project)
        with jobs.JobStore(self.client, support.load_flows()).mutate(jid) as job:
            job["approval"] = None  # a loop back cleared it: the history note still names the person
        found = people.collect(self.client.dir)
        self.assertEqual(found, sorted(["Bautista Ledesma", "Celeste Ibarra", "Delfina Arce", "Joaquín Ferro",
                                        "Lucía Benítez", "Ofelia Ruiz", "Tobías Sanz"]))
        # A deleted job folder still counts through its terminal record in the log.
        self.ok("job", "set-status", jid, "cancelled", "--reason", "Done elsewhere")
        shutil.rmtree(job_dir)
        self.assertIn("Delfina Arce", people.collect(self.client.dir))

    def test_matching(self) -> None:
        from agentfactory import people

        names = people.pattern(["Ramón Ab", "Al"])
        self.assertEqual(names.sub("•", "Ramon, RAMÓN y ramón-ab"), "•, • y •")
        self.assertEqual(names.sub("•", "Ramón Ab firmó; Ab solo no"), "• firmó; Ab solo no")  # short word: full name only
        self.assertEqual(names.sub("•", "Al final, Alberto"), "• final, Alberto")
        self.assertIsNone(people.pattern([]))
        self.assertIsNone(people.pattern(["  ", "123"]))


class CleanTextTests(unittest.TestCase):
    """One cutting rule for every text, the client summary and the tool summary (SPEC 16.2)."""

    def test_clip_never_cuts_inside_a_word(self) -> None:
        self.assertEqual(board.clip("hola mundo", 10), "hola mundo")
        self.assertEqual(board.clip("hola mundo cruel", 12), "hola mundo…")
        self.assertEqual(board.clip("hola mundo cruel", 11), "hola mundo…")
        self.assertEqual(board.clip("hola mundo cruel", 10), "hola…")
        self.assertEqual(board.clip("hola, mundo cruel", 11), "hola…")  # no comma left before the ellipsis
        self.assertEqual(board.clip("holamundocruel", 8), "holamun…")  # one word longer than the room
        for limit in range(1, 40):
            text = board.clip("Primero usá inicio de consulta para saber la sucursal", limit)
            self.assertLessEqual(len(text), limit)
        self.assertEqual(board.redact("palabra " * 80), ("palabra " * 50).strip() + "…")
        self.assertLessEqual(len(board.redact("palabra " * 80)), board.MAX_TEXT)

    def test_summary_is_one_clean_line(self) -> None:
        paragraph = ("Vende **macetas** de barro (prompt del nodo «Agente» § ROL) (unconfirmed). Ante sus clientes se "
                     "llama __Vivero Uno__ (dueño, 2026-12-08); guarda el stock en `planilla_stock` y en "
                     "[su catálogo](https://catalogo.example/x) (fuente (anidada)) .")
        self.assertEqual(board.summary_text(paragraph),
                         "Vende macetas de barro. Ante sus clientes se llama Vivero Uno; guarda el stock en "
                         "planilla_stock y en su catálogo.")
        long = board.summary_text("Una frase larga (con nota) " * 30)
        self.assertLessEqual(len(long), board.SUMMARY_CHARS)
        self.assertTrue(long.endswith("larga…") or long.endswith("frase…") or long.endswith("Una…"), long)
        self.assertNotIn("(", long)

    def test_tool_summary_is_the_first_sentence(self) -> None:
        line = ("Usá esta herramienta **cada vez** que el cliente pregunte por stock. Primero usá `inicio` "
                "para saber la sucursal.")
        self.assertEqual(board.tool_summary_text(line), "Usá esta herramienta cada vez que el cliente pregunte por stock.")
        self.assertEqual(board.tool_summary_text("Busca stock; devuelve cantidad."), "Busca stock")
        self.assertEqual(board.tool_summary_text("## Busca propiedades por barrio"), "Busca propiedades por barrio")
        long = board.tool_summary_text("Usá esta herramienta " + "siempre " * 40 + ". Después otra cosa.")
        self.assertLessEqual(len(long), board.TOOL_SUMMARY_CHARS)
        self.assertTrue(long.endswith("siempre…"), long)


class OwnerTextTests(BoardCase):
    """What the orchestrator writes for the owner keeps its spelling, from the command line to the board."""

    TITLE = "Saludo de fin de año: ¿cómo despedirse? Ñandú, acción, pingüino"
    NOTE = "Quedó claro qué cambia: sólo el saludo de diciembre, nada más."
    REASON = "¿Confirmás que el saludo diga «¡Felices fiestas!» en vez de «Hola»? Lo necesito para seguir."
    QUEUE = "Revisar el horario de atención en enero según lo que diga el dueño"

    def run_cli(self, *args: str) -> object:
        # A real process, with the platform's default encodings (no PYTHONIOENCODING, no UTF-8 mode), as a
        # Windows console runs it: the arguments still arrive and are stored as typed.
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
        env[workspace.TEMPLATES_ENV] = str(support.TEMPLATES)
        env["PYTHONUTF8"] = "0"
        proc = subprocess.run([sys.executable, str(support.CLI), *args], cwd=str(self.client.dir),
                              capture_output=True, env=env, timeout=60)
        stderr = proc.stderr.decode("utf-8", errors="replace")
        self.assertEqual(proc.returncode, 0, f"{args}: {stderr}")
        self.assertNotIn("board not updated", stderr)
        return json.loads(proc.stdout.decode("ascii"))

    def test_spelling_survives_to_job_json_and_board(self) -> None:
        jid = self.run_cli("job", "create", "--type", "enhancement", "--title", self.TITLE, "--agent", "sales")["id"]
        self.assertRegex(jid, r"^[a-z0-9-]+$")
        self.assertIn("ano", jid)  # the slug is ASCII: año -> ano, only in the id
        self.ready_preflight(jid)
        self.run_cli("job", "advance", jid, "--note", self.NOTE)
        self.run_cli("job", "set-status", jid, "waiting-human", "--reason", self.REASON)
        self.run_cli("queue", "add", f"{self.QUEUE} (from {jid})")
        job = json.loads((self.client.jobs_dir / jid / "job.json").read_text(encoding="utf-8"))
        self.assertEqual(job["title"], self.TITLE)
        self.assertEqual(job["status_reason"], self.REASON)
        self.assertIn(self.NOTE, [e["note"] for e in job["history"]])
        state = self.state()
        card = next(j for j in state["jobs"] if j["id"] == jid)
        self.assertEqual(card["title"], self.TITLE)
        self.assertEqual(card["reason"], self.REASON)
        self.assertIn(self.NOTE, [e["note"] for e in state["events"] if e["job"] == jid])
        self.assertEqual(state["queue"][0]["text"], self.QUEUE)
        self.assertEqual(state["queue"][0]["from_title"], self.TITLE)
        self.assertIn(r"a\u00f1o", (sb.board_dir(self.root) / "c" / "demo-shop" / "state.js").read_text(encoding="ascii"))


class QueueOriginTests(BoardCase):
    """A queue line's trailing ``(from <job id>)`` becomes ``from``, ``from_title`` and ``from_week`` (16.2)."""

    def test_origin_of_a_request(self) -> None:
        finished = self.create("Change the farewell")
        self.ok("job", "set-status", finished, "cancelled", "--reason", "Done elsewhere")
        open_job = self.create("Change the greeting again")
        self.ok("queue", "add", f"Say goodbye in two languages (from {finished})", "--type", "enhancement")
        self.ok("queue", "add", f"Ask the hours first (from {open_job})")
        self.ok("queue", "add", "Old idea (from 20240101-007-gone-job)")
        self.ok("queue", "add", "A note (from the owner)")
        queue = self.state()["queue"]
        week = next(w["id"] for w in self.state()["weeks"])
        self.assertEqual(queue[0], {"type": "enhancement", "text": "Say goodbye in two languages", "from": finished,
                                    "from_title": "Change the farewell", "from_week": week})
        self.assertIn(finished, [r["id"] for r in sb.payload(sb.board_dir(self.root) / "c" / self.client.slug / "w"
                                                             / f"{week}.js")["jobs"]])
        self.assertEqual(queue[1], {"type": None, "text": "Ask the hours first", "from": open_job,
                                    "from_title": "Change the greeting again", "from_week": None})
        self.assertEqual(queue[2], {"type": None, "text": "Old idea", "from": "20240101-007-gone-job",
                                    "from_title": None, "from_week": None})
        self.assertEqual(queue[3], {"type": None, "text": "A note (from the owner)", "from": None,
                                    "from_title": None, "from_week": None})
        before = sb.snapshot(self.root)
        self.ok("board", "rebuild")
        self.assertEqual(sb.snapshot(self.root), before)


class WeekTests(BoardCase):
    def local(self, *parts: int) -> str:
        return iso(_dt.datetime(*parts).astimezone())

    def test_local_iso_week(self) -> None:
        self.assertEqual(board.local_week(self.local(2026, 12, 6, 23, 30)), "2026-W49")
        self.assertEqual(board.local_week(self.local(2026, 12, 7, 0, 30)), "2026-W50")
        self.assertEqual(board.local_week(self.local(2027, 1, 1, 12, 0)), "2026-W53")
        self.assertEqual(board.local_week(self.local(2024, 12, 30, 12, 0)), "2025-W01")
        self.assertIsNone(board.local_week("not a date"))

    def test_finished_at_stages_and_waiting_add_up(self) -> None:
        jid = self.create()
        store = jobs.JobStore(self.client, support.load_flows())
        base = _dt.datetime(2026, 12, 7, 9, 0).astimezone()
        steps = [(0, "created", None, "preflight"), (30, "advanced", "preflight", "understand"),
                 (90, "status", "active", "waiting-human"), (210, "resumed", "waiting-human", "active"),
                 (240, "status", "active", "cancelled")]
        with store.mutate(jid) as job:
            job["history"] = [{"at": iso(base + _dt.timedelta(minutes=m)), "event": e, "from": f, "to": t, "note": ""}
                              for m, e, f, t in steps]
            job["created_at"] = job["history"][0]["at"]
            job["status"] = "cancelled"
        self.ok("board", "rebuild")
        week = board.local_week(iso(base + _dt.timedelta(minutes=240)))
        record = sb.payload(sb.board_dir(self.root) / "c" / "demo-shop" / "w" / f"{week}.js")["jobs"][0]
        self.assertEqual(record["finished_at"], iso(base + _dt.timedelta(minutes=240)))
        stages = {s["stage"]: s["seconds"] for s in record["stages"]}
        self.assertEqual(stages["preflight"], 30 * 60)
        self.assertEqual(stages["understand"], 90 * 60)
        self.assertEqual(record["waiting_seconds"], {"needs-info": 0, "waiting-human": 120 * 60, "blocked": 0})
        self.assertEqual([s["stage"] for s in record["stages"]], record_plan(self.client, jid))
        self.assertEqual(record["plan"], record_plan(self.client, jid))
        total = sum(stages.values()) + sum(record["waiting_seconds"].values())
        self.assertEqual(total, 240 * 60)
        self.assertIsNone(record["first_pass"])
        self.assertEqual(record["outcome"], "not-delivered")

    def test_kind_and_waiting_since(self) -> None:
        cases = [({"status": "active"}, None), ({"status": "blocked", "status_kind": None}, "blocked"),
                 ({"status": "needs-info"}, "question"),
                 ({"status": "waiting-human", "stage": "deliver"}, "publish"),
                 ({"status": "waiting-human", "stage": "decide"}, "proposal"),
                 ({"status": "waiting-human", "stage": "specify"}, "exam"),
                 ({"status": "waiting-human", "stage": "verify"}, "manual-test"),
                 ({"status": "waiting-human", "stage": "build"}, None),
                 ({"status": "waiting-human", "stage": "understand", "status_kind": None}, None),
                 ({"status": "waiting-human", "stage": "build", "status_kind": "approval"}, None),  # not a kind
                 ({"status": "waiting-human", "stage": "deliver", "status_kind": "settings"}, "settings")]
        for job, kind in cases:
            self.assertEqual(board._kind(job), kind, job)
        history = [{"at": "1", "event": "created", "to": "preflight"},
                   {"at": "2", "event": "status", "to": "waiting-human"},
                   {"at": "3", "event": "approved"},
                   {"at": "4", "event": "status", "to": "waiting-human"}]
        self.assertEqual(board._waiting_since({"status": "waiting-human", "history": history}), "4")
        self.assertEqual(board._waiting_since({"status": "waiting-human", "history": history[:3]}), "2")
        self.assertIsNone(board._waiting_since({"status": "active", "history": history}))


class ReasonTests(BoardCase):
    """``reason`` and notes carry the agent's words, never the engine's own sentences (owned by jobs.py)."""

    def week_record(self, jid: str) -> dict:
        for path in sorted((sb.board_dir(self.root) / "c" / "demo-shop" / "w").glob("*.js")):
            for record in sb.payload(path)["jobs"]:
                if record["id"] == jid:
                    return record
        self.fail(f"no week record for {jid}")

    def exhaust(self, reason: str) -> str:
        jid = self.create()
        with jobs.JobStore(self.client, support.load_flows()).mutate(jid) as job:
            job["stage"] = "review"
            job["attempt"] = job["max_attempts"]
            job["gate"] = {"pass": True, "mode": "light", "risk": "yellow", "versions": {}, "can_auto_publish": False,
                           "reviews_required": ["workflow"], "at": job["created_at"]}
        code, out, err = self.cli("job", "back", jid, "--to", "build", "--reason", reason)
        self.assertNotIn("board not updated", err)
        self.assertEqual(out["status"] if "status" in out else out["job"]["status"], "blocked", out)
        return jid

    def test_the_sentences_live_in_jobs(self) -> None:
        text = jobs.exhausted_reason(3, "Still wrong")
        self.assertEqual(jobs.EXHAUSTED_PATTERN.sub("", text), "Still wrong")
        self.assertEqual(jobs.split_reason(["a", "b"]), jobs.SPLIT_PREFIX + "a, b")

    def test_exhausted_job_gives_the_agent_words(self) -> None:
        jid = self.exhaust("The quote is still wrong, call +54 9 11 5555-0000")
        stored = json.loads((self.client.jobs_dir / jid / "job.json").read_text(encoding="utf-8"))
        self.assertTrue(jobs.EXHAUSTED_PATTERN.match(stored["status_reason"]))  # the engine keeps its sentence
        job = next(j for j in self.state()["jobs"] if j["id"] == jid)
        self.assertEqual((job["status"], job["kind"]), ("blocked", "blocked"))
        self.assertEqual(job["reason"], "The quote is still wrong, call •••")
        self.assertEqual([h["note"] for h in job["history"] if h["event"] == "blocked"], [job["reason"]])
        self.ok("job", "set-status", jid, "cancelled", "--reason", "Replaced by a new job")
        record = self.week_record(jid)
        self.assertEqual(record["reason"], "Replaced by a new job")
        self.assertEqual([h["note"] for h in record["history"] if h["event"] == "blocked"],
                         ["The quote is still wrong, call •••"])
        self.assertNotIn("Attempts exhausted", sb.all_text(self.root))

    def test_nothing_left_after_the_sentence_is_null(self) -> None:
        jid = self.create()
        with jobs.JobStore(self.client, support.load_flows()).mutate(jid) as job:
            job["status"] = "blocked"
            job["status_reason"] = jobs.exhausted_reason(3, "  ")
        self.ok("board", "rebuild")
        self.assertIsNone(next(j for j in self.state()["jobs"] if j["id"] == jid)["reason"])

    def test_split_job_has_no_reason(self) -> None:
        jid = self.create()
        self.ok("job", "split", jid, "--titles", "First part", "Second part")
        record = self.week_record(jid)
        self.assertEqual(record["status"], "split")
        self.assertIsNone(record["reason"])
        self.assertEqual(len(record["children"]), 2)
        self.assertEqual(record["plan"], record_plan(self.client, jid))
        self.assertNotIn(jobs.SPLIT_PREFIX, sb.all_text(self.root))


def record_plan(client, jid):
    return json.loads((client.jobs_dir / jid / "job.json").read_text(encoding="utf-8"))["plan"]


class UntestedCauseTests(unittest.TestCase):
    """The open-risk item for an agent whose last exam left behavior untested says why (SPEC 16.4)."""

    class _Data:
        rules: list = []

    def cause(self, exam: dict | None, door: bool = True) -> str | None:
        agent = {"slug": "sales", "status": "live", "test_door": door, "exam": exam, "live": {"at": "2026-12-01"},
                 "held": None}
        items = board._open_items(self._Data(), [], [agent], {"sales": {"debt": [], "go_live": None}}, [])
        return items[0]["detail"]["cause"] if items else None

    def test_causes(self):
        self.assertEqual(self.cause(None, door=False), "no-test-door")
        self.assertEqual(self.cause(None), "never-examined")
        self.assertEqual(self.cause({"untested_behavior": True, "skipped": 2}), "skipped")
        # No scenario was skipped for lack of a door, yet the exam is untested: a manual one was recorded not-run.
        self.assertEqual(self.cause({"untested_behavior": True, "skipped": 0}), "not-run")
        self.assertIsNone(self.cause({"untested_behavior": False, "skipped": 0}))


class GateTriggerTests(support.WorkspaceTestCase):
    """A real gate run (the gate fixture) updates state.js with the job's evidence and the agent file."""

    def test_gate_writes_evidence(self) -> None:
        import support_gate

        fx = support_gate.GateFixture(self.tmp).build()
        board.rebuild(fx.tw.ws, plugin_root=support.REPO)
        code, _, err = support.run_main(["gate", fx.jid], cwd=fx.tw.root)
        self.assertEqual(code, 0, err)
        self.assertNotIn("board not updated", err)
        client = fx.client.slug
        state = sb.payload(sb.board_dir(fx.tw.root) / "c" / client / "state.js")
        job = next(j for j in state["jobs"] if j["id"] == fx.jid)
        evidence = job["evidence"]
        self.assertTrue(evidence["pass"])
        self.assertEqual(len(evidence["versions"][0]["sha"]), 6)
        self.assertEqual(len(evidence["exam"]["results"]), evidence["exam"]["scenarios"])
        self.assertTrue((sb.board_dir(fx.tw.root) / "c" / client / "a" / f"{support_gate.SLUG}.js").is_file())
        text = sb.all_text(fx.tw.root)
        self.assertNotIn(support_gate.WF, text)
        self.assertNotIn(support.PREFIX, text)
        rebuilt = sb.snapshot(fx.tw.root)
        board.rebuild(fx.tw.ws, plugin_root=support.REPO)
        self.assertEqual(sb.snapshot(fx.tw.root), rebuilt)


if __name__ == "__main__":
    unittest.main()
