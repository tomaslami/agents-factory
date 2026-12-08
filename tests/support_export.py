"""Helpers for the export, diff and risk tests: a synthetic agent graph, its declarations and captures.

Every value is invented. The graph of the ``main`` workflow::

    Webhook -> Verify signature -> Config: Tenant -> Config: Hours -> Agent
    Test Door -> Agent
    Agent -> Has order? [0] -> Is test?   [1] -> Is test?
    Is test? [0] -> Capture -> Format     [1] -> Send reply
    Model, search_catalog, create_order -> Agent (ai_* connections)
    one sticky note around the entry nodes

Nothing here writes outside the test's temporary folder.
"""

from __future__ import annotations

import copy
import datetime as _dt
from typing import Any

import support
from agentfactory import agents, jobs, releases
from agentfactory import export as exportmod
from agentfactory.util import utc_now

WF = "wfDemo001"
T0 = utc_now().replace(microsecond=0) - _dt.timedelta(minutes=50)
STICKY = "n8n-nodes-base.stickyNote"


def at(seconds: float) -> _dt.datetime:
    return T0 + _dt.timedelta(seconds=seconds)


def node(name: str, type_: str = "n8n-nodes-base.set", id_: str | None = None, position=(0, 0),
         parameters: dict[str, Any] | None = None, credentials: dict[str, Any] | None = None,
         type_version: float = 1, **extra: Any) -> dict[str, Any]:
    out = {"id": id_ or f"id-{name}", "name": name, "type": type_, "typeVersion": type_version,
           "position": list(position), "parameters": parameters or {}}
    if credentials:
        out["credentials"] = credentials
    out.update(extra)
    return out


def connections(*edges: tuple) -> dict[str, Any]:
    """Build n8n connections from ``(source, target)`` or ``(source, target, type, output)`` tuples."""
    out: dict[str, Any] = {}
    for edge in edges:
        source, target = edge[0], edge[1]
        ctype = edge[2] if len(edge) > 2 else "main"
        output = edge[3] if len(edge) > 3 else 0
        slots = out.setdefault(source, {}).setdefault(ctype, [])
        while len(slots) <= output:
            slots.append([])
        slots[output].append({"node": target, "type": ctype, "index": 0})
    return out


def base_nodes() -> list[dict[str, Any]]:
    return [
        node("Overview", STICKY, "n00", (-40, -60), {"content": "## Entry\nWhere messages come in.", "width": 700,
                                                       "height": 300}),
        node("Webhook", "n8n-nodes-base.webhook", "n01", (0, 0), {"path": "demo-in", "httpMethod": "POST"},
             webhookId="hook-0000"),
        node("Verify signature", "n8n-nodes-base.code", "n02", (200, 0), {"jsCode": "return items;"}),
        node("Config: Tenant", "n8n-nodes-base.set", "n03", (400, 0), {"value": "tenant-demo"}),
        node("Config: Hours", "n8n-nodes-base.set", "n04", (600, 0), {"hours": "9-18"}),
        node("Test Door", "@n8n/n8n-nodes-langchain.chatTrigger", "n05", (0, 300), {"public": False}),
        node("Agent", "@n8n/n8n-nodes-langchain.agent", "n06", (800, 0),
             {"options": {"systemMessage": "You are a demo assistant.", "maxIterations": 5}}),
        node("Model", "@n8n/n8n-nodes-langchain.lmChatOpenAi", "n07", (800, 200), {"model": "demo-model"},
             credentials={"openAiApi": {"id": "cred-0001", "name": "Demo key"}}),
        node("search_catalog", "@n8n/n8n-nodes-langchain.toolCode", "n08", (900, 200),
             {"toolDescription": "Searches the demo catalog by keyword and returns matching items."}),
        node("create_order", "n8n-nodes-base.httpRequestTool", "n09", (1000, 200),
             {"toolDescription": "Creates an order in the demo shop system.", "url": "https://shop.invalid/orders"}),
        node("Has order?", "n8n-nodes-base.if", "n10", (1000, 0), {"conditions": {"value": 1}}),
        node("Is test?", "n8n-nodes-base.if", "n11", (1200, 0), {"conditions": {"value": "test"}}),
        node("Capture", "n8n-nodes-base.set", "n12", (1400, -100), {"text": "={{ $json.reply }}"}),
        node("Format", "n8n-nodes-base.set", "n13", (1600, -100), {"mode": "raw"}),
        node("Send reply", "n8n-nodes-base.httpRequest", "n14", (1400, 100), {"url": "https://api.invalid/send"},
             credentials={"httpHeaderAuth": {"id": "cred-0002", "name": "Demo header"}}),
    ]


def base_connections() -> dict[str, Any]:
    return connections(
        ("Webhook", "Verify signature"), ("Verify signature", "Config: Tenant"), ("Config: Tenant", "Config: Hours"),
        ("Config: Hours", "Agent"), ("Test Door", "Agent"), ("Agent", "Has order?"),
        ("Has order?", "Is test?", "main", 0), ("Has order?", "Is test?", "main", 1),
        ("Is test?", "Capture", "main", 0), ("Is test?", "Send reply", "main", 1), ("Capture", "Format"),
        ("Model", "Agent", "ai_languageModel"), ("search_catalog", "Agent", "ai_tool"),
        ("create_order", "Agent", "ai_tool"),
    )


def base_settings() -> dict[str, Any]:
    return {"executionOrder": "v1", "errorWorkflow": "wfError01", "callerPolicy": "workflowsFromSameOwner",
            "executionTimeout": 120, "saveManualExecutions": True}


def workflow_response(version: str = "ver-002", active: str | None = None, nodes: list | None = None,
                      conns: dict | None = None, settings: dict | None = None, wf: str = WF,
                      name: str = "Demo chat", groups: list | None = None) -> dict[str, Any]:
    return {"workflow": {
        "id": wf, "name": name, "active": bool(active), "versionId": version, "activeVersionId": active,
        "settings": base_settings() if settings is None else settings,
        "nodes": base_nodes() if nodes is None else nodes,
        "connections": base_connections() if conns is None else conns,
        "nodeGroups": groups or [],
    }, "triggerInfo": "Invented trigger description."}


def execution_response(version: str, active: str | None = None, wf: str = WF) -> dict[str, Any]:
    return {"workflow": {"id": wf, "name": "Demo chat", "versionId": version, "activeVersionId": active,
                         "settings": base_settings()}}


def version_response(version: str, nodes: list | None = None, conns: dict | None = None, wf: str = WF
                     ) -> dict[str, Any]:
    return {"success": True, "versionId": version, "workflowId": wf, "name": "Published version",
            "nodes": base_nodes() if nodes is None else nodes,
            "connections": base_connections() if conns is None else conns, "nodeGroups": []}


def declarations(agent: dict[str, Any]) -> dict[str, Any]:
    """The synthetic agent's declarations (written into its ``agent.json``)."""
    agent["ai"] = {
        "agent_nodes": ["Agent"], "model_nodes": ["Model"], "memory_node": None,
        "prompts": [{"file": "prompts/system.md", "workflow": "main", "node": "Agent",
                     "parameter": "/options/systemMessage", "static": True}],
        "tools": [
            {"name": "search_catalog", "workflow": "main", "node": "search_catalog", "effect": "read",
             "file": "prompts/tools/search_catalog.md", "parameter": "/toolDescription", "approval": None},
            {"name": "create_order", "workflow": "main", "node": "create_order", "effect": "external",
             "file": "prompts/tools/create_order.md", "parameter": "/toolDescription", "approval": None},
        ],
        "controls": {"max_iterations": {"workflow": "main", "node": "Agent", "parameter": "/options/maxIterations"}},
    }
    agent["entry"] = {"verify": {"workflow": "main", "node": "Verify signature"}, "dedup": None,
                      "tenant": {"workflow": "main", "node": "Config: Tenant", "parameter": "/value"}}
    agent["test_door"] = {"workflow": "main", "trigger_node": "Test Door", "input": "chat",
                          "capture_node": "Capture", "reply_field": "text",
                          "gates": [{"node": "Is test?", "test_output": 0}], "live_only_nodes": ["Send reply"],
                          "tenant": "test", "protection": "Chat trigger that is not public"}
    return agent


def make_export(as_: str = "draft", version: str = "ver-002", active: str | None = None, nodes: list | None = None,
                conns: dict | None = None, settings: dict | None = None, key: str = "main") -> dict[str, Any]:
    """An export dict built from a synthetic full capture document (no file)."""
    doc = {"tool": "get_workflow_details", "at": support.iso(T0), "input": {"workflowId": WF},
           "response": workflow_response(version, active, nodes, conns, settings), "ok": True}
    return exportmod.build_export(doc, key, as_)


def find(nodes: list[dict[str, Any]], name: str) -> dict[str, Any]:
    return next(n for n in nodes if n["name"] == name)


class ExportCase(support.WorkspaceTestCase):
    """A workspace with one client, agent ``sales`` (customer-chat, declarations above) and one job."""

    work_type = "enhancement"
    weight = "standard"

    def setUp(self) -> None:
        super().setUp()
        self.tw = self.make_workspace()
        self.client = self.tw.add_client()
        self.tw.add_agent(self.client, "sales")
        self.tw.bind_workflow(self.client, "sales", "main", WF)
        data = declarations(agents.load_agent(self.client.dir, "sales"))
        agents.save_agent(self.client.dir, "sales", data)
        self.agent_dir = self.client.agent_dir("sales")
        self.prepare()
        self.flows = support.load_flows()
        self.store = jobs.JobStore(self.client, self.flows)
        self.job = jobs.create(self.store, self.work_type, "Change demo hours", agent="sales", weight=self.weight)
        self.job_dir = self.store.job_dir(self.job["id"])

    def prepare(self) -> None:
        """Hook for subclasses: change the client before the job (and its file baseline) is created."""

    # -- captures ------------------------------------------------------------

    def full(self, response: dict[str, Any] | None = None, when: float = 0, **kwargs: Any):
        return self.tw.capture("get_workflow_details", {"workflowId": WF, "detailLevel": "full"},
                               response or workflow_response(**kwargs), at=at(when))

    def light(self, version: str, when: float, active: str | None = None):
        return self.tw.capture("get_workflow_details", {"workflowId": WF, "detailLevel": "execution"},
                               execution_response(version, active), at=at(when))

    def version(self, version: str, when: float, **kwargs: Any):
        return self.tw.capture("get_workflow_version", {"workflowId": WF, "versionId": version},
                               version_response(version, **kwargs), at=at(when))

    # -- releases ------------------------------------------------------------

    def release(self, export: dict[str, Any] | None = None, kind: str = "release",
                agent_json: dict[str, Any] | None = None) -> dict[str, Any]:
        export = export or make_export(version="ver-001", active="ver-001")
        n = releases.next_number(self.agent_dir)
        agent_json = agent_json or agents.load_agent(self.client.dir, "sales")
        snapshot = releases.write_snapshot(self.agent_dir, n, {"main": export}, agent_json)
        return releases.append_release(self.agent_dir, {
            "job": "20261201-001-demo", "kind": kind, "snapshot": snapshot,
            "workflows": {"main": {"id": WF, "version_id": export["version_id"], "sha256": export["sha256"],
                                   "settings_sha256": export["settings_sha256"]}}})

    def reload_job(self) -> dict[str, Any]:
        return self.store.load(self.job["id"])

    def write_draft(self, export: dict[str, Any]) -> None:
        support.write_json(exportmod.export_path(self.job_dir, "main", "draft"), export)


def mutated(fn) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Base nodes and connections after ``fn(nodes, conns)``."""
    nodes, conns = base_nodes(), base_connections()
    fn(nodes, conns)
    return nodes, conns


__all__ = ["WF", "T0", "at", "node", "connections", "base_nodes", "base_connections", "base_settings",
           "workflow_response", "execution_response", "version_response", "declarations", "make_export", "find",
           "ExportCase", "mutated", "copy"]
