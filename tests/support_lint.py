"""Helpers for the structure-check, prompt and debt tests: a synthetic export builder.

``good_export()`` is a customer-facing AI agent workflow that passes every
structure rule; tests mutate a copy per case. ``LintFixture`` sets up a
throwaway workspace with a client, an agent whose ``agent.json`` declares that
workflow truthfully, its prompt files and active base scenarios, and can write
the export files of a job (``raw/export-<key>-<as>.json``, SPEC 7.3).

Everything is invented. Nothing here writes outside the test's temporary folder.
"""

from __future__ import annotations

import copy
from typing import Any

import support
from agentfactory import agents, jobs
from agentfactory.util import atomic_write_json, atomic_write_text, content_hash

SYSTEM_PROMPT = ("You are the sales assistant of an invented shop.\n"
                 "Answer only from the catalog tool. Never promise prices that the tool did not return.\n"
                 "When the customer asks for a person, hand the conversation over.")
TOOL_DESCRIPTION = ("Search the invented catalog by product name and return price and stock "
                    "for at most five matching products.")
TENANT = "demo-tenant-main"
OVERVIEW = " ".join(["This workflow answers customers of the invented shop through a webhook channel."] * 10)
STICKY = "n8n-nodes-base.stickyNote"


def _node(name: str, type_: str, x: int, y: int = 0, **extra: Any) -> dict[str, Any]:
    node = {"id": "id-" + content_hash(name)[:12], "name": name, "type": type_, "typeVersion": 1,
            "position": [x, y], "parameters": extra.pop("parameters", {})}
    node.update(extra)
    return node


def _main(*targets: list[str]) -> dict[str, Any]:
    return {"main": [[{"node": t, "type": "main", "index": 0} for t in row] for row in targets]}


def _ai(kind: str, target: str) -> dict[str, Any]:
    return {kind: [[{"node": target, "type": kind, "index": 0}]]}


def good_nodes() -> list[dict[str, Any]]:
    return [
        _node("Overview", STICKY, -400, -300, parameters={"content": OVERVIEW}),
        _node("Section: Intake", STICKY, -400, 300, parameters={"content": "Intake and checks."}),
        _node("WhatsApp Webhook", "n8n-nodes-base.webhook", 0, 0, webhookId="hook-0001",
              parameters={"path": "demo-inbound", "httpMethod": "POST"}),
        _node("Test Door", "@n8n/n8n-nodes-langchain.chatTrigger", 0, 400, webhookId="door-0001",
              parameters={"public": False}),
        _node("Verify Signature", "n8n-nodes-base.code", 200, 0, parameters={"jsCode": "return $input.all();"}),
        _node("Already Processed?", "n8n-nodes-base.if", 400, 0, parameters={"conditions": {}}),
        _node("Test: Prepare Input", "n8n-nodes-base.set", 200, 400,
              parameters={"assignments": {"assignments": [{"name": "tenant", "value": "test"}]}}),
        _node("Config: Client", "n8n-nodes-base.set", 600, 0,
              parameters={"assignments": {"assignments": [{"name": "tenant", "value": TENANT}]}}),
        _node("Sales Agent", "@n8n/n8n-nodes-langchain.agent", 800, 0, onError="continueErrorOutput",
              parameters={"options": {"systemMessage": SYSTEM_PROMPT, "maxIterations": 8}}),
        _node("Chat Model", "@n8n/n8n-nodes-langchain.lmChatOpenAi", 700, 300,
              credentials={"openAiApi": {"id": "cred-demo-1", "name": "Demo model"}}),
        _node("Chat Memory", "@n8n/n8n-nodes-langchain.memoryPostgresChat", 850, 300,
              parameters={"sessionKey": "={{ $json.user }}"},
              credentials={"postgres": {"id": "cred-demo-2", "name": "Demo db"}}),
        _node("find_products", "@n8n/n8n-nodes-langchain.toolHttpRequest", 1000, 300,
              parameters={"toolDescription": TOOL_DESCRIPTION, "url": "https://catalog.example.invalid/search"}),
        _node("Error Reply", "n8n-nodes-base.set", 1000, 150,
              parameters={"assignments": {"assignments": [{"name": "text", "value": "Sorry, try again later."}]}}),
        _node("Is Test?", "n8n-nodes-base.if", 1200, 0, parameters={"conditions": {}}),
        _node("Test: Capture Outbound", "n8n-nodes-base.noOp", 1400, -100),
        _node("Meta: Send Text", "n8n-nodes-base.httpRequest", 1400, 100, retryOnFail=True,
              parameters={"url": "https://graph.example.invalid/messages", "method": "POST"},
              credentials={"httpHeaderAuth": {"id": "cred-demo-3", "name": "Demo channel"}}),
    ]


def good_connections() -> dict[str, Any]:
    return {
        "WhatsApp Webhook": _main(["Verify Signature"]),
        "Verify Signature": _main(["Already Processed?"]),
        "Already Processed?": _main(["Config: Client"], []),
        "Test Door": _main(["Test: Prepare Input"]),
        "Test: Prepare Input": _main(["Config: Client"]),
        "Config: Client": _main(["Sales Agent"]),
        "Sales Agent": _main(["Is Test?"], ["Error Reply"]),
        "Error Reply": _main(["Is Test?"]),
        "Is Test?": _main(["Test: Capture Outbound"], ["Meta: Send Text"]),
        "Chat Model": _ai("ai_languageModel", "Sales Agent"),
        "Chat Memory": _ai("ai_memory", "Sales Agent"),
        "find_products": _ai("ai_tool", "Sales Agent"),
    }


def good_settings() -> dict[str, Any]:
    return {"executionOrder": "v1", "errorWorkflow": "wfDemoErr", "callerPolicy": "workflowsFromSameOwner",
            "saveManualExecutions": True, "executionTimeout": 120}


def make_export(nodes: list[dict[str, Any]], connections: dict[str, Any], settings: dict[str, Any] | None = None,
                key: str = "main", workflow_id: str = "wfDemo001", as_: str = "draft",
                version_id: str = "ver-002", node_groups: list[Any] | None = None) -> dict[str, Any]:
    groups = node_groups or []
    content = {"nodes": sorted(nodes, key=lambda n: n["id"]), "connections": connections, "node_groups": groups}
    return {"v": 1, "workflow_id": workflow_id, "key": key, "name": f"Demo {key}", "as": as_,
            "version_id": version_id, "active_version_id": None, "nodes": nodes, "connections": connections,
            "node_groups": groups, "settings": settings if settings is not None else {},
            "sha256": content_hash(content), "settings_sha256": content_hash(settings or {}),
            "captured_at": "2026-12-08T10:00:00Z", "capture": ".agentfactory/captures/20261208/invented.json"}


def good_export(**kwargs: Any) -> dict[str, Any]:
    return make_export(good_nodes(), good_connections(), good_settings(), **kwargs)


def small_export(key: str = "errors", workflow_id: str = "wfDemoErr", settings: dict[str, Any] | None = None,
                 **kwargs: Any) -> dict[str, Any]:
    """A two-node workflow with no agent and no webhook (an error workflow or a sub-workflow)."""
    nodes = [_node("Overview", STICKY, -200, -200, parameters={"content": OVERVIEW}),
             _node("On Failure", "n8n-nodes-base.errorTrigger", 0, 0),
             _node("Alert Owner", "n8n-nodes-base.noOp", 200, 0)]
    return make_export(nodes, {"On Failure": _main(["Alert Owner"])},
                       settings if settings is not None else {"callerPolicy": "workflowsFromSameOwner",
                                                              "executionTimeout": 60}, key=key,
                       workflow_id=workflow_id, **kwargs)


# -- mutation helpers ------------------------------------------------------


def node(export: dict[str, Any], name: str) -> dict[str, Any]:
    for item in export["nodes"]:
        if item["name"] == name:
            return item
    raise KeyError(name)


def remove_node(export: dict[str, Any], name: str) -> None:
    export["nodes"] = [n for n in export["nodes"] if n["name"] != name]
    export["connections"].pop(name, None)
    for by_kind in export["connections"].values():
        for outputs in by_kind.values():
            for row in outputs:
                row[:] = [t for t in row if t["node"] != name]


def rename_node(export: dict[str, Any], old: str, new: str) -> None:
    node(export, old)["name"] = new
    if old in export["connections"]:
        export["connections"][new] = export["connections"].pop(old)
    for by_kind in export["connections"].values():
        for outputs in by_kind.values():
            for row in outputs:
                for target in row:
                    if target["node"] == old:
                        target["node"] = new


def connect(export: dict[str, Any], source: str, target: str, kind: str = "main", output: int = 0) -> None:
    outputs = export["connections"].setdefault(source, {}).setdefault(kind, [])
    while len(outputs) <= output:
        outputs.append([])
    outputs[output].append({"node": target, "type": kind, "index": 0})


def add_node(export: dict[str, Any], name: str, type_: str, x: int, y: int = 0, **extra: Any) -> dict[str, Any]:
    item = _node(name, type_, x, y, **extra)
    export["nodes"].append(item)
    return item


# -- agent declarations ----------------------------------------------------


def good_declarations() -> dict[str, Any]:
    return {
        "customer_facing": True,
        "ai": {
            "agent_nodes": ["Sales Agent"], "model_nodes": ["Chat Model"], "memory_node": "Chat Memory",
            "prompts": [{"file": "prompts/system.md", "workflow": "main", "node": "Sales Agent",
                         "parameter": "/options/systemMessage", "static": True}],
            "tools": [{"name": "find_products", "workflow": "main", "node": "find_products", "effect": "read",
                       "file": "prompts/tools/find_products.md", "parameter": "/toolDescription", "approval": None}],
            "controls": {"max_iterations": {"workflow": "main", "node": "Sales Agent",
                                            "parameter": "/options/maxIterations"}},
        },
        "entry": {
            "verify": {"workflow": "main", "node": "Verify Signature"},
            "dedup": {"workflow": "main", "node": "Already Processed?"},
            "tenant": {"workflow": "main", "node": "Config: Client", "parameter": "/assignments/assignments/0/value"},
        },
        "test_door": {
            "workflow": "main", "trigger_node": "Test Door", "input": "chat", "capture_node": "Test: Capture Outbound",
            "reply_field": "text", "gates": [{"node": "Is Test?", "test_output": 0}],
            "live_only_nodes": ["Meta: Send Text"], "tenant": "test",
            "protection": "Chat trigger that is not public: no address outside n8n",
        },
    }


class LintFixture:
    """A workspace with client ``demo-shop`` and agent ``sales`` declared to match :func:`good_export`."""

    def __init__(self, test: support.WorkspaceTestCase, archetype: str = "customer-chat") -> None:
        self.tw = test.make_workspace()
        self.client = self.tw.add_client()
        self.slug = "sales"
        self.tw.add_agent(self.client, self.slug, archetype=archetype)
        self.tw.bind_workflow(self.client, self.slug, key="main", workflow_id="wfDemo001")
        self.agent_dir = self.client.agent_dir(self.slug)
        self.update_agent(**good_declarations())
        atomic_write_text(self.agent_dir / "prompts" / "system.md", SYSTEM_PROMPT + "\n")
        atomic_write_text(self.agent_dir / "prompts" / "tools" / "find_products.md", TOOL_DESCRIPTION + "\n")
        self.activate_base_scenarios()
        self.flows = support.load_flows()
        self.store = jobs.JobStore(self.client, self.flows)

    def agent(self) -> dict[str, Any]:
        return agents.load_agent(self.client.dir, self.slug)

    def update_agent(self, **fields: Any) -> dict[str, Any]:
        data = self.agent()
        data.update(copy.deepcopy(fields))
        agents.save_agent(self.client.dir, self.slug, data)
        return data

    def edit_agent(self, fn) -> dict[str, Any]:
        data = self.agent()
        fn(data)
        agents.save_agent(self.client.dir, self.slug, data)
        return data

    def add_workflow(self, key: str, role: str, workflow_id: str) -> None:
        self.tw.bind_workflow(self.client, self.slug, key=key, workflow_id=workflow_id, role=role)

    def activate_base_scenarios(self, status: str = "active") -> None:
        for path in sorted((self.agent_dir / "tests").glob("SC-*.md")):
            if path.name.startswith("SC-000-"):
                continue
            text = path.read_text(encoding="utf-8")
            text = text.replace("status: draft", f"status: {status}").replace("status: active", f"status: {status}")
            atomic_write_text(path, text)

    def new_job(self, work_type: str = "bugfix", weight: str | None = "fast") -> dict[str, Any]:
        return jobs.create(self.store, work_type, "Invented request", agent=self.slug, weight=weight)

    def write_export(self, job: dict[str, Any], export: dict[str, Any], as_: str = "draft") -> None:
        path = self.store.job_dir(job["id"]) / "raw" / f"export-{export['key']}-{as_}.json"
        atomic_write_json(path, export)


def fake_bearer() -> str:
    """An obviously fake token that the bearer pattern matches (built by concatenation)."""
    return "Bear" + "er " + "FAKE" + "fake" * 6


__all__ = ["SYSTEM_PROMPT", "TOOL_DESCRIPTION", "TENANT", "good_export", "small_export", "make_export", "node",
           "remove_node", "rename_node", "connect", "add_node", "good_declarations", "LintFixture", "fake_bearer"]
