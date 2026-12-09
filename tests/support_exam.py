"""Helpers for the exam and evidence tests: an agent with a test door, scenarios, and a fake tester.

The fake tester plays the ``tester`` role agent: given the call ``exam next``
dictated, it writes the captures the recorder hook would have written (the
call itself, then ``get_workflow_execution`` with ``includeData: true``).
Every value is synthetic. Nothing is written outside the test's temp folder.
"""

from __future__ import annotations

import datetime as _dt
import json
from typing import Any

import support
from agentfactory import agents, jobs
from agentfactory.util import atomic_write_text, iso

T0 = _dt.datetime(2026, 12, 8, 10, 0, 0, tzinfo=_dt.timezone.utc)
WF_MAIN = "wfExam001"
WF_UTIL = "wfExam009"
DOOR = "Test Door"
CAPTURE_NODE = "Test: Capture Outbound"


class Clock:
    """A clock the tests move by hand; every capture and every command reads it."""

    def __init__(self, start: _dt.datetime = T0) -> None:
        self.now = start

    def tick(self, seconds: float = 1) -> _dt.datetime:
        self.now = self.now + _dt.timedelta(seconds=seconds)
        return self.now


class Ids:
    """A repeatable source of synthetic user ids (``t-`` + 10 hex)."""

    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> str:
        self.n += 1
        return f"t-{self.n:010x}"


def agent_doc(door: str | None = "chat", status: str = "draft") -> dict[str, Any]:
    """The parts of ``agent.json`` the exam reads (an invented customer-chat agent)."""
    test_door = None
    if door:
        test_door = {"workflow": "main", "trigger_node": DOOR, "input": door, "capture_node": CAPTURE_NODE,
                     "reply_field": "text", "gates": [{"node": "¿Es prueba?", "test_output": 0}],
                     "live_only_nodes": ["Meta: Enviar texto"], "tenant": "test",
                     "protection": "Chat trigger that is not public"}
    return {
        "status": status,
        "workflows": [
            {"key": "main", "role": "main", "id": WF_MAIN, "published_version": None, "published_at": None},
            {"key": "helper", "role": "utility", "id": WF_UTIL, "published_version": None, "published_at": None},
        ],
        "ai": {"agent_nodes": ["Agente"], "model_nodes": ["Modelo"], "memory_node": None, "prompts": [],
               "tools": [
                   {"name": "derivar_a_humano", "workflow": "main", "node": "derivar_a_humano", "effect": "write",
                    "file": "prompts/tools/derivar_a_humano.md", "parameter": "/toolDescription", "approval": None},
                   {"name": "buscar_propiedades", "workflow": "main", "node": "Buscar propiedades", "effect": "read",
                    "file": "prompts/tools/buscar_propiedades.md", "parameter": "/toolDescription", "approval": None},
               ], "controls": {}},
        "test_door": test_door,
    }


def setup_agent(tw: support.TempWorkspace, client: Any, slug: str = "sales", door: str | None = "chat",
                status: str = "draft") -> dict[str, Any]:
    tw.add_agent(client, slug, archetype="other")
    data = agents.load_agent(client.dir, slug)
    data.update(agent_doc(door, status))
    agents.save_agent(client.dir, slug, data)
    return data


def set_agent(client: Any, slug: str, **fields: Any) -> None:
    data = agents.load_agent(client.dir, slug)
    data.update(fields)
    agents.save_agent(client.dir, slug, data)


def scenario_text(sid: str, level: str = "behavior", when: list[str] | None = None, then: list[str] | None = None,
                  judge: list[str] | None = None, tags: str = "[]", status: str = "active", extra: str = "") -> str:
    when = when if when is not None else (['user: "Hola, quiero hablar con una persona"'] if level != "plumbing"
                                          else ["pin: fixtures/pin-basic.json"])
    then = then if then is not None else ["replies_count: >=1"]
    lines = ["---", f"id: {sid}", f"title: Invented scenario {sid}", "rules: []", f"tags: {tags}", f"level: {level}",
             f"status: {status}"]
    if extra:
        lines.append(extra)
    lines += ["---", "## Given", "A new customer. Business hours.", "", "## When"]
    lines += [f"- {w}" for w in when]
    lines += ["", "## Then"] + [f"- {t}" for t in then]
    if judge:
        lines += ["", "## Judge"] + [f"- {q}" for q in judge]
    return "\n".join(lines) + "\n"


def write_scenario(client: Any, slug: str, sid: str, name: str, **kwargs: Any):
    path = client.agent_dir(slug) / "tests" / f"{sid}-{name}.md"
    atomic_write_text(path, scenario_text(sid, **kwargs))
    return path


def write_fixture(client: Any, slug: str, name: str, data: Any):
    path = client.agent_dir(slug) / "tests" / "fixtures" / name
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return path


def run_entry(items: list[Any] | None = None, status: str = "success", token_usage: dict[str, Any] | None = None
              ) -> dict[str, Any]:
    entry: dict[str, Any] = {"startTime": 0, "executionIndex": 0, "source": [], "hints": [], "executionTime": 1,
                             "executionStatus": status,
                             "data": {"main": [[{"json": item, "pairedItem": {"item": 0}} for item in items or []]]}}
    if token_usage is not None:
        entry["metadata"] = {"tokenUsage": token_usage}
    return entry


def run_data(replies: list[str] = (), tools: list[str] = (), nodes: list[str] = (), usage: dict[str, Any] | None = None,
             failed_tools: list[str] = (), outputs: dict[str, list[Any]] | None = None) -> dict[str, list[Any]]:
    """Synthetic ``runData``: the test door, the agent, tool nodes, the capture node with ``replies``."""
    data: dict[str, list[Any]] = {DOOR: [run_entry([{"user": "t-x"}])],
                                  "Agente": [run_entry([{"output": "invented"}], token_usage=usage)]}
    for node in tools:
        data[node] = [run_entry([{"result": "invented"}])]
    for node in failed_tools:
        data[node] = [run_entry([], status="error")]
    for node in nodes:
        data.setdefault(node, [run_entry([{"ok": True}])])
    for node, items in (outputs or {}).items():
        data[node] = [run_entry(items)]
    if replies:
        data[CAPTURE_NODE] = [run_entry([{"text": r} for r in replies])]
    return data


def execution_response(execution_id: str, workflow_id: str = WF_MAIN, status: str = "success",
                       data: dict[str, Any] | None = None, error: dict[str, Any] | None = None,
                       started: str = "2026-12-08T10:00:00.000Z") -> dict[str, Any]:
    result: dict[str, Any] = {"runData": data if data is not None else run_data(["Invented reply"])}
    if error:
        result["error"] = error
    return {"execution": {"id": execution_id, "workflowId": workflow_id, "mode": "manual", "status": status,
                          "startedAt": started, "stoppedAt": None if status in ("running", "waiting") else started,
                          "retryOf": None, "retrySuccessId": None, "waitTill": None},
            "data": {"version": 1, "startData": {}, "resultData": result,
                     "executionData": {"runtimeData": {"source": "manual"}}}}


def fetch_input(execution_id: str, response: dict[str, Any] | None = None, include_data: bool = True,
                workflow_id: str | None = None) -> dict[str, Any]:
    """The input of ``get_workflow_execution`` as the real connector takes it: ``workflowId`` and ``executionId``
    (both required), ``includeData`` optional. The workflow id defaults to the one the response names."""
    execution = (response or {}).get("execution") if isinstance(response, dict) else None
    named = execution.get("workflowId") if isinstance(execution, dict) else None
    return {"workflowId": workflow_id or named or WF_MAIN, "executionId": execution_id, "includeData": include_data}


class FakeTester:
    """Writes the captures a dictated call would produce."""

    def __init__(self, tw: support.TempWorkspace, clock: Clock) -> None:
        self.tw = tw
        self.clock = clock
        self.counter = 700

    def new_execution(self) -> str:
        self.counter += 1
        return f"exec-{self.counter}"

    def call(self, call: dict[str, Any], response: Any, ok: bool | None = None, agent_type: str = "agentfactory:tester"):
        return self.tw.capture(call["tool"], call["input"], response, at=self.clock.tick(), ok=ok, agent_type=agent_type)

    def fetch(self, execution_id: str, response: dict[str, Any], include_data: bool = True):
        """The fetch the way the real connector takes it: both ids (the recorder names it after the workflow)."""
        return self.tw.capture("get_workflow_execution", fetch_input(execution_id, response, include_data),
                               response, at=self.clock.tick(), agent_type="agentfactory:tester")

    def run(self, answer: dict[str, Any], replies: list[str] = ("Invented reply",), tools: list[str] = (),
            nodes: list[str] = (), usage: dict[str, Any] | None = None, status: str = "success",
            error: dict[str, Any] | None = None, outputs: dict[str, list[Any]] | None = None,
            id_in_response: bool = True, workflow_id: str = WF_MAIN, fetch: bool = True) -> str:
        """Make the dictated call of ``answer`` (an ``exam next`` result) and fetch its execution."""
        call = answer["call"]
        execution_id = self.new_execution()
        self.call(call, {"executionId": execution_id} if id_in_response else {"accepted": True})
        if fetch:
            data = run_data(list(replies), list(tools), list(nodes), usage, outputs=outputs)
            self.fetch(execution_id, execution_response(execution_id, workflow_id, status, data, error))
        return execution_id

    def plumbing_inline(self, answer: dict[str, Any], data: dict[str, Any] | None = None, status: str = "success"):
        """A ``test_workflow`` result carrying its run data inline (no execution id)."""
        response = {"success": status == "success", "status": status,
                    "data": {"resultData": {"runData": data if data is not None else run_data(nodes=["Normalizar"])}}}
        return self.call(answer["call"], response)


def fresh_details(tw: support.TempWorkspace, clock: Clock, version: str = "ver-010", util_version: str = "ver-900",
                  nodes: list[str] | None = None) -> None:
    """Fresh ``get_workflow_details`` captures of both workflows (the main one with ``version``)."""
    workflow: dict[str, Any] = {"id": WF_MAIN, "name": "Invented agent", "versionId": version,
                                "activeVersionId": None}
    detail = "execution"
    if nodes is not None:
        workflow["nodes"] = [{"id": f"n{i}", "name": n, "type": "n8n-nodes-base.set", "parameters": {}}
                             for i, n in enumerate(nodes)]
        workflow["connections"] = {}
        detail = "full"
    tw.capture("get_workflow_details", {"workflowId": WF_MAIN, "detailLevel": detail}, {"workflow": workflow},
               at=clock.tick())
    tw.capture("get_workflow_details", {"workflowId": WF_UTIL, "detailLevel": "execution"},
               {"workflow": {"id": WF_UTIL, "versionId": util_version, "activeVersionId": None}}, at=clock.tick())


class ExamTestCase(support.WorkspaceTestCase):
    """A workspace with a client, an agent with a chat test door, a job, a clock and a fake tester."""

    work_type = "enhancement"
    door: str | None = "chat"
    agent_status = "draft"
    weight = "standard"

    def setUp(self) -> None:
        super().setUp()
        self.tw = self.make_workspace()
        self.client = self.tw.add_client()
        self.agent = setup_agent(self.tw, self.client, door=self.door, status=self.agent_status)
        self.flows = support.load_flows()
        self.store = jobs.JobStore(self.client, self.flows)
        self.clock = Clock()
        self.ids = Ids()
        self.tester = FakeTester(self.tw, self.clock)
        self.job = jobs.create(self.store, self.work_type, "Invented change", agent="sales", weight=self.weight)
        self.job_dir = self.store.job_dir(self.job["id"])

    # -- shortcuts -----------------------------------------------------------

    def scenario(self, sid: str, name: str = "demo", **kwargs: Any):
        return write_scenario(self.client, "sales", sid, name, **kwargs)

    def fixture(self, name: str, data: Any):
        return write_fixture(self.client, "sales", name, data)

    def plan(self, **kwargs: Any) -> dict[str, Any]:
        from agentfactory import exam

        kwargs.setdefault("now", self.clock.tick())
        return exam.plan(self.store, self.job["id"], **kwargs)

    def begin(self, version: str = "ver-010") -> dict[str, Any]:
        from agentfactory import exam

        fresh_details(self.tw, self.clock, version)
        return exam.begin(self.store, self.job["id"], now=self.clock.tick())

    def next(self, **kwargs: Any) -> dict[str, Any]:
        from agentfactory import exam

        return exam.next_call(self.store, self.job["id"], now=self.clock.tick(), new_id=self.ids, **kwargs)

    def record(self, **kwargs: Any) -> dict[str, Any]:
        from agentfactory import exam

        return exam.record(self.store, self.job["id"], now=self.clock.tick(), **kwargs)

    def end(self, version: str = "ver-010") -> dict[str, Any]:
        from agentfactory import exam

        fresh_details(self.tw, self.clock, version)
        return exam.end(self.store, self.job["id"], now=self.clock.tick())

    def loop(self, **run_kwargs: Any) -> list[dict[str, Any]]:
        """Run every dictated call with the same fake result until ``done`` or ``stop``."""
        records = []
        for _ in range(200):
            answer = self.next()
            if answer["done"] or answer["stop"]:
                return records
            self.tester.run(answer, **run_kwargs)
            records.append(self.record())
        raise AssertionError("the loop did not finish")

    def result(self, **kwargs: Any) -> dict[str, Any]:
        from agentfactory import exam

        return exam.result(self.store, self.job["id"], **kwargs)

    def evidence(self, sid: str, run: int = 1, phase: str = "exam") -> dict[str, Any]:
        from agentfactory import evidence

        doc = evidence.load_evidence(evidence.evidence_path(self.job_dir, sid, run, phase))
        assert doc is not None, f"no evidence for {sid} run {run}"
        return doc


__all__ = ["T0", "WF_MAIN", "WF_UTIL", "DOOR", "CAPTURE_NODE", "Clock", "Ids", "FakeTester", "ExamTestCase",
           "agent_doc", "setup_agent", "set_agent", "scenario_text", "write_scenario", "write_fixture", "run_entry",
           "run_data", "execution_response", "fresh_details", "iso"]
