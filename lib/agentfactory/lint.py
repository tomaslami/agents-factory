"""The structure check (SPEC section 8.4): ``lint --job ID [--as start|draft|live]``.

Deterministic. Works only on export JSON, ``agent.json``, the agent's files and
the client's decisions. Runs on every workflow of the agent except role
``utility``.

Findings are shaped like the ``structure`` entries of ``gate.json``:
``{"rule", "workflow", "node", "severity", "pass", "known", "detail"}``, at most
one per (rule, workflow, node). A rule whose scope does not apply produces no
finding. How findings are anchored:

* **Workflow rules** (``no-secrets`` ... ``schedule-timezone``, ``webhook-verified``,
  ``deduplicated``): evaluated on every checked workflow where the scope
  applies. Rules that look at single nodes report one failing finding per
  failing node; when no node fails, one passing finding with ``node: null``.
* **Node rules** (``agent-has-error-path``, ``tools-declared``,
  ``memory-declared``): on the workflow that holds the declared node.
* **Declaration rules** (``prompts-match-files``, ``static-system-prompt``,
  ``tools-described``, ``irreversible-tools-gated``, ``agent-bounded``,
  ``tenant-single-source``, ``test-door-present``, ``test-door-isolates``): one
  finding per declaration, on the workflow the declaration names and its node.
* **Agent rules and missing declarations**: ``base-scenarios-present``, and any
  rule whose declaration is absent or names no checked workflow, are reported
  with ``workflow: null`` (node null, or the declared node name).

API for the gate (wave 3): :data:`RULES`, :func:`run_workflow`,
:func:`run_agent`, :func:`run_job`.
"""

from __future__ import annotations

import functools
import json
import re
from pathlib import Path
from typing import Any, Callable, Iterator

from . import prompts as promptsmod
from . import scan
from .agents import agent_dir as _agent_dir
from .agents import base_ids, load_agent, workflow_by_key
from .errors import Refused, UsageError
from .graph import Graph
from .util import read_json

NAMES_FILE = Path(__file__).with_name("lint_names.json")
CF_ERROR = "error (cf) / warning"

#: The ordered registry of structure rules (SPEC 8.4), scope and severity exactly as written.
RULES: dict[str, dict[str, str]] = {
    "no-secrets": {"scope": "all", "severity": "error"},
    "error-workflow": {"scope": "all", "severity": "error"},
    "caller-policy": {"scope": "all", "severity": "error"},
    "manual-runs-saved": {"scope": "all", "severity": "error"},
    "external-calls-handled": {"scope": "all", "severity": CF_ERROR},
    "no-default-names": {"scope": "all", "severity": "warning"},
    "overview-note": {"scope": "all", "severity": "warning"},
    "sections-documented": {"scope": "all", "severity": "warning"},
    "left-to-right": {"scope": "all", "severity": "warning"},
    "no-disabled-nodes": {"scope": "all", "severity": "warning"},
    "execution-timeout": {"scope": "all", "severity": "warning"},
    "schedule-timezone": {"scope": "all", "severity": "warning"},
    "prompts-match-files": {"scope": "ai", "severity": "error"},
    "static-system-prompt": {"scope": "ai", "severity": "error"},
    "tools-declared": {"scope": "ai", "severity": "error"},
    "tools-described": {"scope": "ai", "severity": "error"},
    "irreversible-tools-gated": {"scope": "ai", "severity": "error"},
    "agent-bounded": {"scope": "ai", "severity": "error"},
    "agent-has-error-path": {"scope": "ai", "severity": CF_ERROR},
    "memory-declared": {"scope": "ai", "severity": "warning"},
    "webhook-verified": {"scope": "hook + cf", "severity": "error"},
    "deduplicated": {"scope": "hook + cf", "severity": "error"},
    "tenant-single-source": {"scope": "cf", "severity": "error"},
    "test-door-present": {"scope": "cf", "severity": "error"},
    "test-door-isolates": {"scope": "cf", "severity": "error"},
    "base-scenarios-present": {"scope": "all", "severity": "error"},
}
RULE_ORDER = {rule: index for index, rule in enumerate(RULES)}
TOOL_NAME = re.compile(r"^[a-z][a-z0-9_]{2,63}$")
WORD = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*")
TRAILING_NUMBER = re.compile(r"\d+$")
MIN_DESCRIPTION = 40
MIN_OVERVIEW_WORDS = 100
SECTIONS_MIN_NODES = 12
SCHEDULE_TRIGGER = "n8n-nodes-base.scheduleTrigger"
OLD_CRON_TRIGGER = "n8n-nodes-base.cron"
#: Intervals that do not depend on the time zone: they fire every N seconds, minutes or hours.
ZONE_FREE_UNITS = ("seconds", "minutes", "hours")
#: An hour field of a cron expression that fires every hour: ``*``, ``?``, ``0-23``, each with an optional step.
EVERY_HOUR = re.compile(r"(?:\*|\?|0-23)(?:/\d+)?")
MAX_ITERATIONS = 25
LEFTWARD_SHARE = 0.10


@functools.lru_cache(maxsize=1)
def generic_names() -> frozenset[str]:
    data = read_json(NAMES_FILE)
    return frozenset(n.strip().lower() for n in data.get("generic_names", []) if isinstance(n, str))


# ---------------------------------------------------------------------------
# Context and helpers


class LintContext:
    """What :func:`run_workflow` needs besides the export and ``agent.json``."""

    def __init__(self, client_dir: Path | None, templates: Path | None,
                 exports: dict[str, dict[str, Any]] | None = None, agent_slug: str | None = None) -> None:
        self.client_dir = Path(client_dir) if client_dir else None
        self.templates = Path(templates) if templates else None
        self.exports = dict(exports or {})
        self.agent_slug = agent_slug
        self._decisions: set[str] | None = None

    @classmethod
    def coerce(cls, ctx: Any, agent: dict[str, Any]) -> "LintContext":
        if isinstance(ctx, LintContext):
            if ctx.agent_slug is None:
                ctx.agent_slug = agent.get("slug")
            return ctx
        get = (lambda k: ctx.get(k)) if isinstance(ctx, dict) else (lambda k: getattr(ctx, k, None))
        client_dir = get("client_dir") or getattr(get("client"), "dir", None)
        return cls(client_dir, get("templates"), get("exports"), get("agent_slug") or agent.get("slug"))

    @property
    def agent_dir(self) -> Path | None:
        if self.client_dir is None or not self.agent_slug:
            return None
        return _agent_dir(self.client_dir, self.agent_slug)

    def decisions(self) -> set[str]:
        if self._decisions is None:
            from .rules import decision_ids

            self._decisions = decision_ids(self.client_dir) if self.client_dir else set()
        return self._decisions

    def decision_exists(self, value: Any) -> bool:
        from .rules import norm_decision_id

        did = norm_decision_id(value)
        return bool(did) and did in self.decisions()


def _severity(rule: str, cf: bool) -> str:
    severity = RULES[rule]["severity"]
    if severity == CF_ERROR:
        return "error" if cf else "warning"
    return severity


def _finding(rule: str, workflow: str | None, node: str | None, ok: bool, detail: str, cf: bool) -> dict[str, Any]:
    return {"rule": rule, "workflow": workflow, "node": node, "severity": _severity(rule, cf), "pass": bool(ok),
            "known": False, "detail": "" if ok and not detail else detail}


def _ai(agent: dict[str, Any]) -> dict[str, Any]:
    ai = agent.get("ai")
    return ai if isinstance(ai, dict) else {}


def _agent_nodes(agent: dict[str, Any]) -> list[str]:
    return [n for n in _ai(agent).get("agent_nodes") or [] if isinstance(n, str) and n]


def scopes(agent: dict[str, Any]) -> tuple[bool, bool]:
    """``(ai, cf)``: the agent declares agent nodes; the agent is customer facing."""
    return bool(_agent_nodes(agent)), agent.get("customer_facing") is True


def _applies(scope: str, ai: bool, cf: bool, hook: bool) -> bool:
    return {"all": True, "ai": ai, "cf": cf, "hook": hook, "hook + cf": hook and cf}.get(scope, False)


def _walk(value: Any, pointer: str = "", key: str | None = None) -> Iterator[tuple[str | None, str, Any]]:
    """Every scalar inside ``value`` as ``(nearest dict key, JSON pointer, value)``."""
    if isinstance(value, dict):
        for k, v in value.items():
            token = str(k).replace("~", "~0").replace("/", "~1")
            yield from _walk(v, f"{pointer}/{token}", str(k))
    elif isinstance(value, list):
        for index, v in enumerate(value):
            yield from _walk(v, f"{pointer}/{index}", key)
    else:
        yield key, pointer, value


def _params(node: dict[str, Any] | None) -> dict[str, Any]:
    params = (node or {}).get("parameters")
    return params if isinstance(params, dict) else {}


def _has_expression(node: dict[str, Any] | None) -> bool:
    return any(isinstance(v, str) and v.startswith("=") for _, _, v in _walk(_params(node)))


def _settings(export: dict[str, Any]) -> dict[str, Any]:
    settings = export.get("settings")
    return settings if isinstance(settings, dict) else {}


def _cron_fixed_hour(expression: Any) -> bool:
    """A cron expression (five fields, or six with seconds first) that names a clock hour, or cannot be read."""
    if not isinstance(expression, str) or expression.startswith("="):
        return True  # an expression: the hour is computed, so assume it is a clock time
    fields = expression.split()
    if len(fields) not in (5, 6):
        return True
    return not EVERY_HOUR.fullmatch(fields[len(fields) - 4])


def _items(container: Any, key: str) -> list[Any]:
    value = container.get(key) if isinstance(container, dict) else None
    return value if isinstance(value, list) and value else [{}]  # n8n leaves defaults out of exports


def fires_at_clock_times(node: dict[str, Any] | None) -> bool:
    """Whether a schedule trigger fires at fixed clock times, so its hours depend on the workflow's time zone.

    The shapes are the connector's: a ``scheduleTrigger`` holds ``rule.interval``, a list of items with a ``field``
    (``seconds``, ``minutes``, ``hours``, ``days``, ``weeks``, ``months``, ``cronExpression``); an item with no
    ``field`` is a day interval (n8n omits defaults, so a trigger that fires every day at midnight exports with
    empty parameters). The older ``cron`` node holds ``triggerTimes.item`` with a ``mode``.
    """
    type_ = (node or {}).get("type")
    params = _params(node)
    if type_ == SCHEDULE_TRIGGER:
        for item in _items(params.get("rule"), "interval"):
            item = item if isinstance(item, dict) else {}
            field = item.get("field", "days")
            if field == "cronExpression":
                if _cron_fixed_hour(item.get("expression")):
                    return True
            elif field not in ZONE_FREE_UNITS:
                return True
        return False
    if type_ == OLD_CRON_TRIGGER:
        for item in _items(params.get("triggerTimes"), "item"):
            item = item if isinstance(item, dict) else {}
            mode = item.get("mode", "everyDay")
            if mode == "custom":
                if _cron_fixed_hour(item.get("cronExpression")):
                    return True
            elif mode == "everyX":
                if item.get("unit", "hours") not in ZONE_FREE_UNITS:
                    return True
            elif mode not in ("everyMinute", "everyHour"):
                return True
        return False
    return False


def _door(agent: dict[str, Any]) -> dict[str, Any] | None:
    door = agent.get("test_door")
    return door if isinstance(door, dict) else None


def _entry(agent: dict[str, Any], name: str) -> Any:
    entry = agent.get("entry")
    return entry.get(name) if isinstance(entry, dict) else None


def webhook_entries(graph: Graph, agent: dict[str, Any], key: str | None) -> list[str]:
    """Live webhook entries of a workflow: entry nodes (the test door excluded) whose type name
    contains ``webhook`` or that carry a ``webhookId``."""
    door = _door(agent)
    exclude = [door.get("trigger_node")] if door and door.get("workflow") == key else []
    out = []
    for name in graph.entries(exclude=exclude):
        node = graph.node(name) or {}
        if "webhook" in graph.type_of(name).lower() or node.get("webhookId"):
            out.append(name)
    return out


def _words(text: Any) -> int:
    return len(WORD.findall(text)) if isinstance(text, str) else 0


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


# ---------------------------------------------------------------------------
# Workflow rules


def _workflow_rules(export: dict[str, Any], graph: Graph, agent: dict[str, Any], key: str | None, role: str | None,
                    ai: bool, cf: bool, hook: bool) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    settings = _settings(export)

    def add(rule: str, node: str | None, ok: bool, detail: str = "") -> None:
        out.append(_finding(rule, key, node, ok, detail, cf))

    def per_node(rule: str, failures: list[tuple[str, str]], pass_detail: str = "") -> None:
        for name, detail in failures:
            add(rule, name, False, detail)
        if not failures:
            add(rule, None, True, pass_detail)

    # no-secrets
    failures = []
    for node in graph.nodes():
        hits = []
        for keyname, pointer, value in _walk(_params(node)):
            names = scan.scan_value(keyname, value)
            if names:
                hits.append(f"{pointer or '/'} ({', '.join(sorted(set(names)))})")
        if hits:
            failures.append((node["name"], "Secret-shaped value at " + "; ".join(hits)
                             + ". Keep secrets in n8n credentials, never in parameters."))
    per_node("no-secrets", failures)

    # error-workflow (exempt: role error)
    if role != "error":
        has_trigger = any("errortrigger" in graph.type_of(n).lower() for n in graph.names())
        ok = bool(settings.get("errorWorkflow")) or has_trigger
        add("error-workflow", None, ok, "" if ok else "No settings.errorWorkflow and no error-trigger node: "
            "production failures would go unnoticed. Set the client's error workflow.")

    policy = settings.get("callerPolicy")
    add("caller-policy", None, policy != "any",
        "" if policy != "any" else "settings.callerPolicy is 'any': any workflow may call this one. Restrict it.")

    saved = settings.get("saveManualExecutions")
    add("manual-runs-saved", None, saved is not False,
        "" if saved is not False else "settings.saveManualExecutions is false: test runs leave no evidence. Turn it on.")

    # external-calls-handled
    failures = []
    for name in graph.names():
        if graph.is_sticky(name) or graph.is_disabled(name):
            continue
        node = graph.node(name) or {}
        creds = node.get("credentials")
        external = (isinstance(creds, dict) and bool(creds)) or "httprequest" in graph.type_of(name).lower()
        if not external or not graph.incoming(name, "main"):
            continue
        on_error = node.get("onError")
        if node.get("retryOnFail") is True or (isinstance(on_error, str) and on_error not in ("", "stopWorkflow")):
            continue
        failures.append((name, "External call with no retry and no error handling: set retryOnFail, "
                               "or onError to continue or to an error output."))
    per_node("external-calls-handled", failures)

    # no-default-names
    failures = []
    generic = generic_names()
    for name in graph.names():
        if graph.is_sticky(name):
            continue
        clean = name.strip()
        if TRAILING_NUMBER.search(clean):
            failures.append((name, "Name ends in a bare number (a copied default). Say what the node does."))
        elif clean.lower() in generic:
            failures.append((name, "Generic default name. Say what the node does."))
    per_node("no-default-names", failures)

    stickies = [n for n in graph.names() if graph.is_sticky(n)]
    longest = max((_words(_params(graph.node(n)).get("content")) for n in stickies), default=0)
    ok = longest >= MIN_OVERVIEW_WORDS
    add("overview-note", None, ok, "" if ok else
        f"No sticky note of {MIN_OVERVIEW_WORDS} words or more (longest: {longest}). Add an overview note.")

    real = [n for n in graph.names() if not graph.is_sticky(n)]
    groups = export.get("node_groups") if isinstance(export.get("node_groups"), list) else []
    if len(real) >= SECTIONS_MIN_NODES:
        count = len(stickies) + len(groups)
        ok = count >= 2
        add("sections-documented", None, ok, "" if ok else
            f"{len(real)} nodes with {count} sticky note(s) or node group(s); at least two are needed.")
    else:
        add("sections-documented", None, True, f"{len(real)} nodes: fewer than {SECTIONS_MIN_NODES}.")

    # left-to-right
    edges = graph.edges("main")
    leftward = []
    for source, _, target, _ in edges:
        sp = (graph.node(source) or {}).get("position")
        tp = (graph.node(target) or {}).get("position")
        if (isinstance(sp, list) and isinstance(tp, list) and sp and tp and _is_number(sp[0]) and _is_number(tp[0])
                and tp[0] < sp[0]):
            leftward.append(f"{source} -> {target}")
    ok = not edges or len(leftward) <= LEFTWARD_SHARE * len(edges)
    add("left-to-right", None, ok, "" if ok else
        f"{len(leftward)} of {len(edges)} main connections go right to left: " + ", ".join(leftward[:5]))

    per_node("no-disabled-nodes", [(n, "Disabled node: remove it or enable it.") for n in graph.names()
                                   if graph.is_disabled(n)])

    timeout = settings.get("executionTimeout")
    ok = _is_number(timeout) and timeout > 0
    add("execution-timeout", None, ok, "" if ok else "settings.executionTimeout is not a positive number.")

    # schedule-timezone
    clocked = [n for n in graph.names() if not graph.is_disabled(n) and fires_at_clock_times(graph.node(n))]
    zone = settings.get("timezone")
    ok = not clocked or (isinstance(zone, str) and bool(zone.strip()))
    add("schedule-timezone", None, ok, "" if ok else
        "Schedule trigger(s) " + ", ".join(clocked) + " fire at fixed clock times but settings.timezone is not set: "
        "n8n would use the instance's time zone and the hours drift by the difference. Set the workflow's time zone.")

    # webhook-verified, deduplicated (hook + cf)
    if hook and cf:
        entries = webhook_entries(graph, agent, key)
        for rule, which in (("webhook-verified", "verify"), ("deduplicated", "dedup")):
            out.append(_dominance(rule, which, graph, agent, key, entries, cf))
    return out


def _dominance(rule: str, which: str, graph: Graph, agent: dict[str, Any], key: str | None, entries: list[str],
               cf: bool) -> dict[str, Any]:
    decl = _entry(agent, which)
    if which == "verify" and isinstance(decl, dict) and decl.get("native") is True:
        ok = bool(str(decl.get("reason") or "").strip())
        return _finding(rule, key, None, ok, "" if ok else "entry.verify is native but gives no reason.", cf)
    if not isinstance(decl, dict) or not decl.get("node"):
        return _finding(rule, key, None, False, f"entry.{which} is not declared: every live webhook entry must "
                        f"pass through a {'signature check' if which == 'verify' else 'duplicate check'} "
                        "before the agent.", cf)
    gate = decl["node"]
    here = decl.get("workflow") == key
    agents_here = [a for a in _agent_nodes(agent) if a in graph]
    if not agents_here:
        return _finding(rule, key, gate if here else None, True, "No declared agent node in this workflow.", cf)
    blocked = [gate] if here and gate in graph else []
    misses = [f"{a} from {e}" for e in entries for a in agents_here if a in graph.reachable(e, blocked=blocked)]
    if not misses:
        return _finding(rule, key, gate, True, "", cf)
    where = "" if here else f" (entry.{which} is declared on workflow {decl.get('workflow')!r})"
    if here and gate not in graph:
        where = f" (node {gate!r} is missing)"
    return _finding(rule, key, gate, False, f"{gate} does not stand between every live webhook entry and every "
                    f"agent node{where}: " + "; ".join(misses) + " is reachable around it.", cf)


# ---------------------------------------------------------------------------
# Node rules (declared node names, located in the workflow that holds them)


def _node_rules(graph: Graph, agent: dict[str, Any], key: str | None, cf: bool) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    agents_here = [a for a in _agent_nodes(agent) if a in graph]

    for name in agents_here:
        node = graph.node(name) or {}
        problems = []
        if node.get("onError") != "continueErrorOutput":
            problems.append("onError is not continueErrorOutput")
        outputs = graph.main_outputs(name)
        if not (len(outputs) >= 2 and outputs[-1]):
            problems.append("its last main output (the error output) is not connected")
        out.append(_finding("agent-has-error-path", key, name, not problems,
                            ("Agent node has no error path: " + "; ".join(problems)
                             + ". A failed model call must still answer the customer or alert someone.")
                            if problems else "", cf))

    # tools-declared
    declared = [t for t in _ai(agent).get("tools") or [] if isinstance(t, dict) and t.get("workflow") == key]
    declared_nodes = {t.get("node") for t in declared}
    if agents_here or declared:
        failures = []
        attached: list[str] = []
        for name in agents_here:
            for tool in graph.attached(name, "ai_tool"):
                if tool not in attached:
                    attached.append(tool)
        for tool in attached:
            if tool not in declared_nodes:
                failures.append((tool, f"Node {tool!r} is connected to an agent as a tool but is not declared in ai.tools."))
        for tool in declared:
            node_name = tool.get("node")
            if node_name not in graph:
                failures.append((node_name, f"Declared tool {tool.get('name')!r}: node {node_name!r} is missing."))
            elif node_name not in attached:
                failures.append((node_name, f"Declared tool {tool.get('name')!r} is not connected to any declared "
                                            "agent node through ai_tool."))
        for name, detail in failures:
            out.append(_finding("tools-declared", key, name, False, detail, cf))
        if not failures:
            out.append(_finding("tools-declared", key, None, True, "", cf))

    memory = _ai(agent).get("memory_node")
    if isinstance(memory, str) and memory in graph:
        problems = []
        connected = [a for a in graph.outgoing(memory, "ai_memory") if a in _agent_nodes(agent)]
        if not connected:
            problems.append("it is not connected to a declared agent node through ai_memory")
        if not _has_expression(graph.node(memory)):
            problems.append("none of its parameters is an expression, so one session key is shared by every user")
        out.append(_finding("memory-declared", key, memory, not problems,
                            ("Memory node: " + "; ".join(problems) + ".") if problems else "", cf))
    return out


# ---------------------------------------------------------------------------
# Declaration rules


def _resolve(export: dict[str, Any] | None, workflow: Any, node: Any, parameter: Any) -> tuple[str | None, Any]:
    problem, value = promptsmod.resolve_value(export, node, parameter)
    if problem == "workflow has no export":
        problem = f"workflow {workflow!r} is not checked (no export, or role utility)"
    return problem, value


def _declaration_rules(agent: dict[str, Any], ctx: LintContext, export_for: Callable[[Any], dict[str, Any] | None],
                       select: Callable[[Any], bool], cf: bool, ai: bool) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    ai_decl = _ai(agent)

    def add(rule: str, workflow: Any, node: Any, ok: bool, detail: str = "") -> None:
        out.append(_finding(rule, workflow if isinstance(workflow, str) else None,
                            node if isinstance(node, str) else None, ok, detail, cf))

    if ai:
        # prompts-match-files
        decls = [d for d in promptsmod.declarations(agent) if select(d["workflow"])]
        if decls:
            subset = {"ai": {"prompts": [d["decl"] for d in decls if d["kind"] == "prompt"],
                             "tools": [d["decl"] for d in decls if d["kind"] == "tool"]}}
            exports = {d["workflow"]: export_for(d["workflow"]) for d in decls if export_for(d["workflow"]) is not None}
            folder = ctx.agent_dir or Path(".")
            for item in promptsmod.compare(subset, exports, folder):
                problem = item["problem"]
                if problem.startswith("workflow ") and problem.endswith("has no export"):
                    problem = f"workflow {item['workflow']!r} is not checked (no export, or role utility)"
                add("prompts-match-files", item["workflow"], item["node"], item["match"],
                    "" if item["match"] else f"{item['kind'].capitalize()} {item['file'] or item['name']}: {problem}. "
                    "Prompts are edited in their files and copied into n8n, or synced back with `prompts sync`.")

        # static-system-prompt
        for prompt in ai_decl.get("prompts") or []:
            if not isinstance(prompt, dict) or not select(prompt.get("workflow")):
                continue
            label = prompt.get("file") or "prompt"
            if prompt.get("static") is False:
                ok = ctx.decision_exists(prompt.get("decision"))
                add("static-system-prompt", prompt.get("workflow"), prompt.get("node"), ok, "" if ok else
                    f"{label} is declared dynamic (static: false) but decision {prompt.get('decision')!r} does not exist.")
                continue
            problem, value = _resolve(export_for(prompt.get("workflow")), prompt.get("workflow"), prompt.get("node"),
                                      prompt.get("parameter"))
            if problem:
                add("static-system-prompt", prompt.get("workflow"), prompt.get("node"), False, f"{label}: {problem}.")
            elif isinstance(value, str) and value.startswith("="):
                add("static-system-prompt", prompt.get("workflow"), prompt.get("node"), False,
                    f"{label} is declared static but its value is an n8n expression (starts with '='). Make it fixed "
                    "text, or declare it static: false with a decision.")
            else:
                add("static-system-prompt", prompt.get("workflow"), prompt.get("node"), True)

        tools = [t for t in ai_decl.get("tools") or [] if isinstance(t, dict)]
        # tools-described
        for tool in tools:
            if not select(tool.get("workflow")):
                continue
            problems = []
            name = tool.get("name")
            if not isinstance(name, str) or not TOOL_NAME.match(name):
                problems.append(f"name {name!r} is not snake_case (^[a-z][a-z0-9_]{{2,63}}$)")
            problem, value = _resolve(export_for(tool.get("workflow")), tool.get("workflow"), tool.get("node"),
                                      tool.get("parameter"))
            text = value if problem is None and isinstance(value, str) else None
            if text is None and tool.get("file") and ctx.agent_dir is not None:
                path = ctx.agent_dir / str(tool["file"])
                if path.is_file():
                    text = path.read_text(encoding="utf-8", errors="replace")
            length = len(promptsmod.normalize(text)) if text is not None else 0
            if text is None:
                problems.append("no description found (" + (problem or "the value is not text") + ")")
            elif length < MIN_DESCRIPTION:
                problems.append(f"description has {length} characters; at least {MIN_DESCRIPTION} are needed")
            add("tools-described", tool.get("workflow"), tool.get("node"), not problems,
                (f"Tool {name!r}: " + "; ".join(problems) + ".") if problems else "")

        # irreversible-tools-gated
        for tool in tools:
            if tool.get("effect") != "irreversible" or not select(tool.get("workflow")):
                continue
            approval = tool.get("approval")
            kind = approval.get("kind") if isinstance(approval, dict) else None
            if kind == "human-review" and approval.get("node"):
                ok, detail = True, ""
            elif kind == "waived":
                ok = ctx.decision_exists(approval.get("decision"))
                detail = "" if ok else f"approval is waived by decision {approval.get('decision')!r}, which does not exist."
            else:
                ok, detail = False, "an irreversible tool declares no approval (human-review node or a waiver decision)."
            add("irreversible-tools-gated", tool.get("workflow"), tool.get("node"), ok,
                f"Tool {tool.get('name')!r}: {detail}" if detail else "")

        # agent-bounded
        controls = ai_decl.get("controls") if isinstance(ai_decl.get("controls"), dict) else {}
        ref = controls.get("max_iterations")
        if isinstance(ref, dict) and select(ref.get("workflow")):
            problem, value = _resolve(export_for(ref.get("workflow")), ref.get("workflow"), ref.get("node"),
                                      ref.get("parameter"))
            ok = problem is None and _is_number(value) and 1 <= value <= MAX_ITERATIONS
            detail = "" if ok else (f"ai.controls.max_iterations: {problem}." if problem else
                                    f"ai.controls.max_iterations is {value!r}; it must be a number from 1 to "
                                    f"{MAX_ITERATIONS}.")
            add("agent-bounded", ref.get("workflow"), ref.get("node"), ok, detail)

    if cf:
        # tenant-single-source
        tenant = _entry(agent, "tenant")
        if isinstance(tenant, dict) and select(tenant.get("workflow")):
            out.append(_tenant(tenant, agent, ctx, export_for, cf))
        door = _door(agent)
        if door and select(door.get("workflow")):
            out.append(_door_present(door, agent, ctx, export_for, cf))
            out.append(_door_isolates(door, export_for, cf))
    return out


def _tenant_value(agent: dict[str, Any], export_for: Callable[[Any], dict[str, Any] | None]) -> tuple[str | None, Any]:
    tenant = _entry(agent, "tenant")
    if not isinstance(tenant, dict):
        return "entry.tenant is not declared", None
    return _resolve(export_for(tenant.get("workflow")), tenant.get("workflow"), tenant.get("node"),
                    tenant.get("parameter"))


def _tenant(tenant: dict[str, Any], agent: dict[str, Any], ctx: LintContext,
            export_for: Callable[[Any], dict[str, Any] | None], cf: bool) -> dict[str, Any]:
    workflow, node_name = tenant.get("workflow"), tenant.get("node")
    problem, value = _tenant_value(agent, export_for)
    if problem:
        return _finding("tenant-single-source", workflow, node_name, False, f"entry.tenant: {problem}.", cf)
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return _finding("tenant-single-source", workflow, node_name, False, "entry.tenant is not a fixed value.", cf)
    text = str(value).strip()
    if len(text) < 4:
        return _finding("tenant-single-source", workflow, node_name, False,
                        f"entry.tenant has {len(text)} characters; at least 4 are needed to be unambiguous.", cf)
    others: list[str] = []
    exports = dict(ctx.exports)
    if workflow not in exports and export_for(workflow) is not None:
        exports[workflow] = export_for(workflow)
    for wkey, export in exports.items():
        for other in export.get("nodes") or []:
            if not isinstance(other, dict) or other.get("type") == "n8n-nodes-base.stickyNote":
                continue
            if wkey == workflow and other.get("name") == node_name:
                continue
            if any(isinstance(v, (str, int, float)) and not isinstance(v, bool) and text in str(v)
                   for _, _, v in _walk(_params(other))):
                others.append(f"{wkey}/{other.get('name')}")
    if others:
        return _finding("tenant-single-source", workflow, node_name, False,
                        "The tenant value also appears in " + ", ".join(others)
                        + ". Read it from the declared node only.", cf)
    return _finding("tenant-single-source", workflow, node_name, True, "", cf)


def _door_present(door: dict[str, Any], agent: dict[str, Any], ctx: LintContext,
                  export_for: Callable[[Any], dict[str, Any] | None], cf: bool) -> dict[str, Any]:
    workflow = door.get("workflow")
    export = export_for(workflow)
    graph = Graph.from_export(export) if export is not None else None
    problems = []
    if graph is None:
        problems.append(f"workflow {workflow!r} is not checked (no export, or role utility)")
    else:
        for field in ("trigger_node", "capture_node"):
            if door.get(field) not in graph:
                problems.append(f"{field} {door.get(field)!r} is missing from the workflow")
    if not str(door.get("protection") or "").strip():
        problems.append("protection is empty: say how the door is kept out of reach")
    door_tenant = str(door.get("tenant") or "").strip()
    if not door_tenant:
        problems.append("tenant is empty")
    else:
        problem, value = _tenant_value(agent, export_for)
        if problem is None and not isinstance(value, bool) and isinstance(value, (str, int, float)) \
                and str(value).strip() == door_tenant:
            problems.append("tenant equals the live tenant of entry.tenant: tests would write to production data")
    return _finding("test-door-present", workflow, door.get("trigger_node"), not problems,
                    ("Test door: " + "; ".join(problems) + ".") if problems else "", cf)


def _door_isolates(door: dict[str, Any], export_for: Callable[[Any], dict[str, Any] | None],
                   cf: bool) -> dict[str, Any]:
    workflow, trigger = door.get("workflow"), door.get("trigger_node")
    export = export_for(workflow)
    if export is None:
        return _finding("test-door-isolates", workflow, trigger, False,
                        f"Workflow {workflow!r} is not checked (no export, or role utility).", cf)
    graph = Graph.from_export(export)
    if trigger not in graph:
        return _finding("test-door-isolates", workflow, trigger, False,
                        f"The test-door trigger {trigger!r} is missing from the workflow.", cf)
    allowed: dict[str, int] = {}
    problems = []
    for gate in door.get("gates") or []:
        if not isinstance(gate, dict) or not isinstance(gate.get("test_output"), int):
            problems.append("a gate has no integer test_output")
            continue
        if gate.get("node") not in graph:
            problems.append(f"gate node {gate.get('node')!r} is missing")
            continue
        allowed[gate["node"]] = gate["test_output"]
    reach = graph.reachable(trigger, allowed_outputs=allowed)
    leaks = [n for n in door.get("live_only_nodes") or [] if n in reach]
    if leaks:
        problems.append("live-only node(s) reachable from the door: " + ", ".join(leaks))
    if door.get("capture_node") not in reach:
        problems.append(f"the capture node {door.get('capture_node')!r} is not reachable from the door")
    return _finding("test-door-isolates", workflow, trigger, not problems,
                    ("Test door does not isolate: " + "; ".join(problems) + ".") if problems else "", cf)


# ---------------------------------------------------------------------------
# Agent-level findings (workflow-independent rules and missing declarations)


def _agent_level(agent: dict[str, Any], ctx: LintContext, checked: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    ai, cf = scopes(agent)
    out: list[dict[str, Any]] = []
    ai_decl = _ai(agent)

    def add(rule: str, node: str | None, ok: bool, detail: str = "") -> None:
        out.append(_finding(rule, None, node, ok, detail, cf))

    # Declarations naming a workflow that was not checked.
    out += _declaration_rules(agent, ctx, lambda w: None, lambda w: w not in checked, cf, ai)

    graphs = {k: Graph.from_export(e) for k, e in checked.items()}
    if ai:
        if not promptsmod.declarations(agent):
            add("prompts-match-files", None, True, "No prompt or tool description is declared.")
        if not [p for p in ai_decl.get("prompts") or [] if isinstance(p, dict)]:
            add("static-system-prompt", None, True, "No prompt is declared.")
        tools = [t for t in ai_decl.get("tools") or [] if isinstance(t, dict)]
        if not tools:
            add("tools-described", None, True, "No tool is declared.")
        if not [t for t in tools if t.get("effect") == "irreversible"]:
            add("irreversible-tools-gated", None, True, "No irreversible tool is declared.")
        controls = ai_decl.get("controls") if isinstance(ai_decl.get("controls"), dict) else {}
        if not isinstance(controls.get("max_iterations"), dict):
            add("agent-bounded", None, False, "ai.controls.max_iterations is not declared: the agent's tool loop "
                "has no declared bound. Declare the pointer to its max-iterations parameter.")
        for name in _agent_nodes(agent):
            if not any(name in g for g in graphs.values()):
                add("agent-has-error-path", name, False, f"Declared agent node {name!r} is in no checked workflow.")
        memory = ai_decl.get("memory_node")
        if not isinstance(memory, str) or not memory:
            add("memory-declared", None, False, "ai.memory_node is not declared.")
        elif not any(memory in g for g in graphs.values()):
            add("memory-declared", memory, False, f"Declared memory node {memory!r} is in no checked workflow.")
    if cf:
        if not isinstance(_entry(agent, "tenant"), dict):
            add("tenant-single-source", None, False, "entry.tenant is not declared: the agent must take its tenant "
                "from one declared node.")
        if _door(agent) is None:
            add("test-door-present", None, False, "No test door is declared: behavior cannot be tested without "
                "touching the live channel.")
            add("test-door-isolates", None, False, "No test door is declared.")

    # base-scenarios-present
    archetype = agent.get("archetype")
    base = base_ids(ctx.templates, archetype) if ctx.templates and isinstance(archetype, str) else None
    if archetype == "other":
        base = base or []
    if base is None:
        add("base-scenarios-present", None, False,
            f"The base scenario list of archetype {archetype!r} was not found (templates/agent/{archetype}/base.json).")
    else:
        from .scenarios import base_coverage, list_scenarios

        folder = ctx.agent_dir
        scenarios = list_scenarios(folder) if folder is not None else []
        missing = base_coverage(scenarios, base, ctx.decisions())
        add("base-scenarios-present", None, not missing, "" if not missing else
            "Base scenarios with no active scenario and no waiver: " + ", ".join(missing) + ".")
    return out


# ---------------------------------------------------------------------------
# Entry points


def _merge(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """At most one finding per (rule, workflow, node): failures win, details are joined."""
    merged: dict[tuple[Any, Any, Any], dict[str, Any]] = {}
    for f in findings:
        key = (f["rule"], f["workflow"], f["node"])
        if key not in merged:
            merged[key] = dict(f)
            continue
        current = merged[key]
        current["pass"] = current["pass"] and f["pass"]
        details = [d for d in (current["detail"], f["detail"]) if d]
        current["detail"] = " ".join(dict.fromkeys(details))
    return list(merged.values())


def _sorted(findings: list[dict[str, Any]], agent: dict[str, Any]) -> list[dict[str, Any]]:
    order = {w.get("key"): i for i, w in enumerate(agent.get("workflows") or []) if isinstance(w, dict)}
    return sorted(_merge(findings), key=lambda f: (RULE_ORDER.get(f["rule"], 999),
                                                   order.get(f["workflow"], len(order)) if f["workflow"] else -1,
                                                   f["node"] is not None, str(f["node"] or "")))


def run_workflow(export: dict[str, Any], agent: dict[str, Any], ctx: Any) -> list[dict[str, Any]]:
    """Structure findings of one workflow (pure). Empty for a ``utility`` workflow.

    ``ctx`` (dict, object or :class:`LintContext`) carries ``client_dir``,
    ``templates`` and ``exports`` (the other exports of the agent, by key).
    Declarations made on this workflow are checked here; agent-level rules are
    added by :func:`run_agent`.
    """
    context = LintContext.coerce(ctx, agent)
    key = export.get("key")
    workflow = workflow_by_key(agent, key) if isinstance(key, str) else None
    role = (workflow or {}).get("role")
    if role == "utility":
        return []
    graph = Graph.from_export(export)
    ai, cf = scopes(agent)
    hook = bool(webhook_entries(graph, agent, key))
    findings = _workflow_rules(export, graph, agent, key, role, ai, cf, hook)
    if ai:
        findings += _node_rules(graph, agent, key, cf)

    def export_for(wkey: Any) -> dict[str, Any] | None:
        return export if wkey == key else context.exports.get(wkey)

    findings += _declaration_rules(agent, context, export_for, lambda w: w == key, cf, ai)
    return _sorted([f for f in findings if _applies(RULES[f["rule"]]["scope"], ai, cf, hook)], agent)


def checked_workflows(agent: dict[str, Any]) -> list[str]:
    """Keys of the agent's workflows the structure check runs on (every role except ``utility``)."""
    return [w["key"] for w in agent.get("workflows") or []
            if isinstance(w, dict) and w.get("key") and w.get("role") != "utility"]


def run_agent(client: Any, agent_slug: str, exports: dict[str, dict[str, Any]], templates: Any) -> list[dict[str, Any]]:
    """Every structure finding of an agent: each checked workflow that has an export, plus agent-level rules.

    ``client`` is a client object (``.dir``) or the client folder. A checked
    workflow with no export in ``exports`` is not evaluated (``run_job`` refuses
    to run without it).
    """
    client_dir = Path(getattr(client, "dir", client))
    agent = load_agent(client_dir, agent_slug)
    exports = {k: (e if e.get("key") == k else {**e, "key": k}) for k, e in (exports or {}).items()}
    ctx = LintContext(client_dir, Path(templates) if templates else None, exports, agent_slug)
    checked = {k: exports[k] for k in checked_workflows(agent) if k in exports}
    findings: list[dict[str, Any]] = []
    for export in checked.values():
        findings += run_workflow(export, agent, ctx)
    findings += _agent_level(agent, ctx, checked)
    return _sorted(findings, agent)


def _default_templates() -> Path:
    from .workspace import templates_root

    return templates_root(Path(__file__).resolve().parents[2])


def run_job(store: Any, job: Any, as_: str = "draft", templates: Any = None) -> dict[str, Any]:
    """The structure check of a job on its ``raw/export-<key>-<as>.json`` files.

    For ``as_="live"`` a workflow's live export is used when it exists and its
    draft export otherwise (the ``audit`` mode). A missing export is refused
    (exit 2) with the command to run. Returns ``{"findings", "errors", "warnings",
    "as", "exports"}``; ``errors`` and ``warnings`` count failing findings.
    """
    if as_ not in ("start", "draft", "live"):
        raise UsageError(f"Unknown export kind {as_!r}.", fix="Use start, draft or live.")
    if isinstance(job, str):
        job = store.load(store.resolve_id(job))
    slug = job.get("agent")
    if not slug:
        raise Refused(f"Job {job.get('id')} has no agent: there is nothing to check.",
                      fix="Attach one with `agentfactory job set <id> --agent <slug>`.")
    agent = load_agent(store.client.dir, slug)
    keys = checked_workflows(agent)
    if not keys:
        raise Refused(f"Agent {slug} has no bound workflow to check.",
                      fix="Bind its workflows with `agentfactory agent bind` first.")
    raw = store.job_dir(job["id"]) / "raw"
    exports: dict[str, dict[str, Any]] = {}
    sources: dict[str, str] = {}
    for key in keys:
        kind = "live" if as_ == "live" and (raw / f"export-{key}-live.json").is_file() else \
            ("draft" if as_ == "live" else as_)
        path = raw / f"export-{key}-{kind}.json"
        try:
            data = read_json(path)
        except FileNotFoundError as exc:
            raise Refused(f"No {kind} export of workflow {key!r} for job {job['id']}.",
                          fix=f"Run `agentfactory export take --job {job['id']} --as {kind}` first.") from exc
        except json.JSONDecodeError as exc:
            raise Refused(f"raw/export-{key}-{kind}.json of job {job['id']} is not valid JSON.",
                          fix=f"Run `agentfactory export take --job {job['id']} --as {kind}` again.") from exc
        if not isinstance(data, dict):
            raise Refused(f"raw/export-{key}-{kind}.json of job {job['id']} is not an export.",
                          fix=f"Run `agentfactory export take --job {job['id']} --as {kind}` again.")
        exports[key] = data
        sources[key] = f"raw/export-{key}-{kind}.json"
    findings = run_agent(store.client, slug, exports, templates or _default_templates())
    failing = [f for f in findings if not f["pass"]]
    return {"findings": findings, "errors": sum(1 for f in failing if f["severity"] == "error"),
            "warnings": sum(1 for f in failing if f["severity"] == "warning"), "as": as_, "exports": sources}


# ---------------------------------------------------------------------------
# Command


def register(sub: Any, common: Any) -> None:
    from .runtime import leaf

    p = leaf(sub, "lint", "Run the structure check on the exports of a job (SPEC 8.4).", common)
    p.add_argument("--job", required=True)
    p.add_argument("--as", dest="as_", default="draft", choices=("start", "draft", "live"))
    p.set_defaults(handler=_h_lint)


def _h_lint(ctx: Any) -> tuple[Any, int, str]:
    from . import debt
    from .jobs import JobStore

    store = JobStore(ctx.client, ctx.flows)
    job = store.load(store.resolve_id(ctx.args.job))
    result = run_job(store, job, ctx.args.as_, ctx.templates_root)
    findings = debt.mark_known(result["findings"], debt.load(ctx.client.dir, job["agent"]))
    known = sum(1 for f in findings if f["known"])
    payload = {"ok": True, "job": job["id"], "agent": job["agent"], **result, "findings": findings,
               "known": known, "new_errors": result["errors"] - known}
    message = (f"Structure check ({result['as']}): {result['errors']} error(s) ({known} known debt), "
               f"{result['warnings']} warning(s).")
    return payload, 0, message
