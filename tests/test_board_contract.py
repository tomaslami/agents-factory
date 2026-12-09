"""Contract test: every file of the demo board, validated strictly against SPEC section 16.

Required keys (exactly those), types, enumerations, cross-file consistency, forbidden
content, and coverage of every state the page draws (16.9).
"""

from __future__ import annotations

import datetime as _dt
import importlib.util
import json
import re
import tempfile
import unittest
from pathlib import Path
from typing import Any, Callable

import support
import support_board as sb

from agentfactory import agents, board, flows, jobs, people, releases
from agentfactory.context import CONTEXT_TYPES
from agentfactory.util import parse_iso

ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
WEEK = re.compile(r"^\d{4}-W\d{2}$")
SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
JOB_ID = re.compile(r"^\d{8}-\d{3,}-[a-z0-9][a-z0-9-]*$")
SC_ID = re.compile(r"^SC-\d{3,}$")
BR_ID = re.compile(r"^BR-\d{3,}$")
TOKEN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z-\d+$")

FLOWS = json.loads((support.REPO / "flows" / "flows.json").read_text(encoding="utf-8"))
STAGES = set(FLOWS["stages"]) if isinstance(FLOWS.get("stages"), list) else set(FLOWS["stages"].keys())
TYPES = set(FLOWS["flows"])
RISKS = {"unknown", "green", "yellow", "red"}
WEIGHTS = {"fast", "standard", "full"}
KINDS = set(jobs.STATUS_KINDS) | {"blocked"}
OUTCOMES = {"published", "rollback", "adopted", "held", "recorded", "not-delivered", "split"}
OPEN_KINDS = ("untested-behavior", "debt", "blocked", "unenforced-rule", "held", "brief")
BRIEF_STATUSES = {"present", "partial", "draft", "stale", "missing"}
RESULTS = {"pass", "fail", "skipped", "manual-pass", "manual-fail", "manual-not-run", "missing"}
EVENTS = {"created", "advanced", "blocked", "back", "status", "resumed", "review", "approved", "settings-approved",
          "set", "split", "gate", "dirty-draft", "risk", "weight-upgraded", "delivery"}
CHANGE_KINDS = {"node-added", "node-removed", "node-renamed", "node-moved", "node-parameters", "node-credentials",
                "node-settings", "node-type-version", "connection-added", "connection-removed", "workflow-settings",
                "notes", "prompt-file", "tool-file", "data-file", "scenario-file", "rule-file", "decision-file",
                "agent-declaration", "design-file", "labels-file", "policy-file", "first-publication"}
#: Keys that must appear nowhere on the board, at any depth.
FORBIDDEN_KEYS = {"by", "workflow_id", "version_id", "sha256", "settings_sha256", "connector_prefix", "snapshot",
                  "credential_types", "credentials_required", "execution_id", "quote", "question", "detail_text",
                  "approvers", "approval_by", "record", "workflows_ids", "prompt", "replies", "transcript"}
#: Demo values that must appear nowhere on the board.
FORBIDDEN_TEXT = ("wfDEMO", "verDEMO", "Attempts exhausted", "Split into", "Escenario base:", "mcp__demo_n8n__", "http://", "https://", "@", "snapshots/",
                  "delivery approved by", "Sos el asistente", "¿La respuesta es amable",
                  "Hola, quiero hacer una consulta", "failed: see gate.json")


def _load_demo():
    spec = importlib.util.spec_from_file_location("af_demo", support.REPO / "dashboard" / "demo.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


# ---------------------------------------------------------------------------
# A small strict validator


class V:
    def __init__(self, case: unittest.TestCase) -> None:
        self.case = case

    def fail(self, where: str, message: str) -> None:
        self.case.fail(f"{where}: {message}")

    def obj(self, value: Any, where: str, spec: dict[str, Callable[[Any, str], None]]) -> None:
        if not isinstance(value, dict):
            self.fail(where, f"expected an object, got {type(value).__name__}")
        if set(value) != set(spec):
            self.fail(where, f"keys {sorted(value)} != {sorted(spec)}")
        for key, check in spec.items():
            check(value[key], f"{where}.{key}")


def nullable(check: Callable[[Any, str], None]) -> Callable[[Any, str], None]:
    def run(value: Any, where: str) -> None:
        if value is not None:
            check(value, where)
    return run


def matches(regex: re.Pattern[str]) -> Callable[[Any, str], None]:
    def run(value: Any, where: str) -> None:
        if not isinstance(value, str) or not regex.match(value):
            raise AssertionError(f"{where}: {value!r} does not match {regex.pattern}")
    return run


def enum(*values: Any) -> Callable[[Any, str], None]:
    allowed = set(values[0]) if len(values) == 1 and isinstance(values[0], (set, frozenset, tuple, list)) else set(values)

    def run(value: Any, where: str) -> None:
        if value not in allowed:
            raise AssertionError(f"{where}: {value!r} not in {sorted(map(str, allowed))}")
    return run


def is_type(*kinds: type) -> Callable[[Any, str], None]:
    def run(value: Any, where: str) -> None:
        if isinstance(value, bool) and bool not in kinds:
            raise AssertionError(f"{where}: unexpected bool")
        if not isinstance(value, kinds):
            raise AssertionError(f"{where}: {value!r} is not {[k.__name__ for k in kinds]}")
    return run


INT = is_type(int)
NUM = is_type(int, float)
BOOL = is_type(bool)
STR = is_type(str)


def TEXT(value: Any, where: str) -> None:
    if not isinstance(value, str) or len(value) > board.MAX_TEXT:
        raise AssertionError(f"{where}: {value!r} is not text of at most {board.MAX_TEXT} characters")


def list_of(check: Callable[[Any, str], None]) -> Callable[[Any, str], None]:
    def run(value: Any, where: str) -> None:
        if not isinstance(value, list):
            raise AssertionError(f"{where}: expected a list")
        for index, item in enumerate(value):
            check(item, f"{where}[{index}]")
    return run


def obj_of(validator: V, spec: dict[str, Callable[[Any, str], None]]) -> Callable[[Any, str], None]:
    return lambda value, where: validator.obj(value, where, spec)


# ---------------------------------------------------------------------------


class DemoBoardContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="afdemo-")
        cls.root = Path(cls._tmp.name).resolve() / "agencia-boreal"
        cls.demo = _load_demo()
        cls.info = cls.demo.build(cls.root)
        cls.dir = sb.board_dir(cls.root)
        cls.files = {rel: sb.load(cls.dir / rel) for rel in sb.files(cls.root)}

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def setUp(self) -> None:
        self.v = V(self)
        v = self.v
        tokens = obj_of(v, {"input": nullable(INT), "output": nullable(INT), "cache_read": nullable(INT)})
        history = obj_of(v, {"at": matches(ISO), "event": enum(EVENTS), "from": nullable(TEXT), "to": nullable(TEXT),
                             "note": TEXT})
        result = obj_of(v, {"scenario": matches(SC_ID), "title": nullable(TEXT),
                            "level": enum("plumbing", "behavior", "manual"), "runs": INT, "passed": INT,
                            "result": enum(RESULTS), "new": BOOL})
        exam = obj_of(v, {"mode": enum("full", "light"), "scenarios": INT, "passed": INT,
                          "failed": list_of(matches(SC_ID)), "skipped": list_of(matches(SC_ID)),
                          "manual": list_of(matches(SC_ID)), "executions": nullable(INT), "tokens": tokens,
                          "budget_exhausted": BOOL, "untested_behavior": BOOL, "uncalibrated_questions": INT,
                          "results": list_of(result)})
        finding = obj_of(v, {"rule": STR, "workflow": nullable(matches(SLUG)), "node": nullable(TEXT),
                             "severity": enum("error", "warning"), "known": BOOL})
        counts = obj_of(v, {"nodes_changed": nullable(INT), "files_changed": nullable(INT)})
        self.evidence_full = obj_of(v, {
            "pass": BOOL, "mode": enum("full", "light", "restore", "audit"), "risk": enum(RISKS), "at": matches(ISO),
            "can_auto_publish": BOOL, "reasons": INT,
            "versions": list_of(obj_of(v, {"key": matches(SLUG), "sha": matches(re.compile(r"^[0-9a-f]{6}$"))})),
            "rules": list_of(obj_of(v, {"rule": STR, "pass": BOOL})),
            "structure": obj_of(v, {"checks": INT, "errors": INT, "known": INT, "warnings": INT,
                                    "findings": list_of(finding)}),
            "changes": list_of(obj_of(v, {"kind": enum(CHANGE_KINDS), "workflow": nullable(matches(SLUG)),
                                          "node": nullable(TEXT), "risk": enum(RISKS)})),
            "counts": nullable(counts), "exam": nullable(exam)})
        self.evidence_log = obj_of(v, {
            "pass": nullable(BOOL), "mode": nullable(enum("full", "light", "restore", "audit")),
            "risk": nullable(enum(RISKS)), "at": nullable(matches(ISO)), "can_auto_publish": enum(None),
            "reasons": enum(None), "versions": enum(None), "rules": enum(None), "structure": enum(None),
            "changes": enum(None), "counts": nullable(counts), "exam": nullable(exam)})
        self.history = list_of(history)
        self.tokens = tokens

    def evidence(self, value: Any, where: str) -> None:
        if value is None:
            return
        if value.get("versions") is None:
            self.evidence_log(value, where)
        else:
            self.evidence_full(value, where)

    def payloads(self, prefix: str) -> dict[str, list[Any]]:
        return {rel: args for rel, args in self.files.items() if rel.startswith(prefix)}

    # -- files and calls ----------------------------------------------------

    def test_printed_json_and_page(self) -> None:
        self.assertEqual(set(self.info), {"dir", "page", "url"})
        self.assertEqual(self.info["dir"], self.dir.as_posix())
        page = support.REPO / "dashboard" / "index.html"
        self.assertEqual((self.dir / "index.html").is_file(), page.is_file())

    def test_every_file_is_one_ascii_call(self) -> None:
        names = {"version.js": "__af_version", "workspace.js": "__af_workspace"}
        for rel in self.files:
            raw = (self.dir / rel).read_bytes()
            raw.decode("ascii")
            name = names.get(rel) or ("__af_client" if rel.endswith("/state.js") else
                                      "__af_agent" if "/a/" in rel else "__af_week")
            self.assertTrue(raw.startswith(name.encode() + b"("), rel)
            self.assertEqual(raw.count(b"\n"), 1, rel)
            self.assertIsNotNone(board.read_call(self.dir / rel, name), rel)

    def test_version(self) -> None:
        args = self.files["version.js"]
        self.assertEqual(len(args), 1)
        matches(TOKEN)(args[0], "version.js")

    # -- workspace.js --------------------------------------------------------

    def test_workspace(self) -> None:
        args = self.files["workspace.js"]
        self.assertEqual(len(args), 1)
        v = self.v
        v.obj(args[0], "workspace.js", {
            "schema": enum(1), "generated_at": matches(ISO), "demo": enum(True),
            "workspace": obj_of(v, {"name": enum("agencia-boreal"), "language": enum("es"),
                                    "backup": obj_of(v, {"mode": enum("git", "synced-folder", "none"),
                                                         "auto_commit": BOOL, "auto_push": BOOL})}),
            "n8n": list_of(obj_of(v, {"instance": STR, "bound": BOOL, "probed_at": nullable(matches(ISO))})),
            "clients": list_of(obj_of(v, {"slug": matches(SLUG), "name": TEXT, "readable": BOOL}))})
        clients = {c["slug"]: c for c in args[0]["clients"]}
        unreadable = [c for c in clients.values() if not c["readable"]]
        self.assertEqual(len(unreadable), 1)
        self.assertEqual(unreadable[0]["name"], unreadable[0]["slug"])
        state_clients = {rel.split("/")[1] for rel in self.payloads("c/")}
        self.assertEqual(state_clients, {c for c, e in clients.items() if e["readable"]})

    # -- state.js ------------------------------------------------------------

    def state_spec(self) -> dict[str, Callable[[Any, str], None]]:
        v = self.v
        agent_summary = obj_of(v, {
            "slug": matches(SLUG), "name": TEXT, "archetype": enum(agents.ARCHETYPES), "customer_facing": BOOL,
            "channels": list_of(STR), "status": enum(agents.STATUSES), "adopted": BOOL, "test_door": BOOL,
            "live": nullable(obj_of(v, {"n": INT, "kind": enum("release", "rollback", "adopted"), "at": matches(ISO),
                                        "job": matches(JOB_ID), "approved": BOOL})),
            "held": nullable(obj_of(v, {"n": INT, "at": matches(ISO), "job": matches(JOB_ID)})),
            "go_live": nullable(obj_of(v, {"status": enum("draft", "confirmed"), "total": INT, "done": INT})),
            "exam": nullable(obj_of(v, {"at": nullable(matches(ISO)), "job": matches(JOB_ID),
                                        "mode": enum("full", "light"), "scenarios": nullable(INT),
                                        "passed": nullable(INT), "failed": nullable(INT), "skipped": nullable(INT),
                                        "executions": nullable(INT), "tokens": self.tokens,
                                        "untested_behavior": nullable(BOOL)})),
            "scenarios": obj_of(v, {"active": INT, "base_required": INT, "base_covered": INT}),
            "debt": INT, "unenforced_rules": INT})
        open_job = obj_of(v, {
            "id": matches(JOB_ID), "agent": nullable(matches(SLUG)), "type": enum(TYPES), "title": TEXT,
            "weight": enum(WEIGHTS), "risk": enum(RISKS), "stage": enum(STAGES | {"done"}),
            "status": enum("active", "needs-info", "waiting-human", "blocked"), "plan": list_of(enum(STAGES)),
            "attempt": INT, "max_attempts": INT, "customer_facing": BOOL, "kind": nullable(enum(KINDS)),
            "reason": nullable(TEXT), "waiting_since": nullable(matches(ISO)), "created_at": matches(ISO),
            "updated_at": matches(ISO), "approved": BOOL, "settings_approved": BOOL, "dirty_draft": INT,
            "reviews_required": list_of(STR), "reviews": is_type(dict), "history": self.history,
            "evidence": self.evidence})
        event = obj_of(v, {"at": matches(ISO), "agent": nullable(matches(SLUG)), "job": matches(JOB_ID),
                           "type": enum(TYPES), "title": TEXT, "event": enum(EVENTS), "from": nullable(TEXT),
                           "to": nullable(TEXT), "note": TEXT, "actor": enum("human", "agent"),
                           "stage": enum(STAGES | {"done"}), "status": enum(jobs.STATUSES), "risk": enum(RISKS)})
        open_item = obj_of(v, {"kind": enum(OPEN_KINDS), "agent": nullable(matches(SLUG)), "ref": nullable(STR),
                               "title": nullable(TEXT), "since": nullable(STR), "detail": is_type(dict)})
        return {
            "schema": enum(1), "generated_at": matches(ISO),
            "client": obj_of(v, {"slug": matches(SLUG), "name": TEXT, "language": STR,
                                 "size": enum("small", "medium", "large"),
                                 "stage": enum("idea", "mvp", "early-revenue", "growth", "mature"),
                                 "summary": lambda x, w: (TEXT(x, w), self.assertLessEqual(len(x), 280, w)),
                                 "instance": nullable(STR), "auto_publish_risks": list_of(enum(RISKS)),
                                 "exam_budget": obj_of(v, {"runs_per_scenario": nullable(INT),
                                                           "max_tokens": nullable(INT),
                                                           "max_executions": nullable(INT)})}),
            "brief": list_of(obj_of(v, {"key": enum(CONTEXT_TYPES), "status": enum(BRIEF_STATUSES),
                                        "confirmed": BOOL, "source": nullable(enum("owner", "inferred", "mixed")),
                                        "last_reviewed": nullable(matches(DATE)),
                                        "review_after_days": nullable(INT), "unknown": INT, "unconfirmed": INT})),
            "rules": list_of(obj_of(v, {"id": matches(BR_ID), "title": TEXT,
                                        "status": enum("proposed", "active", "deprecated"), "area": nullable(TEXT),
                                        "agents": list_of(matches(SLUG)), "scenarios": list_of(matches(SC_ID)),
                                        "last_reviewed": nullable(matches(DATE))})),
            "decisions": obj_of(v, {"count": INT, "last": nullable(matches(DATE))}),
            "agents": list_of(agent_summary), "jobs": list_of(open_job),
            "queue": list_of(obj_of(v, {"type": nullable(enum(TYPES)), "text": TEXT, "from": nullable(matches(JOB_ID)),
                                        "from_title": nullable(TEXT), "from_week": nullable(matches(WEEK))})),
            "events": list_of(event),
            "weeks": list_of(obj_of(v, {"id": matches(WEEK), "finished": INT, "published": INT})),
            "open": list_of(open_item)}

    def test_state_files(self) -> None:
        spec = self.state_spec()
        for rel, args in self.payloads("c/").items():
            if not rel.endswith("/state.js"):
                continue
            slug = rel.split("/")[1]
            self.assertEqual(args[0], slug)
            state = args[1]
            self.v.obj(state, rel, spec)
            self.assertEqual([b["key"] for b in state["brief"]], list(CONTEXT_TYPES), rel)
            self.assertNotEqual(next(b for b in state["brief"] if b["key"] == "glossary")["status"], "stale")
            ids = [r["id"] for r in state["rules"]]
            self.assertEqual(ids, sorted(ids, key=lambda x: int(x[3:]), reverse=True), rel)
            self.assertLessEqual(len(state["events"]), 60)
            ats = [e["at"] for e in state["events"]]
            self.assertEqual(ats, sorted(ats, reverse=True), rel)
            created = [j["created_at"] for j in state["jobs"]]
            self.assertEqual(created, sorted(created), rel)
            for job in state["jobs"]:
                # 16.4: an active job has no kind; a waiting job without one is waiting-human at a stage that
                # implies none (never called an approval).
                if job["status"] == "active":
                    self.assertIsNone(job["kind"], job["id"])
                elif job["kind"] is None:
                    self.assertEqual(job["status"], "waiting-human", job["id"])
                    self.assertNotIn(job["stage"], ("deliver", "decide", "specify", "verify"), job["id"])
                self.assertEqual(job["waiting_since"] is None, job["status"] == "active", job["id"])
                for entry in job["history"]:
                    if entry["event"] in ("approved", "settings-approved", "gate"):
                        self.assertEqual(entry["note"], "", job["id"])
            weeks = sorted((r.split("/")[-1][:-3] for r in self.files if r.startswith(f"c/{slug}/w/")), reverse=True)
            self.assertEqual([w["id"] for w in state["weeks"]], weeks, rel)
            for week in state["weeks"]:
                records = self.files[f"c/{slug}/w/{week['id']}.js"][2]["jobs"]
                self.assertEqual(week["finished"], len(records))
                self.assertEqual(week["published"], sum(1 for r in records if r["outcome"] == "published"))
            agent_files = sorted(r.split("/")[-1][:-3] for r in self.files if r.startswith(f"c/{slug}/a/"))
            self.assertEqual(sorted(a["slug"] for a in state["agents"]), agent_files, rel)
            self.check_open(rel, state)

    def check_open(self, rel: str, state: dict[str, Any]) -> None:
        order = [OPEN_KINDS.index(item["kind"]) for item in state["open"]]
        self.assertEqual(order, sorted(order), rel)
        details = {"untested-behavior": {"cause"}, "debt": {"workflow", "node"},
                   "blocked": {"attempt", "max_attempts", "stage"}, "unenforced-rule": set(),
                   "held": {"pending_steps"}, "brief": {"status", "review_after_days"}}
        for item in state["open"]:
            self.assertEqual(set(item["detail"]), details[item["kind"]], item)
            if item["kind"] == "untested-behavior":
                self.assertIn(item["detail"]["cause"], ("no-test-door", "never-examined", "skipped", "not-run"))
            if item["kind"] in ("blocked", "unenforced-rule"):
                self.assertIsInstance(item["title"], str)
            else:
                self.assertIsNone(item["title"])
            if item["kind"] == "brief":
                self.assertIn(item["detail"]["status"], ("draft", "stale", "partial", "missing"))

    # -- agent files -----------------------------------------------------------

    def test_agent_files(self) -> None:
        v = self.v
        states = {rel.split("/")[1]: args[1] for rel, args in self.files.items() if rel.endswith("/state.js")}
        spec = {
            "schema": enum(1), "generated_at": matches(ISO), "agent": is_type(dict),
            "workflows": list_of(obj_of(v, {"key": matches(SLUG), "role": enum("main", "sub", "error", "utility"),
                                            "published": BOOL, "published_at": nullable(matches(ISO))})),
            "releases": list_of(obj_of(v, {
                "n": INT, "kind": enum(releases.KINDS), "at": matches(ISO), "job": matches(JOB_ID),
                "title": nullable(TEXT), "type": nullable(enum(TYPES)), "returns_to": nullable(INT),
                "approved": BOOL, "live": BOOL,
                "gate": nullable(obj_of(v, {"mode": nullable(enum("full", "light", "restore", "audit")),
                                            "risk": nullable(enum(RISKS)), "scenarios": nullable(INT),
                                            "passed": nullable(INT)}))})),
            "scenarios": list_of(obj_of(v, {
                "id": matches(SC_ID), "title": TEXT, "level": enum("plumbing", "behavior", "manual"),
                "status": enum("draft", "active", "retired"), "rules": list_of(matches(BR_ID)), "tags": list_of(TEXT),
                "base": nullable(STR), "waived": BOOL,
                "last": nullable(obj_of(v, {"result": enum(RESULTS), "runs": INT, "passed": INT,
                                            "at": nullable(matches(ISO)), "job": matches(JOB_ID)}))})),
            "base": obj_of(v, {"required": list_of(STR), "missing": list_of(STR)}),
            "tools": list_of(obj_of(v, {"name": TEXT, "summary": nullable(TEXT),
                                        "effect": enum("read", "write", "external", "irreversible"),
                                        "approval": nullable(enum("human-review", "waived"))})),
            "rules": list_of(obj_of(v, {"id": matches(BR_ID), "title": TEXT,
                                        "status": enum("proposed", "active", "deprecated"), "scenarios": INT})),
            "debt": list_of(obj_of(v, {"rule": STR, "workflow": nullable(matches(SLUG)), "node": nullable(TEXT),
                                       "since": nullable(matches(DATE)), "job": nullable(matches(JOB_ID))})),
            "go_live": nullable(obj_of(v, {"status": enum("draft", "confirmed"), "total": INT, "done": INT,
                                           "pending": list_of(TEXT)})),
            "judge": nullable(obj_of(v, {"labels": INT, "agree": INT}))}
        for rel, args in self.payloads("c/").items():
            if "/a/" not in rel:
                continue
            client, slug = args[0], args[1]
            self.assertEqual(rel, f"c/{client}/a/{slug}.js")
            payload = args[2]
            v.obj(payload, rel, spec)
            summary = next(a for a in states[client]["agents"] if a["slug"] == slug)
            self.assertEqual(payload["agent"], summary, rel)
            lives = [r for r in payload["releases"] if r["live"]]
            if summary["live"] is None:
                self.assertEqual(lives, [])
            else:
                self.assertEqual([(r["n"], r["kind"]) for r in lives], [(summary["live"]["n"], summary["live"]["kind"])])
            numbers = [r["n"] for r in payload["releases"]]
            self.assertEqual(numbers, sorted(numbers, reverse=True))
            self.assertEqual(summary["debt"], len(payload["debt"]))
            self.assertEqual(summary["scenarios"]["base_required"], len(payload["base"]["required"]))
            self.assertEqual(summary["scenarios"]["base_covered"],
                             len(payload["base"]["required"]) - len(payload["base"]["missing"]))
            if payload["go_live"] is not None:
                g = payload["go_live"]
                self.assertEqual(g["total"] - g["done"], len(g["pending"]))
            for tool in payload["tools"]:
                if tool["summary"] is not None:
                    self.assertLessEqual(len(tool["summary"]), 160)

    # -- week files --------------------------------------------------------------

    def test_week_files(self) -> None:
        v = self.v
        record = obj_of(v, {
            "id": matches(JOB_ID), "agent": nullable(matches(SLUG)), "type": enum(TYPES), "title": TEXT,
            "weight": enum(WEIGHTS), "risk": enum(RISKS), "status": enum("done", "cancelled", "rejected", "split"),
            "plan": list_of(enum(STAGES)), "outcome": enum(OUTCOMES),
            "release": nullable(obj_of(v, {"n": INT, "kind": enum(releases.KINDS), "returns_to": nullable(INT)})),
            "created_at": matches(ISO), "finished_at": matches(ISO), "approved": BOOL, "attempts": INT,
            "first_pass": nullable(BOOL),
            "stages": list_of(obj_of(v, {"stage": enum(STAGES), "seconds": NUM})),
            "waiting_seconds": obj_of(v, {"needs-info": NUM, "waiting-human": NUM, "blocked": NUM}),
            "reason": nullable(TEXT), "parent": nullable(matches(JOB_ID)), "children": list_of(matches(JOB_ID)),
            "history": self.history, "evidence": self.evidence})
        for rel, args in self.payloads("c/").items():
            if "/w/" not in rel:
                continue
            client, week, payload = args
            self.assertEqual(rel, f"c/{client}/w/{week}.js")
            v.obj(payload, rel, {"schema": enum(1), "generated_at": matches(ISO), "week": enum(week),
                                 "jobs": list_of(record)})
            finished = [r["finished_at"] for r in payload["jobs"]]
            self.assertEqual(finished, sorted(finished), rel)
            for r in payload["jobs"]:
                self.assertEqual(board.local_week(r["finished_at"]), week, r["id"])
                span = (parse_iso(r["finished_at"]) - parse_iso(r["created_at"])).total_seconds()
                spent = sum(s["seconds"] for s in r["stages"]) + sum(r["waiting_seconds"].values())
                self.assertAlmostEqual(spent, span, places=2, msg=r["id"])
                plan_order = [s["stage"] for s in r["stages"]]
                self.assertEqual(len(plan_order), len(set(plan_order)))
                # The stages walked are the plan's, in its order; the rest of the plan did not apply.
                self.assertTrue(r["plan"], r["id"])
                self.assertEqual(plan_order, [s for s in r["plan"] if s in plan_order], r["id"])
                if r["status"] == "done":
                    self.assertIsNone(r["reason"])
                if r["status"] == "split":
                    self.assertIsNone(r["reason"], r["id"])
                    self.assertTrue(r["children"], r["id"])
                if r["outcome"] in ("published", "rollback", "adopted", "held"):
                    self.assertIsNotNone(r["release"], r["id"])

    # -- forbidden content -------------------------------------------------------

    def test_no_forbidden_keys_or_text(self) -> None:
        # A job's "reviews" map is keyed by lens name (16.3), and "prompt" is a lens: those keys
        # must be known lenses, and every other key on the board is checked against FORBIDDEN_KEYS.
        lenses = set(flows.load(support.REPO).lenses)

        def walk(value: Any, where: str) -> None:
            if isinstance(value, dict):
                for key, item in value.items():
                    if where.endswith(".reviews"):
                        self.assertIn(key, lenses, f"{where}.{key}")
                    else:
                        self.assertNotIn(key, FORBIDDEN_KEYS, f"{where}.{key}")
                    walk(item, f"{where}.{key}")
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    walk(item, f"{where}[{index}]")

        for rel, args in self.files.items():
            walk(args, rel)
        text = sb.all_text(self.root)
        for fragment in FORBIDDEN_TEXT:
            self.assertNotIn(fragment, text, fragment)

    def strings(self, value: Any) -> list[str]:
        """Every key and string value in ``value``, at any depth."""
        if isinstance(value, str):
            return [value]
        if isinstance(value, dict):
            return [s for k, item in value.items() for s in [k, *self.strings(item)]]
        if isinstance(value, list):
            return [s for item in value for s in self.strings(item)]
        return []

    def test_clean_lines(self) -> None:
        # 16.2: the summary is one clean line; every cut text ends between words, with an ellipsis.
        states = {args[0]: args[1] for rel, args in self.files.items() if rel.endswith("/state.js")}
        for slug, state in states.items():
            summary = state["client"]["summary"]
            for mark in ("**", "__", "`", "(unconfirmed)", "(", ")"):
                self.assertNotIn(mark, summary, slug)
            self.assertNotRegex(summary, r"\s[.,;:]", slug)
        self.assertTrue(states["lumen"]["client"]["summary"].endswith(board.ELLIPSIS))
        # Each cut text ends with a whole word of what the demo wrote: never a piece of one.
        corpus = "\n".join(path.read_text(encoding="utf-8") for path in (self.root / "clients").rglob("*")
                           if path.is_file() and path.suffix in (".md", ".json", ".jsonl"))
        cut = [text for args in self.files.values() for text in self.strings(args) if text.endswith(board.ELLIPSIS)]
        self.assertTrue(cut)
        for text in cut:
            self.assertLessEqual(len(text), board.MAX_TEXT, text)
            last = re.findall(r"\w+", text[:-1])[-1]
            self.assertRegex(corpus, r"(?<!\w)" + re.escape(last) + r"(?!\w)", text)
            self.assertFalse(text[-2].isspace() or text[-2] in ",;:", text)
        # A tool summary is the first sentence of its description, without Markdown marks.
        tools = [t for rel, args in self.files.items() if "/a/" in rel for t in args[2]["tools"]]
        for tool in tools:
            summary = tool["summary"] or ""
            self.assertLessEqual(len(summary), board.TOOL_SUMMARY_CHARS)
            for mark in ("**", "`"):
                self.assertNotIn(mark, summary)
        stock = next(t for t in tools if t["name"] == "ver_stock")["summary"]
        self.assertTrue(stock.startswith("Usá esta herramienta cada vez que") and stock.endswith(board.ELLIPSIS), stock)
        self.assertNotIn("Primero", stock)

    def test_queue_origin(self) -> None:
        # 16.2: no queue text keeps the engine's "(from <job id>)"; the job it names is resolved when known.
        states = {args[0]: args[1] for rel, args in self.files.items() if rel.endswith("/state.js")}
        items = [(slug, q) for slug, state in states.items() for q in state["queue"]]
        for slug, item in items:
            self.assertNotRegex(item["text"], r"\(from\s+[^)]*\)\s*$", item)
            if item["from"] is None:
                self.assertIsNone(item["from_title"], item)
                self.assertIsNone(item["from_week"], item)
            if item["from_week"] is not None:
                week = self.files[f"c/{slug}/w/{item['from_week']}.js"][2]
                self.assertIn(item["from"], [r["id"] for r in week["jobs"]], item)
        resolved = [q for _, q in items if q["from"] and q["from_title"]]
        self.assertTrue(any(q["from_week"] for q in resolved))
        self.assertTrue(any(q["from"] and q["from_title"] is None for _, q in items), "an origin this client lacks")
        self.assertTrue(any(q["from"] is None for _, q in items))
        self.assertTrue(any(len(q["text"]) >= 150 for _, q in items))

    def test_no_approver_name_on_the_board(self) -> None:
        # Every name the demo workspace records for an approval (people.collect), its full form and each word
        # of 3 letters or more, accents and case aside, in no key and no string of any board file.
        names = sorted({n for d in (self.root / "clients").iterdir() if d.is_dir() for n in people.collect(d)})
        self.assertIn(self.demo.APPROVER, names)
        pattern = people.pattern(names)

        for rel, args in self.files.items():
            for text in self.strings(args):
                self.assertIsNone(pattern.search(text), f"{rel}: {text}")
        # The orchestrator note that repeated the name is on the board, masked.
        notes = {s for args in self.files.values() for s in self.strings(args)}
        self.assertIn(f"Aprobado por {board.MASK} en la conversación", notes)
        self.assertIn(f"Confirmar con {board.MASK} si conviene un segundo aviso", notes)

    # -- coverage (16.9) -----------------------------------------------------------

    def test_every_state_the_page_draws(self) -> None:
        states = [args[1] for rel, args in self.files.items() if rel.endswith("/state.js")]
        records = [r for rel, args in self.files.items() if "/w/" in rel for r in args[2]["jobs"]]
        open_jobs = [j for s in states for j in s["jobs"]]
        self.assertEqual({j["kind"] for j in open_jobs if j["kind"]}, KINDS)
        self.assertEqual({j["status"] for j in open_jobs} | {r["status"] for r in records}, set(jobs.STATUSES))
        self.assertEqual({r["outcome"] for r in records}, OUTCOMES)
        self.assertEqual({o["kind"] for s in states for o in s["open"]}, set(OPEN_KINDS))
        summaries = [a for s in states for a in s["agents"]]
        self.assertTrue(any(a["adopted"] and a["debt"] and not a["test_door"] for a in summaries))
        self.assertTrue(any(a["status"] == "ready" and a["held"] for a in summaries))
        self.assertTrue(any(not s["agents"] for s in states))
        self.assertTrue(any(r["evidence"] and r["evidence"]["versions"] is None for r in records),
                        "a finished job whose folder is gone")
        self.assertTrue(any(x["new"] for j in open_jobs if j["evidence"] and j["evidence"]["exam"]
                            for x in j["evidence"]["exam"]["results"]))
        # One release whose job left no trace shows the untitled state; every other release has its title.
        untitled = [r for rel, args in self.files.items() if "/a/" in rel for r in args[2]["releases"]
                    if r["title"] is None]
        self.assertEqual(len(untitled), 1, untitled)
        # A blocked job whose attempts ran out still says, in the agent's words, why.
        exhausted = [j for j in open_jobs if j["status"] == "blocked" and j["attempt"] == j["max_attempts"]]
        self.assertTrue(exhausted)
        self.assertTrue(all(j["reason"] for j in exhausted), exhausted)
        agent_files = [args[2] for rel, args in self.files.items() if "/a/" in rel]
        # One base with an earlier draft and a later active scenario (both listed), one whose only scenario is
        # a draft; an adoption whose release gate is an audit with no exam.
        shared = [[s for s in a["scenarios"] if s["base"] == "unverified-webhook-rejected"] for a in agent_files]
        self.assertTrue(any([s["status"] for s in group] == ["draft", "active"] for group in shared), shared)
        self.assertTrue(any(base in a["base"]["missing"] and [s["status"] for s in a["scenarios"] if s["base"] == base]
                            == ["draft"] for a in agent_files for base in a["base"]["required"]))
        # A client fresh from `client init`: no agents, every brief document the untouched template. The two
        # first-contact jobs (faro, taller-sur) wait on the owner in understand with no kind of their own, so
        # their kind is null (16.4), and one of them asks a question.
        self.assertTrue(any(not s["agents"] and {b["status"] for b in s["brief"]} == {"partial"} for s in states))
        first_contact = {s["client"]["slug"]: [j for j in s["jobs"] if j["status"] == "waiting-human"
                                               and j["stage"] == "understand"] for s in states}
        for slug in ("faro", "taller-sur"):
            self.assertTrue(first_contact[slug], slug)
            self.assertTrue(all(j["kind"] is None for j in first_contact[slug]), first_contact[slug])
        self.assertTrue(any(j["reason"].startswith("¿") for j in first_contact["taller-sur"]))
        adoptions = [r for a in agent_files for r in a["releases"] if r["kind"] == "adopted"]
        self.assertTrue(adoptions)
        self.assertTrue(all(r["gate"] == {"mode": "audit", "risk": "unknown", "scenarios": 0, "passed": 0}
                            for r in adoptions), adoptions)
        self.assertTrue(any(d["workflow"] is None for a in agent_files for d in a["debt"]))
        self.assertGreaterEqual(max(sum(1 for d in a["debt"] if d["rule"] == "external-calls-handled")
                                    for a in agent_files), 10)

    def test_dates_are_recent(self) -> None:
        now = _dt.datetime.now(_dt.timezone.utc)
        for rel, args in self.files.items():
            if not rel.endswith("/state.js"):
                continue
            for job in args[1]["jobs"]:
                age = now - parse_iso(job["updated_at"])
                self.assertLess(age, _dt.timedelta(days=30))
                self.assertGreaterEqual(age, _dt.timedelta(0))

    def test_rebuild_gives_the_same_files(self) -> None:
        before = sb.snapshot(self.root)
        code, out, err = support.run_main(["--workspace", str(self.root), "board", "rebuild"], self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(sb.snapshot(self.root), before)


if __name__ == "__main__":
    unittest.main()
