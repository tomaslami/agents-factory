"""Agents of a client: ``agents/<agent>/agent.json`` (SPEC section 5.7).

API: :func:`agent_dir`, :func:`load_agent`, :func:`validate_agent`,
:func:`save_agent`, :func:`resolve_pointer`, :func:`workflow_by_key`,
:func:`workflow_keys`, :func:`managed_workflows`, :func:`unreadable_agents`, :func:`base_ids`,
:func:`init_agent`, :func:`bind_workflow`, :func:`load_debt`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .errors import AFError, Refused, UsageError
from .util import SLUG_RE, atomic_write_json, atomic_write_text, posix, read_json

ARCHETYPES = ("customer-chat", "internal-assistant", "ai-automation", "other")
STATUSES = ("draft", "ready", "live", "retired")
ROLES = ("main", "sub", "error", "utility")
EFFECTS = ("read", "write", "external", "irreversible")
INPUTS = ("chat", "webhook", "form")
KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
AGENT_FILE = "agent.json"


def agent_dir(client_dir: Path, slug: str) -> Path:
    return Path(client_dir) / "agents" / slug


def load_agent(client_dir: Path, slug: str) -> dict[str, Any]:
    """Read ``agent.json`` (exit 1 when missing or not JSON; no semantic validation)."""
    if not slug or not SLUG_RE.match(slug):
        raise UsageError(f"Invalid agent slug {slug!r}.")
    path = agent_dir(client_dir, slug) / AGENT_FILE
    try:
        data = read_json(path)
    except FileNotFoundError as exc:
        raise UsageError(f"No agent {slug!r} in client {Path(client_dir).name}.",
                         fix="Run `agentfactory agent init` first, or check the slug.") from exc
    except json.JSONDecodeError as exc:
        raise AFError(f"agent.json of {slug} is not valid JSON ({exc.msg}, line {exc.lineno}).") from exc
    if not isinstance(data, dict):
        raise AFError(f"agent.json of {slug} must be a JSON object.")
    return data


def save_agent(client_dir: Path, slug: str, agent: dict[str, Any]) -> None:
    atomic_write_json(agent_dir(client_dir, slug) / AGENT_FILE, agent)


def workflow_keys(agent: dict[str, Any]) -> list[str]:
    return [w.get("key") for w in agent.get("workflows") or [] if isinstance(w, dict) and w.get("key")]


def workflow_by_key(agent: dict[str, Any], key: str) -> dict[str, Any] | None:
    for workflow in agent.get("workflows") or []:
        if isinstance(workflow, dict) and workflow.get("key") == key:
            return workflow
    return None


# ---------------------------------------------------------------------------
# JSON Pointer (RFC 6901)


def resolve_pointer(document: Any, pointer: str) -> tuple[bool, Any]:
    """``(found, value)`` for a JSON Pointer such as ``/options/systemMessage``.

    ``""`` is the whole document. ``~1`` is ``/`` and ``~0`` is ``~``. List
    indexes are decimal without leading zeros.
    """
    if not isinstance(pointer, str):
        return False, None
    if pointer == "":
        return True, document
    if not pointer.startswith("/"):
        return False, None
    current = document
    for raw in pointer[1:].split("/"):
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict):
            if token not in current:
                return False, None
            current = current[token]
        elif isinstance(current, list):
            if not token.isdigit() or (len(token) > 1 and token.startswith("0")):
                return False, None
            index = int(token)
            if index >= len(current):
                return False, None
            current = current[index]
        else:
            return False, None
    return True, current


# ---------------------------------------------------------------------------
# Validation


def _is_ref(value: Any, keys: list[str], where: str, problems: list[str], need_parameter: bool = False) -> None:
    if not isinstance(value, dict):
        problems.append(f"{where} must be an object")
        return
    if value.get("workflow") not in keys:
        problems.append(f"{where}.workflow must name a key of workflows[]")
    if not isinstance(value.get("node"), str) or not value.get("node"):
        problems.append(f"{where}.node must be a node name")
    if need_parameter and not (isinstance(value.get("parameter"), str) and value["parameter"].startswith("/")):
        problems.append(f"{where}.parameter must be a JSON Pointer starting with /")


def validate_agent(agent: Any, slug: str | None = None) -> list[str]:
    """Problems with an ``agent.json`` (empty list when valid).

    Neutral template defaults are valid: empty strings and lists, ``ai: null``,
    ``ai.controls: {}``, null ``entry`` keys and a null ``test_door``.
    """
    p: list[str] = []
    if not isinstance(agent, dict):
        return ["agent.json must be a JSON object"]
    if agent.get("schema_version") != 1:
        p.append("schema_version must be 1")
    if slug is not None and agent.get("slug") != slug:
        p.append(f"slug must be {slug!r} (the folder name)")
    if not isinstance(agent.get("name"), str):
        p.append("name must be a string")
    if agent.get("archetype") not in ARCHETYPES:
        p.append("archetype must be one of " + ", ".join(ARCHETYPES))
    for key in ("customer_facing", "adopted"):
        if not isinstance(agent.get(key), bool):
            p.append(f"{key} must be true or false")
    if agent.get("status") not in STATUSES:
        p.append("status must be one of " + ", ".join(STATUSES))
    for key in ("channels", "credentials_required"):
        value = agent.get(key)
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            p.append(f"{key} must be a list of strings")
    workflows = agent.get("workflows")
    keys: list[str] = []
    if not isinstance(workflows, list):
        p.append("workflows must be a list")
    else:
        ids: list[str] = []
        for index, wf in enumerate(workflows):
            where = f"workflows[{index}]"
            if not isinstance(wf, dict):
                p.append(f"{where} must be an object")
                continue
            key = wf.get("key")
            if not isinstance(key, str) or not KEY_RE.match(key):
                p.append(f"{where}.key must be lowercase letters, digits, - or _")
            elif key in keys:
                p.append(f"{where}.key {key!r} is repeated")
            else:
                keys.append(key)
            if wf.get("role") not in ROLES:
                p.append(f"{where}.role must be one of " + ", ".join(ROLES))
            if not isinstance(wf.get("id"), str) or not wf.get("id"):
                p.append(f"{where}.id must be a workflow id")
            elif wf["id"] in ids:
                p.append(f"{where}.id {wf['id']!r} is repeated")
            else:
                ids.append(wf["id"])
            for field in ("published_version", "published_at"):
                if wf.get(field) is not None and not isinstance(wf.get(field), str):
                    p.append(f"{where}.{field} must be a string or null")
    ai = agent.get("ai")
    if ai is not None:
        if not isinstance(ai, dict):
            p.append("ai must be an object or null")
        else:
            for key in ("agent_nodes", "model_nodes"):
                value = ai.get(key, [])
                if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                    p.append(f"ai.{key} must be a list of node names")
            if ai.get("memory_node") is not None and not isinstance(ai.get("memory_node"), str):
                p.append("ai.memory_node must be a node name or null")
            for index, prompt in enumerate(ai.get("prompts") or []):
                where = f"ai.prompts[{index}]"
                _is_ref(prompt, keys, where, p, need_parameter=True)
                if isinstance(prompt, dict):
                    if not isinstance(prompt.get("file"), str) or not prompt.get("file"):
                        p.append(f"{where}.file must be a path under the agent folder")
                    if not isinstance(prompt.get("static"), bool):
                        p.append(f"{where}.static must be true or false")
                    elif prompt["static"] is False and not prompt.get("decision"):
                        p.append(f"{where}: a dynamic prompt (static: false) needs a decision id")
            names: list[str] = []
            for index, tool in enumerate(ai.get("tools") or []):
                where = f"ai.tools[{index}]"
                _is_ref(tool, keys, where, p, need_parameter=True)
                if not isinstance(tool, dict):
                    continue
                if not isinstance(tool.get("name"), str) or not tool.get("name"):
                    p.append(f"{where}.name must be the tool name")
                elif tool["name"] in names:
                    p.append(f"{where}.name {tool['name']!r} is repeated")
                else:
                    names.append(tool["name"])
                if tool.get("effect") not in EFFECTS:
                    p.append(f"{where}.effect must be one of " + ", ".join(EFFECTS))
                approval = tool.get("approval")
                if approval is not None:
                    kind = approval.get("kind") if isinstance(approval, dict) else None
                    if kind == "human-review":
                        if not approval.get("node"):
                            p.append(f"{where}.approval human-review needs a node")
                    elif kind == "waived":
                        if not approval.get("decision"):
                            p.append(f"{where}.approval waived needs a decision")
                    else:
                        p.append(f"{where}.approval must be null, human-review or waived")
            controls = ai.get("controls", {})
            if not isinstance(controls, dict):
                p.append("ai.controls must be an object")
            else:
                for name, ref in controls.items():
                    _is_ref(ref, keys, f"ai.controls.{name}", p, need_parameter=True)
    entry = agent.get("entry")
    if entry is not None:
        if not isinstance(entry, dict):
            p.append("entry must be an object")
        else:
            for name in ("verify", "dedup", "tenant"):
                value = entry.get(name)
                if value is None:
                    continue
                if name == "verify" and isinstance(value, dict) and value.get("native") is True:
                    if not value.get("reason"):
                        p.append("entry.verify native needs a reason")
                    continue
                _is_ref(value, keys, f"entry.{name}", p, need_parameter=(name == "tenant"))
    door = agent.get("test_door")
    if door is not None:
        if not isinstance(door, dict):
            p.append("test_door must be an object or null")
        else:
            if door.get("workflow") not in keys:
                p.append("test_door.workflow must name a key of workflows[]")
            for field in ("trigger_node", "capture_node", "reply_field", "tenant", "protection"):
                if not isinstance(door.get(field), str) or not door.get(field):
                    p.append(f"test_door.{field} must be a non-empty string")
            if door.get("input") not in INPUTS:
                p.append("test_door.input must be one of " + ", ".join(INPUTS))
            for index, gate in enumerate(door.get("gates") or []):
                if not isinstance(gate, dict) or not gate.get("node") or not isinstance(gate.get("test_output"), int):
                    p.append(f"test_door.gates[{index}] needs node and an integer test_output")
            live = door.get("live_only_nodes", [])
            if not isinstance(live, list) or not all(isinstance(v, str) for v in live):
                p.append("test_door.live_only_nodes must be a list of node names")
    return p


# ---------------------------------------------------------------------------
# Workspace-wide lookups


def managed_workflows(ws: Any) -> dict[str, dict[str, Any]]:
    """Every workflow id listed in some ``agent.json`` of the workspace.

    ``{workflow_id: {"client", "agent", "key", "role"}}``. Unreadable agent files
    are skipped.
    """
    out: dict[str, dict[str, Any]] = {}
    for client in ws.client_slugs():
        agents_root = ws.clients_dir / client / "agents"
        if not agents_root.is_dir():
            continue
        for folder in sorted(agents_root.iterdir()):
            try:
                agent = read_json(folder / AGENT_FILE)
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(agent, dict):
                continue
            for wf in agent.get("workflows") or []:
                if isinstance(wf, dict) and wf.get("id"):
                    out[str(wf["id"])] = {"client": client, "agent": folder.name, "key": wf.get("key"),
                                          "role": wf.get("role")}
    return out


def unreadable_agents(ws: Any) -> list[str]:
    """Agent files of the workspace that exist and cannot be read as a JSON object.

    Paths relative to the workspace. :func:`managed_workflows` skips those files,
    so a caller that must not miss a managed workflow (the guard hook) asks here
    whether its answer can be trusted.
    """
    out: list[str] = []
    for client in ws.client_slugs():
        agents_root = ws.clients_dir / client / "agents"
        if not agents_root.is_dir():
            continue
        for folder in sorted(agents_root.iterdir()):
            path = folder / AGENT_FILE
            if not path.is_file():
                continue
            try:
                agent = read_json(path)
            except (OSError, json.JSONDecodeError):
                agent = None
            if not isinstance(agent, dict):
                out.append(posix(path.relative_to(ws.root)))
    return out


def base_ids(templates: Path, archetype: str) -> list[str] | None:
    """Base scenario ids of an archetype from ``templates/agent/<archetype>/base.json`` (None if absent)."""
    path = Path(templates) / "agent" / archetype / "base.json"
    try:
        data = read_json(path)
    except (OSError, json.JSONDecodeError):
        return None
    base = data.get("base") if isinstance(data, dict) else None
    return [b for b in base if isinstance(b, str)] if isinstance(base, list) else None


def load_debt(client_dir: Path, slug: str) -> dict[str, Any]:
    path = agent_dir(client_dir, slug) / "debt.json"
    try:
        data = read_json(path)
    except (OSError, json.JSONDecodeError):
        return {"schema_version": 1, "findings": []}
    return data if isinstance(data, dict) else {"schema_version": 1, "findings": []}


# ---------------------------------------------------------------------------
# Commands: init and bind


def init_agent(client: Any, slug: str, name: str, archetype: str, templates: Path) -> dict[str, Any]:
    """``agent init``: copy ``templates/agent/<archetype>/`` (without base.json) and fill identity."""
    from .workspace import copy_tree, require_template, stamp_last_reviewed

    if not slug or not SLUG_RE.match(slug):
        raise UsageError(f"Invalid agent slug {slug!r}: use lowercase letters, digits and dashes.")
    if archetype not in ARCHETYPES:
        raise UsageError(f"Unknown archetype {archetype!r}.", fix="Use one of: " + ", ".join(ARCHETYPES) + ".")
    name = " ".join((name or "").split())
    if not name:
        raise UsageError("An agent needs a name.", fix='Pass --name "...".')
    folder = agent_dir(client.dir, slug)
    if folder.exists() and any(folder.iterdir()):
        raise Refused(f"Agent {slug!r} already exists in client {client.slug}.", fix="Choose another --slug.")
    source = require_template(templates, "agent", archetype)
    folder.mkdir(parents=True, exist_ok=True)
    created, kept = copy_tree(source, folder, skip=("base.json",))
    try:
        agent = read_json(folder / AGENT_FILE)
    except (OSError, json.JSONDecodeError) as exc:
        raise AFError(f"templates/agent/{archetype}/agent.json is missing or invalid: {exc}") from exc
    agent["slug"] = slug
    agent["name"] = name
    agent["archetype"] = archetype
    save_agent(client.dir, slug, agent)
    for extra in ("prompts/tools", "data/migrations", "tests/fixtures", "snapshots"):
        (folder / extra).mkdir(parents=True, exist_ok=True)
    if not (folder / "debt.json").exists():
        atomic_write_json(folder / "debt.json", {"schema_version": 1, "findings": []})
        created.append("debt.json")
    if not (folder / "releases.jsonl").exists():
        atomic_write_text(folder / "releases.jsonl", "")
        created.append("releases.jsonl")
    stamped = stamp_last_reviewed(folder, created)
    problems = validate_agent(agent, slug)
    return {"ok": True, "client": client.slug, "agent": slug, "archetype": archetype, "path": posix(folder),
            "created": sorted(created), "kept": kept, "last_reviewed_set": stamped, "problems": problems}


def bind_workflow(client: Any, slug: str, key: str, role: str, workflow_id: str) -> dict[str, Any]:
    """``agent bind``: record a workflow in ``agent.json``.

    Refused (exit 2) unless a successful capture from the client's instance shows
    that the workflow exists, and when another agent already manages it.
    """
    from . import captures

    if not key or not KEY_RE.match(key):
        raise UsageError(f"Invalid workflow key {key!r}: lowercase letters, digits, - or _.")
    if role not in ROLES:
        raise UsageError(f"Unknown role {role!r}.", fix="Use one of: " + ", ".join(ROLES) + ".")
    workflow_id = str(workflow_id or "").strip()
    if not workflow_id:
        raise UsageError("--workflow-id is required.")
    agent = load_agent(client.dir, slug)
    ws = client.ws
    instance = client.instance_label

    def shows(ref: captures.CaptureRef) -> bool:
        cap_instance = ref.data.get("instance")
        if instance and cap_instance and cap_instance != instance:
            return False
        return captures.workflow_exists_in(ref, workflow_id)

    evidence = None
    for tool in ("get_workflow_details", "get_workflow_version", "create_workflow_from_code", "search_workflows"):
        # A create call names no workflowId in its input (n8n assigns it), so its capture is not keyed by it.
        key_filter = workflow_id if tool not in ("search_workflows", "create_workflow_from_code") else None
        evidence = captures.newest(ws, tool=tool, key=key_filter, where=shows)
        if evidence is not None:
            break
    if evidence is None:
        raise Refused(f"No capture shows that workflow {workflow_id} exists.",
                      fix=f"Fetch it through the connector first (get_workflow_details with workflowId {workflow_id}), then bind again.")
    owner = managed_workflows(ws).get(workflow_id)
    if owner and not (owner["client"] == client.slug and owner["agent"] == slug):
        raise Refused(f"Workflow {workflow_id} is already managed by agent {owner['agent']} of client {owner['client']}.",
                      fix="A workflow belongs to one agent only.")
    workflows = agent.setdefault("workflows", [])
    if not isinstance(workflows, list):
        raise AFError("agent.json workflows must be a list.")
    existing = workflow_by_key(agent, key)
    if existing is not None and existing.get("id") not in (None, "", workflow_id):
        raise Refused(f"Key {key!r} is already bound to workflow {existing.get('id')}.",
                      fix="Choose another --key for this workflow.")
    for wf in workflows:
        if isinstance(wf, dict) and wf.get("id") == workflow_id and wf.get("key") != key:
            raise Refused(f"Workflow {workflow_id} is already bound under key {wf.get('key')!r}.")
    if existing is None:
        workflows.append({"key": key, "role": role, "id": workflow_id, "published_version": None, "published_at": None})
    else:
        existing["role"] = role
        existing["id"] = workflow_id
        existing.setdefault("published_version", None)
        existing.setdefault("published_at", None)
    save_agent(client.dir, slug, agent)
    return {"ok": True, "agent": slug, "key": key, "role": role, "workflow_id": workflow_id,
            "evidence": evidence.rel, "workflows": agent["workflows"]}


def register(sub: Any, common: Any) -> None:
    from .runtime import group, leaf

    g = group(sub, "agent", "Agents of a client.", common)
    p = leaf(g, "init", "Create the agent folder from templates/agent/<archetype>/.", common)
    p.add_argument("--slug", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--archetype", required=True, choices=ARCHETYPES)
    p.set_defaults(handler=_h_init)
    p = leaf(g, "bind", "Record a workflow in agent.json (needs a capture that shows it exists).", common)
    p.add_argument("--agent", required=True)
    p.add_argument("--key", required=True)
    p.add_argument("--role", required=True, choices=ROLES)
    p.add_argument("--workflow-id", required=True)
    p.set_defaults(handler=_h_bind)


def _h_init(ctx: Any) -> tuple[Any, int, str]:
    a = ctx.args
    result = init_agent(ctx.client, a.slug, a.name, a.archetype, ctx.templates_root)
    return result, 0, f"Agent {result['agent']} created at {result['path']}."


def _h_bind(ctx: Any) -> tuple[Any, int, str]:
    a = ctx.args
    result = bind_workflow(ctx.client, a.agent, a.key, a.role, a.workflow_id)
    return result, 0, f"Bound workflow {a.workflow_id} as {a.key} ({a.role}) of {a.agent}."
