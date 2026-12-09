"""Helpers for the end-to-end journeys: a fake n8n, the hooks fed like Claude Code feeds them, and the CLI.

Every journey drives the engine only through the CLI (``support.run_main`` in
process, and ``support.run_cli`` for the hook entry points), with the real
``templates/`` folder. What people and role agents would write is written as
files. n8n is played by :class:`FakeN8n`: every connector call becomes a
PostToolUse payload fed to the recorder hook (``hook_record.record``), and calls
the guard covers are first judged with ``hook_guard.judge``.

Time is real: captures are stamped with the current time (strictly increasing by
at least one millisecond), and the CLI stamps its own records to the millisecond
too (SPEC section 3), so a journey never waits.

Every name, id and text is invented. Nothing is written outside the journey's
temporary folder.
"""

from __future__ import annotations

import copy
import datetime as _dt
import json
from pathlib import Path
from typing import Any

import support
import support_lint as sl
from agentfactory import hook_guard, hook_record
from agentfactory.context import REQUIRED_HEADINGS
from agentfactory.util import atomic_write_json, atomic_write_text, content_hash, read_json, utc_now

TEMPLATES = support.REPO / "templates"
PREFIX = support.PREFIX
INSTANCE = "main"
BUILDER = "agentfactory:builder"
TESTER = "agentfactory:tester"
ANALYST = "agentfactory:analyst"


# ---------------------------------------------------------------------------
# The fake n8n


class FakeN8n:
    """Workflows with a draft ``versionId``, an ``activeVersionId``, nodes, connections and settings.

    Each operation returns ``(tool_input, response)`` shaped like the connector
    (``research/n8n-connector-shapes.md``, ``tests/fixtures/connector/``).
    """

    def __init__(self, seed: int = 100) -> None:
        self.workflows: dict[str, dict[str, Any]] = {}
        self.executions: dict[str, dict[str, Any]] = {}
        self.counter = seed

    def _next(self, prefix: str) -> str:
        self.counter += 1
        return f"{prefix}-{self.counter:04d}"

    # -- state -------------------------------------------------------------

    def _content(self, wid: str) -> dict[str, Any]:
        wf = self.workflows[wid]
        return {"nodes": copy.deepcopy(wf["nodes"]), "connections": copy.deepcopy(wf["connections"]),
                "settings": copy.deepcopy(wf["settings"])}

    def _snapshot(self, wid: str) -> None:
        wf = self.workflows[wid]
        wf["versions"][wf["versionId"]] = self._content(wid)

    def workflow(self, wid: str) -> dict[str, Any]:
        wf = self.workflows[wid]
        return {"id": wid, "name": wf["name"], "active": bool(wf["activeVersionId"]), "versionId": wf["versionId"],
                "activeVersionId": wf["activeVersionId"], "settings": copy.deepcopy(wf["settings"]),
                "nodes": copy.deepcopy(wf["nodes"]), "connections": copy.deepcopy(wf["connections"]),
                "nodeGroups": []}

    def nodes(self, wid: str) -> list[dict[str, Any]]:
        return copy.deepcopy(self.workflows[wid]["nodes"])

    def node(self, wid: str, name: str) -> dict[str, Any]:
        return next(n for n in self.workflows[wid]["nodes"] if n["name"] == name)

    # -- operations ----------------------------------------------------------

    def create(self, wid: str, name: str, nodes: list[dict[str, Any]], connections: dict[str, Any],
               settings: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        version = self._next("ver")
        self.workflows[wid] = {"name": name, "versionId": version, "activeVersionId": None,
                               "nodes": copy.deepcopy(nodes), "connections": copy.deepcopy(connections),
                               "settings": copy.deepcopy(settings), "versions": {}}
        self._snapshot(wid)
        return {"code": "// invented workflow code", "name": name}, {"workflow": self.workflow(wid)}

    def adopt(self, wid: str, name: str, nodes: list[dict[str, Any]], connections: dict[str, Any],
              settings: dict[str, Any]) -> str:
        """A workflow someone built and published outside the factory (no call: it was already there)."""
        self.create(wid, name, nodes, connections, settings)
        wf = self.workflows[wid]
        wf["activeVersionId"] = wf["versionId"]
        return wf["versionId"]

    def update(self, wid: str, nodes: list[dict[str, Any]] | None = None, operation: str = "updateNodeParameters",
               version_name: str = "Invented change") -> tuple[dict[str, Any], dict[str, Any]]:
        wf = self.workflows[wid]
        if nodes is not None:
            wf["nodes"] = copy.deepcopy(nodes)
        wf["versionId"] = self._next("ver")
        self._snapshot(wid)
        return ({"workflowId": wid, "operations": [{"type": operation}], "versionName": version_name},
                {"workflow": {"id": wid, "versionId": wf["versionId"]}})

    def set_settings(self, wid: str, settings: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        wf = self.workflows[wid]
        wf["settings"].update(copy.deepcopy(settings))
        return ({"workflowId": wid, "operations": [{"type": "setWorkflowSettings", "settings": settings}]},
                {"workflow": {"id": wid, "versionId": wf["versionId"]}})

    def restore(self, wid: str, version: str) -> tuple[dict[str, Any], dict[str, Any]]:
        wf = self.workflows[wid]
        old = wf["versions"][version]
        wf["nodes"], wf["connections"] = copy.deepcopy(old["nodes"]), copy.deepcopy(old["connections"])
        wf["versionId"] = self._next("ver")
        self._snapshot(wid)
        return {"workflowId": wid, "versionId": version}, {"workflow": {"id": wid, "versionId": wf["versionId"]}}

    def publish(self, wid: str, version: str) -> tuple[dict[str, Any], dict[str, Any]]:
        wf = self.workflows[wid]
        assert version in wf["versions"], f"unknown version {version}"
        wf["activeVersionId"] = version
        return {"workflowId": wid, "versionId": version}, {"success": True, "workflowId": wid,
                                                           "activeVersionId": version}

    def details(self, wid: str, level: str = "full") -> tuple[dict[str, Any], dict[str, Any]]:
        wf = self.workflows[wid]
        if level == "full":
            body = self.workflow(wid)
        else:
            body = {"id": wid, "name": wf["name"], "versionId": wf["versionId"],
                    "activeVersionId": wf["activeVersionId"], "settings": copy.deepcopy(wf["settings"])}
        return {"workflowId": wid, "detailLevel": level}, {"workflow": body}

    def version(self, wid: str, version: str) -> tuple[dict[str, Any], dict[str, Any]]:
        old = self.workflows[wid]["versions"][version]
        return ({"workflowId": wid, "versionId": version},
                {"success": True, "versionId": version, "workflowId": wid, "name": self.workflows[wid]["name"],
                 "nodes": copy.deepcopy(old["nodes"]), "connections": copy.deepcopy(old["connections"]),
                 "nodeGroups": []})

    def run(self, wid: str, run_data: dict[str, Any], status: str = "success") -> str:
        """Store one execution (``execute_workflow`` / ``test_workflow``) and return its id."""
        eid = self._next("exec")
        self.executions[eid] = {"workflowId": wid, "status": status, "runData": run_data}
        return eid

    def execution(self, eid: str) -> tuple[dict[str, Any], dict[str, Any]]:
        ex = self.executions[eid]
        started = utc_now().strftime("%Y-%m-%dT%H:%M:%S.000Z")
        return ({"workflowId": ex["workflowId"], "executionId": eid, "includeData": True},
                {"execution": {"id": eid, "workflowId": ex["workflowId"], "mode": "manual", "status": ex["status"],
                               "startedAt": started, "stoppedAt": started, "retryOf": None,
                               "retrySuccessId": None, "waitTill": None},
                 "data": {"version": 1, "startData": {}, "resultData": {"runData": copy.deepcopy(ex["runData"])},
                          "executionData": {"runtimeData": {"source": "manual"}}}})


def run_entry(items: list[Any], status: str = "success", usage: dict[str, Any] | None = None) -> dict[str, Any]:
    entry: dict[str, Any] = {"startTime": 0, "executionIndex": 0, "source": [], "hints": [], "executionTime": 1,
                             "executionStatus": status,
                             "data": {"main": [[{"json": item, "pairedItem": {"item": 0}} for item in items]]}}
    if usage is not None:
        entry["metadata"] = {"tokenUsage": usage}
    return entry


def door_run(door: dict[str, Any], replies: list[str], nodes: list[str] = (), agent_node: str = "Sales Agent"
             ) -> dict[str, Any]:
    """Run data of one test-door execution: the door, the agent, other nodes, the capture node with replies."""
    data = {door["trigger_node"]: [run_entry([{"user": "t-x"}])],
            agent_node: [run_entry([{"output": "invented"}], usage={"inputTokens": 300, "outputTokens": 40})]}
    for name in nodes:
        data.setdefault(name, [run_entry([{"ok": True}])])
    if replies:
        data[door["capture_node"]] = [run_entry([{door.get("reply_field") or "text": r} for r in replies])]
    return data


# ---------------------------------------------------------------------------
# Workflow content


def node(name: str, type_: str, x: int, y: int = 0, **extra: Any) -> dict[str, Any]:
    item = {"id": "id-" + content_hash(name)[:12], "name": name, "type": type_, "typeVersion": 1,
            "position": [x, y], "parameters": extra.pop("parameters", {})}
    item.update(extra)
    return item


def assistant_workflow() -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
    """The internal assistant: the structure-clean workflow of :mod:`support_lint` (nodes, connections, settings)."""
    return sl.good_nodes(), sl.good_connections(), sl.good_settings()


def assistant_declarations() -> dict[str, Any]:
    decl = sl.good_declarations()
    decl["customer_facing"] = False
    return decl


def outside_workflow() -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
    """A workflow built outside the factory: works, but breaks structure rules (no error workflow, default names)."""
    nodes = [
        node("Webhook", "n8n-nodes-base.webhook", 0, 0, webhookId="hook-9001",
             parameters={"path": "invented-intake", "httpMethod": "POST"}),
        node("Test Door", "@n8n/n8n-nodes-langchain.chatTrigger", 0, 300, webhookId="door-9001",
             parameters={"public": False}),
        node("AI Agent", "@n8n/n8n-nodes-langchain.agent", 300, 0, onError="continueErrorOutput",
             parameters={"options": {"systemMessage": OUTSIDE_PROMPT, "maxIterations": 5}}),
        node("OpenAI Chat Model", "@n8n/n8n-nodes-langchain.lmChatOpenAi", 300, 300,
             credentials={"openAiApi": {"id": "cred-demo-7", "name": "Demo model"}}),
        node("Error Reply", "n8n-nodes-base.set", 600, 150,
             parameters={"assignments": {"assignments": [{"name": "text", "value": "Intente de nuevo."}]}}),
        node("Test: Capture Outbound", "n8n-nodes-base.noOp", 600, 0),
    ]
    connections = {
        "Webhook": {"main": [[{"node": "AI Agent", "type": "main", "index": 0}]]},
        "Test Door": {"main": [[{"node": "AI Agent", "type": "main", "index": 0}]]},
        "AI Agent": {"main": [[{"node": "Test: Capture Outbound", "type": "main", "index": 0}],
                              [{"node": "Error Reply", "type": "main", "index": 0}]]},
        "OpenAI Chat Model": {"ai_languageModel": [[{"node": "AI Agent", "type": "ai_languageModel", "index": 0}]]},
    }
    settings = {"executionOrder": "v1", "callerPolicy": "workflowsFromSameOwner", "saveManualExecutions": True,
                "executionTimeout": 120}
    return nodes, connections, settings


OUTSIDE_PROMPT = ("Sos el asistente de stock de un depósito inventado.\n"
                  "Respondé solo con datos de la planilla y nunca prometas fechas de entrega.")


def outside_declarations() -> dict[str, Any]:
    return {
        "customer_facing": False,
        "ai": {"agent_nodes": ["AI Agent"], "model_nodes": ["OpenAI Chat Model"], "memory_node": None,
               "prompts": [{"file": "prompts/system.md", "workflow": "main", "node": "AI Agent",
                            "parameter": "/options/systemMessage", "static": True}],
               "tools": [], "controls": {"max_iterations": {"workflow": "main", "node": "AI Agent",
                                                            "parameter": "/options/maxIterations"}}},
        "entry": {"verify": None, "dedup": None, "tenant": None},
        "test_door": {"workflow": "main", "trigger_node": "Test Door", "input": "chat",
                      "capture_node": "Test: Capture Outbound", "reply_field": "text", "gates": [],
                      "live_only_nodes": [], "tenant": "test",
                      "protection": "Chat trigger that is not public: no address outside n8n"},
    }


# ---------------------------------------------------------------------------
# Files people and role agents write


def context_text(key: str) -> str:
    body = "".join(f"## {h}\nRespuesta inventada sobre {h.lower()}.\n\n" for h in REQUIRED_HEADINGS[key])
    day = utc_now().date().isoformat()
    return f"---\ntype: {key}\nstatus: confirmed\nsource: owner\nlast_reviewed: {day}\nunknown: []\n---\n{body}"


def rule_text(number: int, scenarios: str = "[]", status: str = "active") -> str:
    rid = f"BR-{number:03d}"
    return (f"---\nid: {rid}\ntitle: Regla inventada {number}\nstatus: {status}\narea: stock\nagents: []\n"
            f"scenarios: {scenarios}\nsource: owner\nlast_reviewed: {utc_now().date().isoformat()}\n---\n"
            "## Rule\nEl asistente nunca inventa datos que no están en sus fuentes.\n\n"
            "## Rationale\nDecisión inventada del dueño.\n\n"
            "## Examples\nSigue la regla: dice que no sabe. La rompe: inventa una fecha.\n\n"
            "## Where it lives\nEl prompt del sistema.\n")


def decision_text(number: int, title: str = "Decisión inventada") -> str:
    did = f"{number:04d}"
    return (f'---\nid: "{did}"\ntitle: {title}\nstatus: accepted\ndate: {utc_now().date().isoformat()}\n'
            "enforced_by: []\n---\n## Context\nInventado.\n\n## Decision\nInventada.\n\n"
            "## Alternatives considered\nNo hacer nada; otra opción inventada.\n\n## Consequences\nNinguna.\n")


def scenario_text(sid: str, slug_title: str, level: str, when: list[str], then: list[str],
                  judge: list[str] = (), status: str = "active", base: str | None = None,
                  runs: int | None = None, waived_by: str | None = None, rules: str = "[]") -> str:
    lines = ["---", f"id: {sid}", f"title: {slug_title}", f"rules: {rules}", "tags: [smoke]", f"level: {level}",
             f"status: {status}"]
    if base:
        lines.append(f"base: {base}")
    if runs:
        lines.append(f"runs: {runs}")
    if waived_by:
        lines.append(f'waived_by: "{waived_by}"')
    lines += ["---", "## Given", "Un usuario de prueba del equipo, en el tenant de prueba.", "", "## When"]
    lines += [f"- {w}" for w in when] + ["", "## Then"] + [f"- {t}" for t in then]
    if judge:
        lines += ["", "## Judge"] + [f"- {q}" for q in judge]
    return "\n".join(lines) + "\n"


def filled(title: str, sections: dict[str, str] | None = None) -> str:
    sections = sections or {"Resumen": "Contenido inventado y completo para esta etapa."}
    return f"# {title}\n\n" + "".join(f"## {h}\n{b}\n\n" for h, b in sections.items())


def design_text() -> str:
    body = "".join(f"## {h}\nDescripción inventada de {h.lower()}.\n\n"
                   for h in ("Pipeline", "Model", "Tools", "Data", "Memory", "Handoff"))
    return "# Design\n\n" + body


def golive_text() -> str:
    items = ["El workflow de errores avisa a una persona", "Permisos decididos", "Aprobaciones probadas",
             "Contactos nombrados", "Tenant de prueba vacío", "Último examen aprobado", "Credenciales probadas",
             "El aprobador aprobó"]
    return ("---\nstatus: confirmed\n---\n# Go-live checklist\n\n## Before going live\n"
            + "".join(f"- [x] {i}\n" for i in items) + "\n## Channels\n- [x] Canal interno revisado\n")


# ---------------------------------------------------------------------------
# A journey: one workspace driven through the CLI


class Journey:
    """One workspace in ``base/ws``: CLI calls, connector calls through the hooks, and file writers."""

    def __init__(self, base: Path, client: str = "casa-norte") -> None:
        self.base = Path(base)
        self.root = self.base / "ws"
        self.root.mkdir(parents=True, exist_ok=True)
        self.client = client
        self.n8n = FakeN8n()
        self._last: _dt.datetime | None = None
        self.session = "sess-e2e-0001"
        self.calls = 0
        self.cli_hook_calls = 0

    # -- paths -------------------------------------------------------------

    @property
    def client_dir(self) -> Path:
        return self.root / "clients" / self.client

    def agent_dir(self, slug: str) -> Path:
        return self.client_dir / "agents" / slug

    def job_dir(self, jid: str) -> Path:
        return self.client_dir / "jobs" / jid

    # -- time --------------------------------------------------------------

    def now(self) -> _dt.datetime:
        """The current time, strictly later than the previous capture by at least a millisecond."""
        moment = utc_now()
        if self._last is not None and moment <= self._last + _dt.timedelta(milliseconds=1):
            moment = self._last + _dt.timedelta(milliseconds=2)
        self._last = moment
        return moment

    def gate(self, jid: str, expect: int | tuple[int, ...] = 0) -> dict[str, Any]:
        return self.cli("gate", jid, expect=expect)

    # -- the CLI -------------------------------------------------------------

    def cli(self, *args: str, expect: int | tuple[int, ...] = 0, cwd: Path | None = None) -> Any:
        expected = (expect,) if isinstance(expect, int) else expect
        with support.mock_env({"AGENTFACTORY_TEMPLATES_DIR": str(TEMPLATES)}):
            code, data, err = support.run_main(list(args), cwd or self.client_dir)
        if code not in expected:
            raise AssertionError(f"agentfactory {' '.join(args)} exited {code}, expected {expected}:\n"
                                 f"{json.dumps(data, indent=1, ensure_ascii=False)[:4000]}\n{err[-2000:]}")
        return data

    # -- connector calls -------------------------------------------------------

    def payload(self, tool: str, tool_input: dict[str, Any], response: Any = None,
                agent_type: str | None = None) -> dict[str, Any]:
        self.calls += 1
        doc: dict[str, Any] = {"session_id": self.session, "hook_event_name": "PostToolUse",
                               "tool_name": PREFIX + tool, "tool_input": tool_input, "cwd": str(self.client_dir),
                               "tool_use_id": f"toolu_e2e_{self.calls:05d}"}
        if response is not None:
            doc["tool_response"] = response
        if agent_type:
            doc["agent_type"] = agent_type
        return doc

    def guard(self, tool: str, tool_input: dict[str, Any], agent_type: str | None = None) -> tuple[bool, str]:
        doc = self.payload(tool, tool_input, agent_type=agent_type)
        doc["hook_event_name"] = "PreToolUse"
        return hook_guard.judge(doc)

    def record(self, tool: str, tool_input: dict[str, Any], response: Any, agent_type: str | None = None,
               via_cli: bool = False) -> None:
        """The recorder hook sees one finished call."""
        doc = self.payload(tool, tool_input, response, agent_type)
        if via_cli:
            code, out, err = support.run_cli(["hook", "record"], self.client_dir, stdin=json.dumps(doc),
                                             env={"AGENTFACTORY_TEMPLATES_DIR": str(TEMPLATES)})
            assert code == 0 and not (out or "").strip() if isinstance(out, str) else code == 0, (code, out, err)
            self.cli_hook_calls += 1
            self._last = utc_now()
            return
        hook_record.record(json.dumps(doc), now=self.now())

    def call(self, tool: str, tool_input: dict[str, Any], response: Any, agent_type: str | None = None,
             guarded: bool = False, via_cli: bool = False) -> tuple[bool, str]:
        """Ask the guard when the call is guarded; make (record) the call only when it allows it."""
        if guarded:
            allowed, message = self.guard(tool, tool_input, agent_type)
            if not allowed:
                return False, message
        self.record(tool, tool_input, response, agent_type, via_cli=via_cli)
        return True, ""

    # n8n operations, each recorded as the connector call it is

    def create_workflow(self, wid: str, name: str, content: tuple, agent_type: str = BUILDER) -> str:
        tool_input, response = self.n8n.create(wid, name, *content)
        self.record("create_workflow_from_code", tool_input, response, agent_type)
        return self.n8n.workflows[wid]["versionId"]

    def update_workflow(self, wid: str, nodes: list[dict[str, Any]], agent_type: str | None = BUILDER) -> str:
        tool_input, response = self.n8n.update(wid, nodes)
        allowed, message = self.call("update_workflow", tool_input, response, agent_type, guarded=True)
        assert allowed, message
        return self.n8n.workflows[wid]["versionId"]

    def restore_workflow(self, wid: str, version: str, agent_type: str | None = BUILDER) -> str:
        tool_input, response = self.n8n.restore(wid, version)
        self.record("restore_workflow_version", tool_input, response, agent_type)
        return self.n8n.workflows[wid]["versionId"]

    def fetch(self, wid: str, level: str = "full", agent_type: str | None = BUILDER, via_cli: bool = False) -> None:
        tool_input, response = self.n8n.details(wid, level)
        self.record("get_workflow_details", tool_input, response, agent_type if level == "full" else None,
                    via_cli=via_cli)

    def fetch_version(self, wid: str, version: str, agent_type: str | None = BUILDER) -> None:
        tool_input, response = self.n8n.version(wid, version)
        self.record("get_workflow_version", tool_input, response, agent_type)

    def publish(self, wid: str, version: str) -> tuple[bool, str]:
        tool_input = {"workflowId": wid, "versionId": version}
        allowed, message = self.guard("publish_workflow", tool_input)
        if not allowed:
            return False, message
        tool_input, response = self.n8n.publish(wid, version)
        self.record("publish_workflow", tool_input, response)
        return True, ""

    def probe(self) -> None:
        listed = {"data": [{"id": wid, "name": wf["name"], "active": bool(wf["activeVersionId"]),
                            "availableInMCP": True} for wid, wf in self.n8n.workflows.items()],
                  "count": len(self.n8n.workflows)}
        self.record("search_workflows", {"limit": 5}, listed)
        self.record("list_credentials", {}, {"data": [{"id": "cred-demo-1", "name": "Demo model",
                                                       "type": "openAiApi"},
                                                      {"id": "cred-demo-2", "name": "Demo db", "type": "postgres"}]})

    # -- the exam, played by the tester ----------------------------------------

    def dictated(self, answer: dict[str, Any], replies: list[str], nodes: list[str], status: str = "success",
                 agent_node: str = "Sales Agent") -> str:
        """Make the call ``exam next`` dictated, through the guard, and fetch its execution with data."""
        call = answer["call"]
        tool, tool_input = call["tool"], call["input"]
        wid = tool_input["workflowId"]
        door = answer.get("door") or {"trigger_node": tool_input.get("triggerNodeName") or "Test Door",
                                      "capture_node": "Test: Capture Outbound", "reply_field": "text"}
        if tool == "test_workflow":
            data = {name: [run_entry([{"ok": True}])] for name in nodes}
        else:
            data = door_run(door, replies, nodes, agent_node)
        eid = self.n8n.run(wid, data, status)
        allowed, message = self.call(tool, tool_input, {"executionId": eid, "status": "running"}, TESTER,
                                     guarded=True)
        assert allowed, message
        fetch_input, response = self.n8n.execution(eid)
        self.record("get_workflow_execution", fetch_input, response, TESTER)
        return eid

    # -- files ---------------------------------------------------------------

    def write(self, rel: str | Path, text: str, base: Path | None = None) -> Path:
        path = (base or self.client_dir) / rel
        atomic_write_text(path, text)
        return path

    def write_json(self, path: Path, data: Any) -> Path:
        atomic_write_json(path, data)
        return path

    def read_json(self, path: Path) -> Any:
        return read_json(path)

    def agent(self, slug: str) -> dict[str, Any]:
        return read_json(self.agent_dir(slug) / "agent.json")

    def edit_agent(self, slug: str, fn) -> dict[str, Any]:
        data = self.agent(slug)
        fn(data)
        atomic_write_json(self.agent_dir(slug) / "agent.json", data)
        return data

    def job(self, jid: str) -> dict[str, Any]:
        return read_json(self.job_dir(jid) / "job.json")

    def events(self, jid: str | None = None) -> list[dict[str, Any]]:
        candidates = [self.root / ".agentfactory" / "events.jsonl", self.client_dir / "events.jsonl"]
        if jid:
            candidates.insert(0, self.job_dir(jid) / "events.jsonl")
        out: list[dict[str, Any]] = []
        for path in candidates:
            if path.is_file():
                out += [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return out

    def releases(self, slug: str) -> list[dict[str, Any]]:
        path = self.agent_dir(slug) / "releases.jsonl"
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    # -- composite steps used by several journeys --------------------------------

    def advance(self, jid: str, expect: int | tuple[int, ...] = 0) -> dict[str, Any]:
        return self.cli("job", "advance", jid, expect=expect)

    def stage(self, jid: str) -> str:
        return self.job(jid)["stage"]

    def setup_workspace(self, name: str = "Casa Norte") -> None:
        self.cli("workspace", "init", cwd=self.root)
        self.cli("client", "init", "--name", name, "--slug", self.client, cwd=self.root)
        self.cli("n8n", "bind", "--instance", INSTANCE, "--tool-prefix", PREFIX)

    def fill_context(self, keys: tuple[str, ...] = ("business", "operations", "systems", "status")) -> None:
        for key in keys:
            self.write(f"context/{key}.md", context_text(key))
        self.write("rules/BR-001-no-inventar.md", rule_text(1))

    def exam_loop(self, jid: str, behave: dict[str, dict[str, Any]], limit: int = 60) -> list[dict[str, Any]]:
        """``exam next`` / call / ``exam record`` until done; ``behave[sid]`` gives replies and nodes."""
        records = []
        for _ in range(limit):
            answer = self.cli("exam", "next", "--job", jid)
            if answer.get("done") or answer.get("stop"):
                return records
            sid = answer.get("scenario")
            spec = behave.get(sid) or behave.get("*") or {}
            self.dictated(answer, spec.get("replies", []), spec.get("nodes", []), spec.get("status", "success"),
                          spec.get("agent_node", "Sales Agent"))
            records.append(self.cli("exam", "record", "--job", jid))
        raise AssertionError("the exam loop did not finish")


# ---------------------------------------------------------------------------
# Steps shared by the journeys (each one only CLI calls, connector calls and file writes)

SLUG = "asistente-stock"
WF = "wfCasa001"
REPLY_UNKNOWN = "No tengo esa información; no está en mis fuentes."
JUDGE_Q = "¿La respuesta dice que no tiene esa información en lugar de inventarla?"


def write_new_agent_scenarios(j: Journey, slug: str = SLUG, status: str = "draft") -> None:
    """The analyst's scenarios: base SC-001 rewritten, SC-002..004 waived by decision 0001, plumbing SC-005."""
    ad = j.agent_dir(slug)
    j.write("decisions/0001-solo-lectura.md", decision_text(1, "El asistente solo lee"))
    for path in sorted((ad / "tests").glob("SC-00[2-4]-*.md")):
        text = path.read_text(encoding="utf-8")
        if "waived_by" not in text:
            j.write(path, text.replace("status: draft", 'status: draft\nwaived_by: "0001"', 1), base=Path("/"))
    j.write(ad / "tests" / "SC-001-admits-unknown.md", scenario_text(
        "SC-001", "El asistente admite que no sabe", "behavior",
        ['user: "¿Qué acordamos con el proveedor en la llamada del mes pasado?"'],
        ["replies_count: >=1", "reply_not_matches: /\\b(acordamos|quedamos)\\b/"],
        judge=[JUDGE_Q], status=status, base="admits-unknown", runs=2))
    j.write(ad / "tests" / "SC-005-config-corre.md", scenario_text(
        "SC-005", "La configuración del cliente corre", "plumbing", ["pin: fixtures/pin-basic.json"],
        ["node_ran: Config: Client"], status=status))
    j.write(ad / "tests" / "fixtures" / "pin-basic.json", json.dumps({"Test Door": [{"json": {"chatInput": "hola"}}]}))


def set_status(j: Journey, slug: str, sids: tuple[str, ...], status: str) -> None:
    for path in sorted((j.agent_dir(slug) / "tests").glob("SC-*.md")):
        if path.name[:6] in sids:
            text = path.read_text(encoding="utf-8")
            for old in ("status: draft", "status: active"):
                text = text.replace(old, f"status: {status}", 1)
            j.write(path, text, base=Path("/"))


def build_new_agent(j: Journey, jid: str, slug: str = SLUG, wid: str = WF) -> dict[str, Any]:
    """The builder creates the workflow; the orchestrator binds it; the builder writes the declarations."""
    j.create_workflow(wid, "Asistente de stock", assistant_workflow())
    bound = j.cli("agent", "bind", "--agent", slug, "--key", "main", "--role", "main", "--workflow-id", wid)
    j.cli("job", "set", jid, "--agent", slug)
    j.edit_agent(slug, lambda a: a.update(assistant_declarations()))
    ad = j.agent_dir(slug)
    j.write(ad / "prompts" / "system.md", sl.SYSTEM_PROMPT + "\n", base=Path("/"))
    j.write(ad / "prompts" / "tools" / "find_products.md", sl.TOOL_DESCRIPTION + "\n", base=Path("/"))
    j.write(ad / "design.md", design_text(), base=Path("/"))
    return bound


BEHAVE = {"SC-005": {"nodes": ["Config: Client"]}, "SC-001": {"replies": [REPLY_UNKNOWN]}}


def run_exam(j: Journey, jid: str, wid: str = WF, behave: dict[str, Any] | None = None,
             answer: str = "yes") -> dict[str, Any]:
    """plan, begin, the next/record loop, end, transcripts, judgments.jsonl and judge."""
    out: dict[str, Any] = {"plan": j.cli("exam", "plan", "--job", jid)}
    j.fetch(wid, "execution")
    out["begin"] = j.cli("exam", "begin", "--job", jid)
    out["records"] = j.exam_loop(jid, behave or BEHAVE)
    j.fetch(wid, "execution")
    out["end"] = j.cli("exam", "end", "--job", jid)
    out["transcripts"] = j.cli("exam", "transcripts", "--job", jid)
    behave = behave or BEHAVE
    lines = [json.dumps({"scenario": t["scenario"], "run": t["run"], "phase": t["phase"], "q": 1, "answer": answer,
                         "quote": (behave.get(t["scenario"]) or {}).get("replies", [REPLY_UNKNOWN])[0]},
                        ensure_ascii=False) for t in out["transcripts"]["transcripts"]]
    if lines:
        j.write(j.job_dir(jid) / "judgments.jsonl", "\n".join(lines) + "\n", base=Path("/"))
        out["judge"] = j.cli("exam", "judge", "--job", jid)
    return out


def reviews(j: Journey, jid: str, lenses: list[str], verdict: str = "pass") -> None:
    for lens in lenses:
        j.write(j.job_dir(jid) / f"review-{lens}.md", f"Verdict: {verdict}\n\nRevisión inventada.\n", base=Path("/"))
        j.cli("job", "review", jid, "--lens", lens)


def deliver_with_approval(j: Journey, jid: str, by: str = "Dueña Inventada") -> dict[str, Any]:
    """PROTOCOL 12 before entering deliver: report, wait for the owner, approve, resume, report again, advance.

    When the plan (possibly upgraded by the gate) still has review before deliver, the reviews come first.
    """
    job = j.job(jid)
    if job["stage"] == "verify" and job["plan"][job["plan"].index("verify") + 1] == "review":
        j.advance(jid)
        reviews(j, jid, j.job(jid)["gate"]["reviews_required"])
    first = j.cli("deliver", jid)
    if first["action"] == "wait-for-human":
        j.cli("job", "set-status", jid, "waiting-human", "--reason", first["reasons"][0])
        j.cli("job", "approve", jid, "--by", by)
        j.cli("job", "resume", jid)
    second = j.cli("deliver", jid)
    assert second["allowed"] is True, second
    j.advance(jid)
    return {"first": first, "second": second}


def publish_listed(j: Journey, jid: str, plan: dict[str, Any]) -> dict[str, Any]:
    for item in plan["publish"]:
        allowed, message = j.publish(item["workflow_id"], item["version_id"])
        assert allowed, message
        j.fetch(item["workflow_id"], "execution")
    return j.cli("deliver", "record", jid)


def finish(j: Journey, jid: str) -> dict[str, Any]:
    j.write(j.job_dir(jid) / "delivery.md", filled("Delivery"), base=Path("/"))
    j.advance(jid)
    j.write(j.job_dir(jid) / "learnings.md", filled("Learnings"), base=Path("/"))
    return j.advance(jid)


def walk_content(j: Journey, jid: str, until: str) -> None:
    """Advance through content stages, writing each artifact, until the job stands at ``until``."""
    artifacts = {"understand": "understanding.md", "decide": "decision.md", "specify": "spec.md",
                 "explore": "impact.md", "build": "build.md", "learn": "learnings.md"}
    for _ in range(12):
        stage = j.stage(jid)
        if stage == until:
            return
        if stage == "preflight":
            j.cli("preflight", "--job", jid)
        elif stage in artifacts:
            j.write(j.job_dir(jid) / artifacts[stage], filled(stage.title()), base=Path("/"))
        j.advance(jid)
    raise AssertionError(f"job {jid} did not reach {until}")


def published_agent(j: Journey) -> str:
    """The whole new-agent journey, compact: a live internal assistant with release 1. Returns the job id."""
    j.setup_workspace()
    j.fill_context()
    j.probe()
    j.cli("n8n", "probe", "--instance", INSTANCE)
    jid = j.cli("job", "create", "--type", "new-agent", "--title", "Asistente de stock")["id"]
    walk_content(j, jid, "decide")
    j.cli("agent", "init", "--slug", SLUG, "--name", "Asistente de stock", "--archetype", "internal-assistant")
    walk_content(j, jid, "specify")
    write_new_agent_scenarios(j, status="active")
    walk_content(j, jid, "build")
    build_new_agent(j, jid)
    j.fetch(WF, "full")
    j.cli("export", "take", "--job", jid, "--as", "draft")
    walk_content(j, jid, "verify")
    run_exam(j, jid)
    gate = j.gate(jid)
    j.advance(jid)
    reviews(j, jid, gate["reviews_required"])
    j.write(j.agent_dir(SLUG) / "go-live.md", golive_text(), base=Path("/"))
    plan = deliver_with_approval(j, jid)["second"]
    publish_listed(j, jid, plan)
    finish(j, jid)
    return jid


def prompt_change(j: Journey, jid: str, text: str, agent_type: str | None = BUILDER, slug: str = SLUG,
                  wid: str = WF, agent_node: str = "Sales Agent") -> str:
    """The builder changes the system prompt: the file and the node, in one update. Returns the new version."""
    j.write(j.agent_dir(slug) / "prompts" / "system.md", text + "\n", base=Path("/"))
    nodes = j.n8n.nodes(wid)
    for item in nodes:
        if item["name"] == agent_node:
            item["parameters"]["options"]["systemMessage"] = text
    return j.update_workflow(wid, nodes, agent_type)


def take_draft(j: Journey, jid: str, wid: str = WF) -> dict[str, Any]:
    """The builder fetches the draft (full) and the live version, then the draft export is taken."""
    j.fetch(wid, "full")
    wf = j.n8n.workflows[wid]
    if wf["activeVersionId"] and wf["activeVersionId"] != wf["versionId"]:
        j.fetch_version(wid, wf["activeVersionId"])
    return j.cli("export", "take", "--job", jid, "--as", "draft")


def enhancement(j: Journey, text: str, title: str = "Respuestas más cortas") -> str:
    """A whole enhancement (standard weight) that changes the prompt and publishes the next release."""
    jid = j.cli("job", "create", "--type", "enhancement", "--title", title, "--agent", SLUG,
                "--estimated-risk", "yellow")["id"]
    walk_content(j, jid, "explore")
    j.fetch(WF, "full")
    j.cli("export", "take", "--job", jid, "--as", "start")
    walk_content(j, jid, "build")
    prompt_change(j, jid, text)
    take_draft(j, jid)
    walk_content(j, jid, "verify")
    run_exam(j, jid)
    gate = j.gate(jid)
    j.advance(jid)
    reviews(j, jid, gate["reviews_required"])
    plan = deliver_with_approval(j, jid)["second"]
    publish_listed(j, jid, plan)
    finish(j, jid)
    return jid


__all__ = ["FakeN8n", "Journey", "BUILDER", "TESTER", "PREFIX", "TEMPLATES", "assistant_workflow",
           "assistant_declarations", "outside_workflow", "outside_declarations", "context_text", "rule_text",
           "decision_text", "scenario_text", "filled", "design_text", "golive_text", "door_run", "run_entry", "node",
           "SLUG", "WF", "REPLY_UNKNOWN", "write_new_agent_scenarios", "set_status", "build_new_agent", "run_exam",
           "reviews", "deliver_with_approval", "publish_listed", "finish", "walk_content", "published_agent",
           "prompt_change", "take_draft", "enhancement"]
