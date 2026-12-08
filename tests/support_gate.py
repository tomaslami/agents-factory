"""Helpers for the gate tests: a job that is ready for the gate, built once per test class.

:class:`GateFixture` builds, in a throwaway workspace, everything ``agentfactory
gate`` reads: client ``demo-shop``, agent ``sales`` (archetype ``other``, declared
like the passing workflow of :mod:`support_lint`), its prompt files, a smoke
plumbing scenario with its fixture, optionally a first release, the job, the
start export, the builder's change and the draft export, and a finished exam.

:class:`GateCase` builds that workspace once per test class (``setUpClass``) and
copies it into each test's temporary folder, so every test starts from the same
ready state without paying for the build again.

Every value is invented. Nothing is written outside the temporary folders.
"""

from __future__ import annotations

import copy
import datetime as _dt
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

import support
import support_lint as sl
from support_exam import Clock, FakeTester, Ids, scenario_text
from agentfactory import agents, exam, jobs, releases, workspace
from agentfactory import export as exportmod
from agentfactory import gate as gatemod
from agentfactory.util import atomic_write_json, atomic_write_text, iso, read_json, utc_now

WF = "wfDemo001"
SLUG = "sales"
BUILDER = "agentfactory:builder"
PIN = "fixtures/pin-basic.json"
RAN = "Config: Client"


def nodes_v1() -> list[dict[str, Any]]:
    return sl.good_nodes()


def nodes_v2() -> list[dict[str, Any]]:
    """The builder's change: the text of the error reply (a yellow parameter change)."""
    nodes = sl.good_nodes()
    for node in nodes:
        if node["name"] == "Error Reply":
            node["parameters"]["assignments"]["assignments"][0]["value"] = "Sorry, a person will answer soon."
    return nodes


def workflow_response(version: str, active: str | None, nodes: list[dict[str, Any]] | None = None,
                      settings: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"workflow": {"id": WF, "name": "Demo sales", "active": bool(active), "versionId": version,
                         "activeVersionId": active, "settings": settings or sl.good_settings(),
                         "nodes": nodes if nodes is not None else nodes_v1(),
                         "connections": sl.good_connections(), "nodeGroups": []}}


def light_response(version: str, active: str | None) -> dict[str, Any]:
    return {"workflow": {"id": WF, "name": "Demo sales", "versionId": version, "activeVersionId": active,
                         "settings": sl.good_settings()}}


def version_response(version: str, nodes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"success": True, "versionId": version, "workflowId": WF, "name": "Published version",
            "nodes": nodes if nodes is not None else nodes_v1(), "connections": sl.good_connections(),
            "nodeGroups": []}


def export_of(version: str, active: str | None, nodes: list[dict[str, Any]] | None = None,
              as_: str = "draft") -> dict[str, Any]:
    doc = {"tool": "get_workflow_details", "at": iso(utc_now()), "input": {"workflowId": WF}, "ok": True,
           "response": workflow_response(version, active, nodes)}
    return exportmod.build_export(doc, "main", as_)


class GateFixture:
    """One workspace with a job ready for the gate. Build with :meth:`build`; reopen a copy with :meth:`reopen`."""

    def __init__(self, base: Path, work_type: str = "enhancement", weight: str | None = "fast",
                 status: str = "live", released: bool = True, door: bool = True, customer_facing: bool = True,
                 change: bool = True, add_scenario: str | None = None, add_rule: bool = False,
                 baseline_fails: bool = True, run_exam: bool = True, archetype: str = "other",
                 rollback: bool = False, exam_mode: str | None = None) -> None:
        self.base = Path(base)
        self.work_type = work_type
        self.weight = weight
        self.status = status
        self.released = released
        self.door = door
        self.customer_facing = customer_facing
        self.change = change
        self.add_scenario = add_scenario
        self.add_rule = add_rule
        self.baseline_fails = baseline_fails
        self.run_exam = run_exam
        self.archetype = archetype
        self.rollback = rollback
        self.exam_mode = exam_mode
        self.flows = support.load_flows()
        self.times: dict[str, str] = {}

    # -- building ----------------------------------------------------------

    def build(self) -> "GateFixture":
        self.tw = support.TempWorkspace(self.base)
        self.ws = self.tw.ws
        self.client = self.tw.add_client()
        self._agent()
        self.store = jobs.JobStore(self.client, self.flows)
        self.job = jobs.create(self.store, self.work_type, "Invented change", agent=SLUG, weight=self.weight)
        self.jid = self.job["id"]
        self.clock = Clock(utc_now().replace(microsecond=0) + _dt.timedelta(seconds=1))
        self.tester = FakeTester(self.tw, self.clock)
        self._start()
        if self.add_scenario:
            self._new_scenario()
        if self.add_rule:
            self.tw.add_rule(self.client, 1, status="proposed")
        self._build()
        if self.run_exam and self.flows.gate_mode(self.work_type) in ("full", "by-risk"):
            self._exam()
        self.confirm()
        return self

    def _agent(self) -> None:
        self.tw.add_agent(self.client, SLUG, archetype=self.archetype)
        self.tw.bind_workflow(self.client, SLUG, "main", WF)
        decl = sl.good_declarations()
        decl["customer_facing"] = self.customer_facing
        if not self.door:
            decl["test_door"] = None
        data = agents.load_agent(self.client.dir, SLUG)
        data.update(copy.deepcopy(decl))
        data["status"] = self.status
        if self.released:
            data["workflows"][0]["published_version"] = self.active
            data["workflows"][0]["published_at"] = "2026-12-01T10:00:00Z"
        agents.save_agent(self.client.dir, SLUG, data)
        agent_dir = self.client.agent_dir(SLUG)
        atomic_write_text(agent_dir / "prompts" / "system.md", sl.SYSTEM_PROMPT + "\n")
        atomic_write_text(agent_dir / "prompts" / "tools" / "find_products.md", sl.TOOL_DESCRIPTION + "\n")
        self.scenario("SC-001", "smoke-check", level="plumbing", tags="[smoke]", then=[f"node_ran: {RAN}"])
        atomic_write_text(agent_dir / "tests" / PIN, json.dumps({"Test Door": [{"json": {"text": "hi"}}]}) + "\n")
        if self.released:
            self.release(export_of("ver-001", "ver-001"))
        if self.rollback:
            self.release(export_of("ver-002", "ver-002", nodes_v2()))

    def release(self, export: dict[str, Any], kind: str = "release") -> dict[str, Any]:
        agent_dir = self.client.agent_dir(SLUG)
        n = releases.next_number(agent_dir)
        snapshot = releases.write_snapshot(agent_dir, n, {"main": export}, agents.load_agent(self.client.dir, SLUG))
        return releases.append_release(agent_dir, {
            "job": "20261201-001-invented", "kind": kind, "snapshot": snapshot,
            "workflows": {"main": {"id": WF, "version_id": export["version_id"], "sha256": export["sha256"],
                                   "settings_sha256": export["settings_sha256"]}}})

    def scenario(self, sid: str, name: str, **kwargs: Any) -> Path:
        path = self.client.agent_dir(SLUG) / "tests" / f"{sid}-{name}.md"
        atomic_write_text(path, scenario_text(sid, **kwargs))
        return path

    @property
    def active(self) -> str | None:
        if self.rollback:
            return "ver-002"
        return "ver-001" if self.released else None

    def _start(self) -> None:
        self.times["start"] = iso(self.clock.now)
        if self.rollback:
            self.full("ver-002", nodes_v2())
        else:
            self.full("ver-001", nodes_v1())
        exportmod.take(self.store, self.jid, "start", now=self.clock.tick())

    def _new_scenario(self) -> None:
        if self.add_scenario == "behavior":
            self.scenario("SC-002", "new-case", level="behavior", then=["replies_count: >=1"])
            return
        self.scenario("SC-002", "new-case", level="plumbing", then=[f"node_ran: {RAN}"])
        answer = exam.next_call(self.store, self.jid, phase="baseline", scenario="SC-002", now=self.clock.tick(),
                                new_id=Ids())
        self.tester.run(answer, replies=(), nodes=() if self.baseline_fails else (RAN,), workflow_id=WF)
        exam.record(self.store, self.jid, phase="baseline", now=self.clock.tick())

    def _build(self) -> None:
        self.times["build"] = iso(self.clock.tick())
        if self.rollback:
            self.tw.capture("restore_workflow_version", {"workflowId": WF, "versionId": "ver-001"},
                            {"workflow": {"id": WF, "versionId": "ver-003"}}, at=self.clock.tick(),
                            agent_type=BUILDER)
            self.version = "ver-003"
            self.full(self.version, nodes_v1())
            self.tw.capture("get_workflow_version", {"workflowId": WF, "versionId": "ver-002"},
                            version_response("ver-002", nodes_v2()), at=self.clock.tick())
            atomic_write_json(self.store.job_dir(self.jid) / gatemod.ROLLBACK_FILE,
                              {"release": 1, "returns_to": 1, "files": {}})
        elif self.change:
            self.tw.capture("update_workflow", {"workflowId": WF, "operations": [{"type": "updateNode"}],
                                                "versionName": "Invented change"},
                            {"workflow": {"id": WF, "versionId": "ver-002"}}, at=self.clock.tick(),
                            agent_type=BUILDER)
            self.version = "ver-002"
            self.full(self.version, nodes_v2())
            if self.active:
                self.tw.capture("get_workflow_version", {"workflowId": WF, "versionId": "ver-001"},
                                version_response("ver-001"), at=self.clock.tick())
        else:
            self.version = "ver-001"
            self.full(self.version, nodes_v1())
        exportmod.take(self.store, self.jid, "draft", now=self.clock.tick())

    def _exam(self) -> None:
        exam.plan(self.store, self.jid, mode=self.exam_mode, now=self.clock.tick())
        self.confirm()
        exam.begin(self.store, self.jid, now=self.clock.tick())
        ids = Ids()
        for _ in range(50):
            answer = exam.next_call(self.store, self.jid, now=self.clock.tick(), new_id=ids)
            if answer["done"] or answer["stop"]:
                break
            self.tester.run(answer, nodes=(RAN,), workflow_id=WF)
            exam.record(self.store, self.jid, now=self.clock.tick())
        self.confirm()
        exam.end(self.store, self.jid, now=self.clock.tick())

    # -- captures ----------------------------------------------------------

    def full(self, version: str, nodes: list[dict[str, Any]], settings: dict[str, Any] | None = None):
        return self.tw.capture("get_workflow_details", {"workflowId": WF, "detailLevel": "full"},
                               workflow_response(version, self.active, nodes, settings), at=self.clock.tick())

    def confirm(self, version: str | None = None):
        """A fresh ``get_workflow_details`` capture at level ``execution``."""
        return self.tw.capture("get_workflow_details", {"workflowId": WF, "detailLevel": "execution"},
                               light_response(version or self.version, self.active), at=self.clock.tick())

    def capture(self, tool: str, tool_input: dict[str, Any], response: Any = None, agent_type: str | None = None,
                at: _dt.datetime | None = None):
        return self.tw.capture(tool, tool_input, response if response is not None else {"success": True},
                               at=at or self.clock.tick(), agent_type=agent_type)

    # -- copies ------------------------------------------------------------

    def state(self) -> dict[str, Any]:
        return {"jid": self.jid, "now": iso(self.clock.now), "times": dict(self.times), "version": self.version,
                "work_type": self.work_type, "released": self.released, "door": self.door,
                "rollback": self.rollback}

    @classmethod
    def reopen(cls, base: Path, state: dict[str, Any], **options: Any) -> "GateFixture":
        """A fixture over a copied workspace ``base/ws`` (no build)."""
        from agentfactory.util import parse_iso

        fx = cls(base, work_type=state["work_type"], released=state["released"], door=state["door"],
                 rollback=state["rollback"], **options)
        tw = object.__new__(support.TempWorkspace)
        tw.base = Path(base)
        tw.root = Path(base) / "ws"
        tw.ws = workspace.Workspace(tw.root)
        fx.tw = tw
        fx.ws = tw.ws
        fx.client = tw.ws.client("demo-shop")
        fx.store = jobs.JobStore(fx.client, fx.flows)
        fx.jid = state["jid"]
        fx.job = fx.store.load(fx.jid)
        fx.clock = Clock(parse_iso(state["now"]))
        fx.tester = FakeTester(tw, fx.clock)
        fx.times = dict(state["times"])
        fx.version = state["version"]
        return fx

    # -- the gate and its files ----------------------------------------------

    @property
    def job_dir(self) -> Path:
        return self.store.job_dir(self.jid)

    @property
    def agent_dir(self) -> Path:
        return self.client.agent_dir(SLUG)

    def gate(self, advance: float = 1, **kwargs: Any) -> dict[str, Any]:
        kwargs.setdefault("templates", support.TEMPLATES)
        return gatemod.run(self.store, self.jid, now=self.clock.tick(advance), **kwargs)

    def load_job(self) -> dict[str, Any]:
        return self.store.load(self.jid)

    def gate_file(self) -> dict[str, Any]:
        return read_json(self.job_dir / gatemod.GATE_FILE)

    def agent(self) -> dict[str, Any]:
        return agents.load_agent(self.client.dir, SLUG)

    def edit_agent(self, fn) -> None:
        data = self.agent()
        fn(data)
        agents.save_agent(self.client.dir, SLUG, data)

    def edit_project(self, fn) -> None:
        path = self.client.dir / "project.json"
        data = read_json(path)
        fn(data)
        atomic_write_json(path, data)

    def rebaseline(self) -> None:
        """Record the policy files as they are now in the job's file baseline, as if they had been so when the
        job began (``project.json``, ``risk-map.json``, the agent's ``debt.json``). Nothing else changes."""
        from agentfactory import baseline
        from agentfactory.util import file_hash

        data = baseline.load(self.job_dir)
        for rel in ("project.json", "risk-map.json", f"agents/{SLUG}/debt.json"):
            path = self.client.dir / rel
            if path.is_file():
                data["files"][rel] = file_hash(path)
        atomic_write_json(baseline.path_for(self.job_dir), data)

    def exam_state(self) -> dict[str, Any]:
        return read_json(self.job_dir / "raw" / exam.STATE_FILE)

    def edit_exam_state(self, fn) -> None:
        state = self.exam_state()
        fn(state)
        atomic_write_json(self.job_dir / "raw" / exam.STATE_FILE, state)

    def edit_exam_plan(self, fn) -> None:
        path = self.job_dir / exam.PLAN_FILE
        plan = read_json(path)
        fn(plan)
        atomic_write_json(path, plan)

    def rewrite_capture(self, ref, fn) -> None:
        data = read_json(ref.path)
        fn(data)
        atomic_write_json(ref.path, data)

    def builder_capture(self):
        from agentfactory import captures

        return next(r for r in captures.iter_captures(self.ws, tool="update_workflow")
                    if r.data.get("agent_type") == BUILDER)


class GateCase(support.WorkspaceTestCase):
    """Builds :class:`GateFixture` once per class with ``options``; each test gets a fresh copy as ``self.fx``."""

    options: dict[str, Any] = {}

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._template = tempfile.TemporaryDirectory(prefix="afgate-")
        with support.mock_env({workspace.TEMPLATES_ENV: str(support.TEMPLATES)}):
            fixture = GateFixture(Path(cls._template.name).resolve(), **cls.options).build()
        cls._state = fixture.state()
        cls._root = fixture.tw.root

    @classmethod
    def tearDownClass(cls) -> None:
        cls._template.cleanup()
        super().tearDownClass()

    def setUp(self) -> None:
        super().setUp()
        shutil.copytree(self._root, self.tmp / "ws")
        self.fx = GateFixture.reopen(self.tmp, self._state)


__all__ = ["WF", "SLUG", "BUILDER", "RAN", "GateFixture", "GateCase", "nodes_v1", "nodes_v2", "workflow_response",
           "light_response", "version_response", "export_of"]
