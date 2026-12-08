"""Risk of a job's changes (SPEC section 8.3, the risk map of section 5.4).

Every change of :mod:`diff` gets a ``risk`` (``green`` / ``yellow`` / ``red``)
and a short ``reason``, following the table of SPEC 8.3 literally, from the
agent's declarations (``agent.json``: ``ai``, ``entry``, ``test_door``), the
graph of the draft export (and of the baseline, for removed nodes) and the rules
of the client's ``risk-map.json``. The risk of a job is the highest risk of any
change; a job with no change is green.

``risk-map.json`` rules set the risk of *parameter changes* to nodes whose name
matches one of their globs: a rule can raise any node, and can lower a node to
green, but never lowers a change the table classifies as red.

A change to ``project.json``, ``risk-map.json`` or the agent's ``debt.json`` is
not a risk level (its ``risk`` is null, ``policy`` is true): the gate fails on it.

The first publication of a customer-facing agent (no published version, in a
flow that changes n8n) is red; it is reported as a change of kind
``first-publication``. A job whose exam skipped behavior scenarios is red too,
but that is added by the gate, not here.

API: :data:`RANK`, :func:`max_risk`, :func:`assess`, :func:`assess_job`.
``risk --job ID`` prints :func:`assess_job` and writes nothing.
"""

from __future__ import annotations

from typing import Any, Iterable

from . import diff as _diff
from .globs import match

RANK = {"green": 0, "yellow": 1, "red": 2}
RED_SETTINGS = ("errorWorkflow", "callerPolicy", "callerIds", "executionOrder", "timezone")
RED_EFFECTS = ("external", "irreversible")
COSMETIC = ("node-moved", "notes")


def max_risk(a: str | None, b: str | None) -> str | None:
    """The higher of two risks (None counts as no risk)."""
    if a not in RANK:
        return b if b in RANK else None
    if b not in RANK:
        return a
    return a if RANK[a] >= RANK[b] else b


def highest(risks: Iterable[str | None]) -> str | None:
    out = None
    for risk in risks:
        out = max_risk(out, risk)
    return out


# ---------------------------------------------------------------------------
# Graph facts (kept small and private on purpose)


def _edges(export: dict[str, Any] | None) -> list[tuple[str, str, int, str]]:
    """``(source, type, output, target)`` for every connection of an export."""
    out = []
    for source, by_type in ((export or {}).get("connections") or {}).items():
        if not isinstance(by_type, dict):
            continue
        for ctype, outputs in by_type.items():
            if not isinstance(outputs, list):
                continue
            for index, targets in enumerate(outputs):
                for target in targets or []:
                    if isinstance(target, dict) and target.get("node") is not None:
                        out.append((source, str(ctype), index, target["node"]))
    return out


def _node_map(export: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    return {n.get("name"): n for n in (export or {}).get("nodes") or [] if isinstance(n, dict) and n.get("name")}


def _has_incoming_main(export: dict[str, Any] | None) -> set[str]:
    return {target for _, ctype, _, target in _edges(export) if ctype == "main"}


def _sub_nodes(export: dict[str, Any] | None) -> set[str]:
    """Nodes that feed another node through a non-``main`` connection (model, memory, tool sub-nodes)."""
    return {source for source, ctype, _, _ in _edges(export) if ctype != "main"}


def _live_entries(export: dict[str, Any] | None, door_trigger: str | None) -> set[str]:
    """Nodes with no incoming ``main`` connection, other than the test door, sticky notes and sub-nodes."""
    nodes = _node_map(export)
    incoming = _has_incoming_main(export)
    subs = _sub_nodes(export)
    return {name for name, node in nodes.items()
            if name not in incoming and name not in subs and name != door_trigger
            and node.get("type") != _diff.STICKY_TYPE}


def _routing(export: dict[str, Any] | None) -> set[str]:
    """Nodes with more than one ``main`` output."""
    out = set()
    for source, by_type in ((export or {}).get("connections") or {}).items():
        outputs = by_type.get("main") if isinstance(by_type, dict) else None
        if isinstance(outputs, list) and len(outputs) > 1:
            out.add(source)
    return out


# ---------------------------------------------------------------------------
# Declarations


class _Decl:
    """The declarations of ``agent.json`` that the table needs, by workflow key."""

    def __init__(self, agent: dict[str, Any]) -> None:
        self.agent = agent if isinstance(agent, dict) else {}
        ai = self.agent.get("ai") if isinstance(self.agent.get("ai"), dict) else {}
        entry = self.agent.get("entry") if isinstance(self.agent.get("entry"), dict) else {}
        door = self.agent.get("test_door") if isinstance(self.agent.get("test_door"), dict) else None
        self.entry: dict[tuple[str, str], str] = {}
        for name in ("verify", "dedup", "tenant"):
            ref = entry.get(name)
            if isinstance(ref, dict) and ref.get("node") and ref.get("workflow"):
                self.entry[(ref["workflow"], ref["node"])] = f"entry.{name}"
        self.door_workflow = door.get("workflow") if door else None
        self.door_trigger = door.get("trigger_node") if door else None
        self.door_nodes: dict[str, str] = {}
        if door:
            if door.get("trigger_node"):
                self.door_nodes[door["trigger_node"]] = "trigger"
            if door.get("capture_node"):
                self.door_nodes[door["capture_node"]] = "capture node"
            for gate in door.get("gates") or []:
                if isinstance(gate, dict) and gate.get("node"):
                    self.door_nodes[gate["node"]] = "gate"
            for name in door.get("live_only_nodes") or []:
                if isinstance(name, str):
                    self.door_nodes[name] = "live-only node"
        self.tools: dict[tuple[str, str], dict[str, Any]] = {}
        self.declared_params: dict[tuple[str, str], list[tuple[str, str]]] = {}
        for tool in ai.get("tools") or []:
            if isinstance(tool, dict) and tool.get("workflow") and tool.get("node"):
                self.tools[(tool["workflow"], tool["node"])] = tool
                if isinstance(tool.get("parameter"), str):
                    self.declared_params.setdefault((tool["workflow"], tool["node"]), []).append(
                        (tool["parameter"], f"description of tool {tool.get('name')}"))
        for prompt in ai.get("prompts") or []:
            if isinstance(prompt, dict) and prompt.get("workflow") and prompt.get("node") \
                    and isinstance(prompt.get("parameter"), str):
                self.declared_params.setdefault((prompt["workflow"], prompt["node"]), []).append(
                    (prompt["parameter"], f"prompt from {prompt.get('file')}"))
        self.ai_nodes: dict[str, str] = {}
        for name in ai.get("agent_nodes") or []:
            self.ai_nodes[name] = "agent node"
        for name in ai.get("model_nodes") or []:
            self.ai_nodes[name] = "model node"
        if isinstance(ai.get("memory_node"), str):
            self.ai_nodes[ai["memory_node"]] = "memory node"
        self.controls: dict[tuple[str, str], list[str]] = {}
        for cname, ref in (ai.get("controls") or {}).items():
            if isinstance(ref, dict) and ref.get("workflow") and ref.get("node"):
                self.controls.setdefault((ref["workflow"], ref["node"]), []).append(cname)

    def door_role(self, key: str, names: Iterable[str | None]) -> str | None:
        if key != self.door_workflow:
            return None
        for name in names:
            if name in self.door_nodes:
                return self.door_nodes[name]
        return None

    def entry_role(self, key: str, names: Iterable[str | None]) -> str | None:
        for name in names:
            if (key, name) in self.entry:
                return self.entry[(key, name)]
        return None

    def tool(self, key: str, names: Iterable[str | None]) -> dict[str, Any] | None:
        for name in names:
            if (key, name) in self.tools:
                return self.tools[(key, name)]
        return None


def _within(pointer: str, declared: str) -> bool:
    return pointer == declared or pointer.startswith(declared + "/") or declared.startswith(pointer + "/") \
        or pointer == "/"


def _risk_map_rule(risk_map: dict[str, Any] | None, names: Iterable[str | None]) -> dict[str, Any] | None:
    """The highest-risk ``risk-map.json`` rule whose globs match one of the names."""
    best = None
    names = [n for n in names if isinstance(n, str)]
    for rule in (risk_map or {}).get("rules") or []:
        if not isinstance(rule, dict) or rule.get("risk") not in RANK:
            continue
        if any(match(name, pattern) for name in names for pattern in rule.get("nodes") or [] if isinstance(pattern, str)):
            if best is None or RANK[rule["risk"]] > RANK[best["risk"]]:
                best = rule
    return best


# ---------------------------------------------------------------------------
# Classification


def _names(c: dict[str, Any]) -> list[str | None]:
    detail = c.get("detail") or {}
    return [c.get("node"), detail.get("from"), detail.get("to")]


def _pick(candidates: list[tuple[str, str]]) -> tuple[str, str]:
    """The first candidate of the highest risk."""
    best = candidates[0]
    for risk, reason in candidates[1:]:
        if RANK[risk] > RANK[best[0]]:
            best = (risk, reason)
    return best


def _classify_workflow(c: dict[str, Any], decl: _Decl, exports: dict[str, Any], baselines: dict[str, Any],
                       risk_map: dict[str, Any] | None) -> tuple[str, str]:
    kind, key, node = c["kind"], c.get("workflow"), c.get("node")
    detail = c.get("detail") or {}
    draft = exports.get(key) or {}
    base = baselines.get(key) or {}
    names = _names(c)
    red: list[tuple[str, str]] = []
    yellow: list[tuple[str, str]] = []

    if kind == "workflow-settings":
        if detail.get("new_workflow"):
            return "yellow", "Settings of a workflow that has no release yet: nothing in production changes"
        touched = [k for k in detail.get("keys") or [] if k in RED_SETTINGS]
        if touched:
            return "red", "Workflow setting applied at once in production: " + ", ".join(touched)
        return "yellow", "Workflow settings: " + ", ".join(detail.get("keys") or [])

    if kind.startswith("connection-"):
        ends = [detail.get("from"), detail.get("to")]
        role = decl.entry_role(key, ends)
        if role:
            red.append(("red", f"Rewires the declared {role} node"))
        door = decl.door_role(key, ends)
        if door in ("trigger", "gate"):
            red.append(("red", f"Rewires the test door ({door})"))
        if red:
            return _pick(red)
        return "yellow", "Connection " + ("added" if kind.endswith("added") else "removed")

    cosmetic = kind in COSMETIC
    if kind == "node-renamed":
        role = decl.entry_role(key, names) or decl.door_role(key, names)
        if role:
            return "red", f"Renames a node declared in agent.json ({role})"
        return "green", "Node renamed"
    if cosmetic:
        return "green", "Canvas notes" if kind == "notes" else "Node moved"

    # Red rows.
    if kind == "node-credentials":
        red.append(("red", "A credential was added, removed or swapped"))
    if kind == "node-added":
        node_doc = _node_map(draft).get(node) or {}
        if node_doc.get("credentials") or detail.get("credentials"):
            red.append(("red", "A credentialed node was added"))
    role = decl.entry_role(key, names)
    if role:
        red.append(("red", f"Changes the declared {role} node"))
    door = decl.door_role(key, names)
    if door:
        red.append(("red", f"Changes the test door ({door})"))
    if kind in ("node-added", "node-removed", "node-parameters"):
        graph = base if kind == "node-removed" else draft
        if node in _live_entries(graph, decl.door_trigger if key == decl.door_workflow else None):
            verb = {"node-added": "added", "node-removed": "removed", "node-parameters": "with changed parameters"}[kind]
            red.append(("red", f"Live entry node {verb}"))
    tool = decl.tool(key, names)
    if tool and kind in ("node-added", "node-parameters") and tool.get("effect") in RED_EFFECTS:
        red.append(("red", f"Tool {tool.get('name')} with effect {tool.get('effect')}"
                           + (" added" if kind == "node-added" else " changed")))
    if red:
        return _pick(red)

    # Yellow rows (green only through a risk-map rule on parameter changes).
    if tool and kind in ("node-added", "node-removed", "node-parameters"):
        yellow.append(("yellow", f"Tool {tool.get('name')} " + {"node-added": "added", "node-removed": "removed",
                                                               "node-parameters": "changed"}[kind]))
    ai_role = next((decl.ai_nodes[n] for n in names if n in decl.ai_nodes), None)
    if ai_role:
        yellow.append(("yellow", f"Declared {ai_role}"))
    if kind == "node-parameters":
        pointers = detail.get("pointers") or ["/"]
        for declared, label in decl.declared_params.get((key, node), []):
            if any(_within(p, declared) for p in pointers):
                yellow.append(("yellow", f"Declared {label}"))
                break
        for cname in decl.controls.get((key, node), []):
            yellow.append(("yellow", f"Agent control {cname}"))
            break
        if node in _routing(draft):
            yellow.append(("yellow", "Parameters of a routing node (more than one main output)"))
        rule = _risk_map_rule(risk_map, names)
        if rule is not None:
            reason = rule.get("reason") or "risk-map.json rule"
            if rule["risk"] == "green":
                return "green", f"risk-map.json: {reason}"
            yellow.append((rule["risk"], f"risk-map.json: {reason}"))
        else:
            yellow.append(("yellow", "Parameters of a node no green rule covers"))
        return _pick(yellow)
    if kind in ("node-added", "node-removed"):
        yellow.append(("yellow", "Node " + ("added" if kind == "node-added" else "removed")))
    elif kind == "node-settings":
        yellow.append(("yellow", "Node settings: " + ", ".join(detail.get("keys") or [])))
    elif kind == "node-type-version":
        yellow.append(("yellow", "Node type or version changed"))
    if yellow:
        return _pick(yellow)
    return "yellow", f"Unclassified change ({kind})"


def _classify_declaration(c: dict[str, Any]) -> tuple[str, str]:
    detail = c.get("detail") or {}
    area = detail.get("area")
    if area is None:
        return "green", "agent.json changed outside its declarations"
    if area.startswith("entry."):
        return "red", f"Declaration of {area} changed"
    if area == "test_door":
        return "red", "Declaration of the test door changed"
    if area == "ai.tools":
        fields = detail.get("fields") or []
        name = detail.get("tool")
        if detail.get("action") == "changed" and ("effect" in fields or "approval" in fields):
            return "red", f"Declared effect or approval of tool {name} changed"
        if detail.get("action") == "added" and detail.get("effect") in RED_EFFECTS:
            return "red", f"Tool {name} with effect {detail.get('effect')} declared"
        if detail.get("action") == "changed" and detail.get("effect") in RED_EFFECTS:
            return "red", f"Declaration of tool {name} (effect {detail.get('effect')}) changed"
        return "yellow", f"Tool {name} {detail.get('action')}"
    if area in ("ai.model_nodes", "ai.agent_nodes", "ai.memory_node", "ai.controls"):
        return "yellow", f"Declaration {area} changed"
    if area == "name":
        return "green", "Agent name changed"
    return "yellow", f"Declaration {area} changed"


def _classify_file(c: dict[str, Any]) -> tuple[str | None, str]:
    kind = c["kind"]
    detail = c.get("detail") or {}
    if kind == "policy-file":
        return None, "Policy file changed during the job: the gate fails; settle it with the owner"
    if kind == "data-file":
        return "red", "Data schema or migration file"
    if kind == "prompt-file":
        return "yellow", "Prompt file"
    if kind == "tool-file":
        return "yellow", "Tool description file"
    if kind == "agent-declaration":
        return _classify_declaration(c)
    if kind == "scenario-file":
        how = detail.get("change")
        if detail.get("fixture"):
            if how == "added":
                return "green", "Fixture added"
            return "yellow", f"Fixture {how}: it may weaken a scenario"
        if how == "added":
            return "green", "Scenario added"
        if how in ("removed", "retired", "weakened"):
            return "yellow", f"Scenario {how}"
        return "green", "Scenario changed without losing checks"
    if kind in ("design-file", "rule-file", "decision-file", "labels-file"):
        return "green", {"design-file": "Design notes", "rule-file": "Business rule file",
                         "decision-file": "Decision record", "labels-file": "Judge calibration labels"}[kind]
    return "yellow", f"Unclassified change ({kind})"


FILE_KINDS = ("prompt-file", "tool-file", "data-file", "scenario-file", "rule-file", "decision-file",
              "agent-declaration", "design-file", "labels-file", "policy-file")


def assess(changes: list[dict[str, Any]], agent: dict[str, Any], exports: dict[str, Any],
           risk_map: dict[str, Any] | None, baselines: dict[str, Any] | None = None,
           first_publication: bool = False) -> list[dict[str, Any]]:
    """Each change with ``risk`` and ``reason`` (pure).

    ``exports`` are the draft exports by key, ``baselines`` the baseline exports
    (for removed nodes). With ``first_publication`` a change of kind
    ``first-publication`` (red) is appended.
    """
    decl = _Decl(agent)
    baselines = baselines or {}
    out = []
    for c in changes:
        if c["kind"] in FILE_KINDS:
            risk, reason = _classify_file(c)
        elif c["kind"] == "first-publication":
            risk, reason = "red", "First publication of a customer-facing agent"
        else:
            risk, reason = _classify_workflow(c, decl, exports or {}, baselines, risk_map)
        item = {**c, "risk": risk, "reason": reason}
        if c["kind"] == "policy-file":
            item["policy"] = True
        out.append(item)
    if first_publication and not any(c["kind"] == "first-publication" for c in changes):
        out.append({"workflow": None, "kind": "first-publication", "node": None, "file": None, "detail": {},
                    "risk": "red", "reason": "First publication of a customer-facing agent"})
    return out


def is_first_publication(flows: Any, job: dict[str, Any], agent: dict[str, Any]) -> bool:
    """A customer-facing agent that was never published, in a flow that changes n8n."""
    if not flows.changes_n8n(job["type"]) or agent.get("customer_facing") is not True:
        return False
    published = [w for w in agent.get("workflows") or []
                 if isinstance(w, dict) and w.get("role") != "utility" and w.get("published_version")]
    return not published and agent.get("status") != "live"


def assess_job(store: Any, job: Any) -> dict[str, Any]:
    """``{"risk", "changes", "counts", "weight_required", "policy_files_changed", "workflows"}`` for a job."""
    from . import weight as _weight
    from .project import load_risk_map

    data = _diff.collect(store, job)
    job, agent = data["job"], data["agent"]
    first = is_first_publication(store.flows, job, agent)
    assessed = assess(data["changes"], agent, data["exports"], load_risk_map(store.client.dir), data["baselines"],
                      first_publication=first)
    risk = highest(c["risk"] for c in assessed) or "green"
    counts = data["counts"]
    weight = _weight.compute(store.flows, job["type"], risk, counts["nodes_changed"], counts["files_changed"])
    return {"job": job["id"], "risk": risk, "changes": assessed, "counts": counts,
            "weight_required": weight["weight"], "weight_reasons": weight["reasons"],
            "policy_files_changed": sorted({c["file"] for c in assessed if c.get("policy")}),
            "first_publication": first, "workflows": data["workflows"]}


# ---------------------------------------------------------------------------
# Command


def register(sub: Any, common: Any) -> None:
    from .runtime import leaf

    p = leaf(sub, "risk", "Classify the job's changes as green, yellow or red (writes nothing).", common)
    p.add_argument("--job", required=True)
    p.set_defaults(handler=_h_risk)


def _h_risk(ctx: Any) -> tuple[Any, int, str]:
    from .jobs import JobStore

    store = JobStore(ctx.client, ctx.flows)
    result = assess_job(store, store.resolve_id(ctx.args.job))
    message = f"Risk {result['risk']}, weight required {result['weight_required']}."
    if result["policy_files_changed"]:
        message += " Policy files changed: " + ", ".join(result["policy_files_changed"]) + " (the gate will fail)."
    return result, 0, message
