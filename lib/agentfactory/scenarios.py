"""Scenario files ``agents/<agent>/tests/SC-<NNN>-<slug>.md`` (SPEC sections 5.8 and 5.9).

The parser reads the frontmatter, the ``Given`` prose, the ``When`` steps, the
``Then`` checks (with ``[turn N]`` scopes) and the ``Judge`` questions. HTML
comments are guidance and are removed before parsing. ``SC-000-*`` files are
templates and are ignored.

``scenarios check`` separates ``errors`` (format, grammar, broken links to rules
or decisions, base coverage; exit 2) from ``unresolved`` references (undeclared
tool or node names, missing fixtures), which never change the exit code because
scenarios are written before the build.

Parsed ``Then`` check::

    {"check": "replies_count", "value": "<=2", "parsed": {"op": "<=", "n": 2},
     "turn": 1 | None, "scope": "turn" | "any" | "all", "polarity": "positive" | "negative",
     "line": 14}

Unscoped positive checks hold in at least one step (``scope: any``), unscoped
negative ones in every step (``scope: all``). The limit checks (``replies_count``,
``max_tokens``, ``status``) also hold in every step when unscoped.

API: :func:`parse_text`, :func:`parse_file`, :func:`parse_then_line`,
:func:`list_scenarios`, :func:`check_agent`, :func:`unresolved`, :func:`base_coverage`,
:func:`known_node_names`, :data:`CHECKS`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from . import frontmatter, markdown
from .util import atomic_write_text, read_text

SCENARIO_FILE = re.compile(r"^(SC-(\d{3,}))-[a-z0-9][a-z0-9-]*\.md$")
SCENARIO_ID = re.compile(r"^SC-\d{3,}$")
RULE_ID = re.compile(r"^BR-\d{3,}$")
LEVELS = ("plumbing", "behavior", "manual")
STATUSES = ("draft", "active", "paused", "retired")
SECTIONS = ("Given", "When", "Then", "Judge")

#: check name -> (polarity, value kind)
CHECKS: dict[str, tuple[str, str]] = {
    "tool_called": ("positive", "name"), "tool_not_called": ("negative", "name"),
    "node_ran": ("positive", "name"), "node_not_ran": ("negative", "name"),
    "reply_contains": ("positive", "text"), "reply_not_contains": ("negative", "text"),
    "reply_matches": ("positive", "regex"), "reply_not_matches": ("negative", "regex"),
    "replies_count": ("positive", "count"),
    "node_output_contains": ("positive", "node_text"),
    "max_tokens": ("positive", "int"),
    "status": ("positive", "status"),
}

#: Checks that state a limit. Without a scope they must hold in every step:
#: "at least one step stayed under the limit" would prove nothing.
EVERY_STEP = frozenset({"replies_count", "max_tokens", "status"})

_TURN = re.compile(r"^\[\s*turn\s+(\d+)\s*\]\s*(.*)$", re.IGNORECASE)
_CHECK = re.compile(r"^([a-z_]+)\s*:\s*(.*)$")
_COUNT = re.compile(r"^(<=|>=|==|=)?\s*(\d+)$")
_BULLET = re.compile(r"^\s*[-*]\s+(.*)$")


def _quoted(text: str) -> tuple[str, str] | None:
    """Read a double-quoted string at the start of ``text``: (value, rest). None if not quoted."""
    text = text.lstrip()
    if not text.startswith('"'):
        return None
    out: list[str] = []
    index = 1
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text) and text[index + 1] in '"\\':
            out.append(text[index + 1])
            index += 2
            continue
        if char == '"':
            return "".join(out), text[index + 1:]
        out.append(char)
        index += 1
    return None


def parse_then_line(text: str) -> tuple[dict[str, Any] | None, str | None]:
    """Parse the text of one ``Then`` bullet (without the dash). Returns (check, error)."""
    raw = text.strip()
    turn = None
    match = _TURN.match(raw)
    if match:
        turn = int(match.group(1))
        raw = match.group(2).strip()
        if turn < 1:
            return None, "a [turn N] scope starts at 1"
    match = _CHECK.match(raw)
    if not match:
        return None, f"expected 'check: value', got {raw!r}"
    name, value = match.group(1), match.group(2).strip()
    if name not in CHECKS:
        return None, f"unknown check {name!r} (known: {', '.join(CHECKS)})"
    polarity, kind = CHECKS[name]
    parsed: dict[str, Any] = {}
    if not value:
        return None, f"{name} needs a value"
    if kind == "name":
        quoted = _quoted(value)
        if quoted is not None:
            if quoted[1].strip():
                return None, f"unexpected text after the quoted name: {quoted[1].strip()!r}"
            value = quoted[0]
        if not value.strip():
            return None, f"{name} needs a name"
        parsed["name"] = value
    elif kind == "text":
        quoted = _quoted(value)
        if quoted is None or quoted[1].strip():
            return None, f'{name} takes a quoted text: {name}: "..."'
        if not quoted[0].strip():
            return None, f"{name} has an empty text"
        parsed["text"] = quoted[0]
        value = quoted[0]
    elif kind == "regex":
        if not value.startswith("/") or value.rfind("/") == 0:
            return None, f"{name} takes a /regex/"
        end = value.rfind("/")
        flags = value[end + 1:].strip()
        if flags and flags != "i":
            return None, f"{name}: only the i flag is accepted (matching is always case-insensitive)"
        pattern = value[1:end]
        if not pattern:
            return None, f"{name} has an empty regex"
        try:
            re.compile(pattern, re.IGNORECASE)
        except re.error as exc:
            return None, f"{name}: invalid regex ({exc})"
        parsed["pattern"] = pattern
    elif kind == "count":
        m = _COUNT.match(value)
        if not m:
            return None, f"{name} takes N, <=N or >=N"
        op = m.group(1) or "=="
        parsed.update(op="==" if op == "=" else op, n=int(m.group(2)))
    elif kind == "node_text":
        first = _quoted(value)
        if first is None:
            return None, f'{name} takes "Node" => "text"'
        rest = first[1].strip()
        if not rest.startswith("=>"):
            return None, f'{name} takes "Node" => "text"'
        second = _quoted(rest[2:])
        if second is None or second[1].strip() or not first[0].strip() or not second[0]:
            return None, f'{name} takes "Node" => "text"'
        parsed.update(node=first[0], text=second[0])
    elif kind == "int":
        if not value.isdigit():
            return None, f"{name} takes a whole number"
        parsed["n"] = int(value)
    elif kind == "status":
        if value not in ("success", "error"):
            return None, f"{name} is success or error"
        parsed["status"] = value
    if turn is not None:
        scope = "turn"
    else:
        scope = "any" if polarity == "positive" and name not in EVERY_STEP else "all"
    return {"check": name, "value": value, "parsed": parsed, "turn": turn, "scope": scope,
            "polarity": polarity}, None


def _when_step(text: str) -> tuple[dict[str, Any] | None, str | None]:
    match = re.match(r"^(user|input|pin)\s*:\s*(.*)$", text.strip())
    if not match:
        return None, f"expected 'user: \"...\"', 'input: fixtures/<file>.json' or 'pin: fixtures/<file>.json', got {text.strip()!r}"
    kind, value = match.group(1), match.group(2).strip()
    if kind == "user":
        quoted = _quoted(value)
        if quoted is None or quoted[1].strip():
            return None, 'user takes one quoted message: user: "..."'
        return {"kind": "user", "value": quoted[0]}, None
    if not re.match(r"^fixtures/[^\s]+\.json$", value) or ".." in value.split("/"):
        return None, f"{kind} takes a path like fixtures/<file>.json"
    return {"kind": kind, "value": value}, None


def parse_text(text: str, filename: str = "SC-000-x.md") -> dict[str, Any]:
    """Parse a scenario's text. Problems are returned, never raised.

    Checks that need the client or agent (rule links, fixtures, declarations) are
    added by :func:`check_agent` and :func:`unresolved`; here every problem is a
    format or grammar error, except those listed under ``warnings``.
    """
    sc: dict[str, Any] = {"file": filename, "id": None, "title": None, "rules": [], "tags": [], "level": None,
                          "status": None, "base": None, "runs": None, "waived_by": None, "trigger": None,
                          "given": "", "when": [], "then": [], "judge": [], "errors": [], "warnings": []}
    errors, warnings = sc["errors"], sc["warnings"]

    def err(message: str, line: int | None = None) -> None:
        errors.append({"line": line, "message": message})

    match = SCENARIO_FILE.match(Path(filename).name)
    if not match:
        err("File name must be SC-<NNN>-<slug>.md")
    try:
        meta, body = frontmatter.parse(text)
    except frontmatter.FrontmatterError as exc:
        err(f"Invalid frontmatter: {exc.reason}", exc.line)
        return sc
    if meta is None:
        err("The file has no frontmatter", 1)
        return sc
    offset = frontmatter.body_offset(text)
    sid = meta.get("id")
    sc["id"] = sid
    if not isinstance(sid, str) or not SCENARIO_ID.match(sid):
        err("id must be SC-<NNN>")
    elif match and sid != match.group(1):
        err(f"id {sid} does not match the file name")
    title = meta.get("title")
    sc["title"] = title
    if not isinstance(title, str) or not title.strip():
        err("title is missing")
    for key in ("rules", "tags"):
        value = meta.get(key, [])
        if value is None:
            value = []
        if not isinstance(value, list):
            err(f"{key} must be an inline list")
            value = []
        sc[key] = [str(v) for v in value]
    for rid in sc["rules"]:
        if not RULE_ID.match(rid):
            err(f"rules: {rid!r} is not a rule id (BR-<NNN>)")
    sc["level"] = meta.get("level")
    if sc["level"] not in LEVELS:
        err("level must be plumbing, behavior or manual")
    sc["status"] = meta.get("status")
    if sc["status"] not in STATUSES:
        err("status must be draft, active, paused or retired")
    if meta.get("base") is not None:
        sc["base"] = str(meta["base"])
    runs = meta.get("runs")
    if runs is not None:
        if not isinstance(runs, int) or isinstance(runs, bool) or runs < 1:
            err("runs must be a positive whole number")
        else:
            sc["runs"] = runs
    if meta.get("waived_by") is not None:
        from .rules import norm_decision_id

        sc["waived_by"] = norm_decision_id(meta["waived_by"])
    if meta.get("trigger") is not None:
        sc["trigger"] = str(meta["trigger"])
        if sc["level"] != "plumbing":
            warnings.append({"line": None, "message": "trigger applies to plumbing scenarios only"})
    if sc["status"] == "paused" and not sc.get("waived_by"):
        err("A paused scenario needs waived_by: the accepted decision that paused it")
    known = {"id", "title", "rules", "tags", "level", "status", "base", "runs", "waived_by", "trigger"}
    for key in meta:
        if key not in known:
            warnings.append({"line": None, "message": f"unknown frontmatter key {key!r}"})

    spans = {heading: (start, lines) for heading, start, lines in markdown.section_spans(body)}
    for heading in SECTIONS[:3]:
        if heading not in spans:
            err(f"Section '{heading}' is missing")
    if "Given" in spans:
        sc["given"] = "\n".join(spans["Given"][1]).strip()

    def bullets(heading: str) -> list[tuple[int, str]]:
        if heading not in spans:
            return []
        start, lines = spans[heading]
        out = []
        for index, line in enumerate(lines):
            if not line.strip():
                continue
            number = offset + start + index
            bullet = _BULLET.match(line)
            if bullet:
                out.append((number, bullet.group(1)))
            else:
                out.append((number, "\0" + line.strip()))
        return out

    for number, item in bullets("When"):
        if item.startswith("\0"):
            err(f"When: unexpected line {item[1:]!r}; one step per line, as a list item", number)
            continue
        step, problem = _when_step(item)
        if problem:
            err(f"When: {problem}", number)
            continue
        step.update(n=len(sc["when"]) + 1, line=number)
        sc["when"].append(step)
    for number, item in bullets("Then"):
        if item.startswith("\0"):
            err(f"Then: unexpected line {item[1:]!r}; one check per line, as a list item", number)
            continue
        check, problem = parse_then_line(item)
        if problem:
            err(f"Then: {problem}", number)
            continue
        check["line"] = number
        sc["then"].append(check)
    for number, item in bullets("Judge"):
        if item.startswith("\0"):
            err(f"Judge: unexpected line {item[1:]!r}; one question per line, as a list item", number)
            continue
        sc["judge"].append({"q": len(sc["judge"]) + 1, "question": item.strip(), "line": number})

    level = sc["level"]
    for step in sc["when"]:
        if level == "plumbing" and step["kind"] != "pin":
            err(f"When: a plumbing scenario uses pin steps, not {step['kind']}", step["line"])
        if level in ("behavior", "manual") and step["kind"] == "pin":
            err(f"When: a {level} scenario uses user or input steps, not pin", step["line"])
    steps = len(sc["when"])
    for check in sc["then"]:
        if check["turn"] is not None and check["turn"] > steps:
            err(f"Then: [turn {check['turn']}] but the scenario has {steps} step(s)", check["line"])
    if level == "plumbing" and sc["judge"]:
        err("Judge: plumbing scenarios have no Judge questions")
    if sc["status"] == "active" and level in ("plumbing", "behavior"):
        if not sc["when"]:
            err("When: an active scenario needs at least one step")
        if level == "plumbing" and not sc["then"]:
            err("Then: an active plumbing scenario needs at least one check")
        if level == "behavior" and not sc["then"] and not sc["judge"]:
            err("Then: an active behavior scenario needs at least one check or Judge question")
    if sc["status"] == "active":
        placeholder = markdown.PLACEHOLDER
        texts = [s["value"] for s in sc["when"]] + [c["value"] for c in sc["then"]] + [q["question"] for q in sc["judge"]]
        if any(placeholder in str(t) for t in texts) or sc["given"].strip() == placeholder:
            err(f"An active scenario still holds the {placeholder} placeholder")
    return sc


def parse_file(path: Path) -> dict[str, Any]:
    return parse_text(read_text(path), Path(path).name)


def scenario_files(agent_dir: Path) -> list[Path]:
    folder = Path(agent_dir) / "tests"
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.glob("SC-*.md") if not p.name.startswith("SC-000-"))


def list_scenarios(agent_dir: Path) -> list[dict[str, Any]]:
    """Parsed scenarios of an agent (templates excluded), each with ``file`` = ``tests/<name>``."""
    out = []
    for path in scenario_files(agent_dir):
        sc = parse_file(path)
        sc["file"] = f"tests/{path.name}"
        out.append(sc)
    return out


def base_coverage(scenarios: list[dict[str, Any]], base: list[str], decisions: set[str]) -> list[str]:
    """Base ids with no ``active`` scenario and no scenario waived by an existing decision."""
    missing = []
    for bid in base:
        covered = any(sc.get("base") == bid and (
            sc.get("status") == "active" or (sc.get("waived_by") and sc["waived_by"] in decisions))
            for sc in scenarios)
        if not covered:
            missing.append(bid)
    return missing


def known_node_names(ws: Any, agent: dict[str, Any]) -> set[str] | None:
    """Node names from the newest ``full`` capture of each bound workflow (None when none exists)."""
    from . import captures

    names: set[str] = set()
    found = False
    for wf in agent.get("workflows") or []:
        if not isinstance(wf, dict) or not wf.get("id"):
            continue
        ref = captures.newest(ws, tool="get_workflow_details", key=wf["id"],
                              where=lambda r: r.ok and (r.input.get("detailLevel") in (None, "full")))
        workflow = captures.response_workflow(ref) if ref else None
        if workflow and isinstance(workflow.get("nodes"), list):
            found = True
            names |= {n.get("name") for n in workflow["nodes"] if isinstance(n, dict) and n.get("name")}
    return names if found else None


def unresolved(sc: dict[str, Any], agent_dir: Path, agent: dict[str, Any] | None,
               known_nodes: set[str] | None = None) -> list[dict[str, Any]]:
    """References of one parsed scenario that cannot be resolved yet.

    A tool name not declared in ``agent.json`` ``ai.tools``, a node name absent
    from the newest capture of the agent's workflows (checked only when
    ``known_nodes`` is given), a fixture file that does not exist. Each item:
    ``{"scenario", "check", "name", "line"}`` (``check`` is the Then check, or
    ``input`` / ``pin`` for fixtures). ``exam plan`` refuses such scenarios.
    """
    tools = {t.get("name") for t in ((agent or {}).get("ai") or {}).get("tools") or [] if isinstance(t, dict)}
    out: list[dict[str, Any]] = []
    for step in sc.get("when") or []:
        if step["kind"] in ("input", "pin") and not (Path(agent_dir) / "tests" / step["value"]).is_file():
            out.append({"scenario": sc.get("id"), "check": step["kind"], "name": step["value"], "line": step.get("line")})
    for check in sc.get("then") or []:
        name = check["check"]
        parsed = check.get("parsed") or {}
        if name in ("tool_called", "tool_not_called") and parsed.get("name") not in tools:
            out.append({"scenario": sc.get("id"), "check": name, "name": parsed.get("name"), "line": check.get("line")})
        node = parsed.get("node") or (parsed.get("name") if name in ("node_ran", "node_not_ran") else None)
        if node and known_nodes is not None and node not in known_nodes:
            out.append({"scenario": sc.get("id"), "check": name, "name": node, "line": check.get("line")})
    return out


def check_agent(client_dir: Path, agent_slug: str, agent: dict[str, Any] | None, base: list[str] | None,
                known_nodes: set[str] | None = None) -> dict[str, Any]:
    """``scenarios check``.

    ``errors`` (exit 2): format, frontmatter, grammar, links to rules or decisions
    that do not exist, invalid fixture JSON, repeated ids, base coverage.
    ``unresolved`` (never changes the exit code): see :func:`unresolved`.
    ``warnings``: informational.
    """
    from .agents import load_debt
    from .rules import decision_ids, rule_ids

    folder = Path(client_dir) / "agents" / agent_slug
    scenarios = list_scenarios(folder)
    rules = rule_ids(client_dir)
    decisions = decision_ids(client_dir)
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []
    seen: dict[str, str] = {}
    for sc in scenarios:
        file = sc["file"]
        for problem in sc["errors"]:
            errors.append({"file": file, **problem})
        for problem in sc["warnings"]:
            warnings.append({"file": file, **problem})
        if sc["id"]:
            if sc["id"] in seen:
                errors.append({"file": file, "line": None, "message": f"id {sc['id']} is also used by {seen[sc['id']]}"})
            else:
                seen[sc["id"]] = file
        for rid in sc["rules"]:
            if RULE_ID.match(rid) and rid not in rules:
                errors.append({"file": file, "line": None, "message": f"rules: {rid} does not exist in rules/"})
        if sc["waived_by"] and sc["waived_by"] not in decisions:
            errors.append({"file": file, "line": None,
                           "message": f"waived_by: decision {sc['waived_by']} does not exist in decisions/"})
        if sc["base"] and base is not None and sc["base"] not in base:
            warnings.append({"file": file, "line": None,
                             "message": f"base: {sc['base']!r} is not a base scenario of the archetype"})
        for step in sc["when"]:
            target = folder / "tests" / step["value"]
            if step["kind"] in ("input", "pin") and target.is_file():
                try:
                    json.loads(read_text(target))
                except json.JSONDecodeError as exc:
                    errors.append({"file": file, "line": step["line"],
                                   "message": f"When: fixture {step['value']} is not valid JSON ({exc.msg})"})
        if sc["status"] not in ("retired", "paused"):
            for item in unresolved(sc, folder, agent, known_nodes):
                pending.append({"file": file, **item})
    base_missing = base_coverage(scenarios, base or [], decisions) if base else []
    # Base coverage the agent's debt.json already records (an adoption leaves it) is known, not an error (SPEC 5.8).
    recorded = any(isinstance(f, dict) and f.get("rule") == "base-scenarios-present"
                   for f in (load_debt(client_dir, agent_slug).get("findings") or []))
    known: list[dict[str, Any]] = []
    for bid in base_missing:
        problem = {"file": None, "line": None,
                   "message": f"base scenario {bid!r} has no active scenario and is not waived by an existing decision"}
        if recorded:
            known.append({**problem, "message": problem["message"] + " (known debt: base-scenarios-present)"})
        else:
            errors.append(problem)
    if base is None:
        warnings.append({"file": None, "line": None,
                         "message": "base.json for the archetype was not found: base coverage not checked"})
    counts = {status: sum(1 for s in scenarios if s["status"] == status) for status in STATUSES}
    return {"valid": not errors, "agent": agent_slug, "scenarios": len(scenarios), "counts": counts,
            "errors": errors, "known": known, "unresolved": pending, "warnings": warnings, "base_ids": base or [],
            "base_missing": base_missing}


def _summary(sc: dict[str, Any]) -> dict[str, Any]:
    return {k: sc.get(k) for k in ("id", "title", "level", "status", "tags", "rules", "base", "runs", "waived_by", "file")} | {
        "steps": len(sc["when"]), "checks": len(sc["then"]), "judge": len(sc["judge"]), "valid": not sc["errors"]}


def register(sub: Any, common: Any) -> None:
    from .runtime import group, leaf

    g = group(sub, "scenarios", "Scenario files of an agent.", common)
    p = leaf(g, "list", "List the agent's scenarios.", common)
    p.add_argument("--agent", required=True)
    p.set_defaults(handler=_h_list)
    p = leaf(g, "check", "Validate format, grammar, links to rules and base coverage.", common)
    p.add_argument("--agent", required=True)
    p.set_defaults(handler=_h_check)
    p = leaf(g, "pause", "Stop running a scenario, under an accepted decision of the owner.", common)
    p.add_argument("--agent", required=True)
    p.add_argument("--scenario", required=True)
    p.add_argument("--decision", required=True, help="The accepted decision that paused it.")
    p.set_defaults(handler=_h_pause)
    p = leaf(g, "resume", "Run a paused scenario again.", common)
    p.add_argument("--agent", required=True)
    p.add_argument("--scenario", required=True)
    p.set_defaults(handler=_h_resume)


def _find(client_dir: Path, agent_slug: str, scenario_id: str) -> tuple[Path, dict[str, Any]]:
    from .errors import Refused

    folder = Path(client_dir) / "agents" / agent_slug
    for path in scenario_files(folder):
        sc = parse_file(path)
        if sc.get("id") == scenario_id:
            return path, sc
    raise Refused(f"Agent {agent_slug} has no scenario {scenario_id}.", fix="Read `agentfactory scenarios list --agent "
                                                                          f"{agent_slug}`.")


def _running_exam(client: Any) -> str | None:
    """The id of a job of the client whose exam has begun and not ended (and is not void)."""
    folder = Path(client.dir) / "jobs"
    if not folder.is_dir():
        return None
    for job in sorted(folder.iterdir()):
        try:
            state = json.loads(read_text(job / "raw" / "exam-state.json"))
        except (OSError, ValueError):
            continue
        if isinstance(state, dict) and state.get("begun_at") and not state.get("ended_at") and not state.get("void"):
            return job.name
    return None


def pause(client: Any, agent_slug: str, scenario_id: str, decision: Any) -> dict[str, Any]:
    """``scenarios pause``: ``status: paused`` and ``waived_by: <decision>``, only under an accepted decision."""
    from .errors import Refused
    from .rules import list_decisions, norm_decision_id

    path, sc = _find(client.dir, agent_slug, scenario_id)
    did = norm_decision_id(decision)
    found = next((d for d in list_decisions(client.dir) if d.get("id") == did), None)
    if found is None:
        raise Refused(f"Decision {decision} does not exist in decisions/.",
                      fix="Pausing a scenario is the owner's decision: file it first (the `decision` flow).")
    if found.get("status") != "accepted":
        raise Refused(f"Decision {did} is {found.get('status')}, not accepted.",
                      fix="The owner accepts the decision first; then pause the scenario.")
    if sc["status"] == "paused":
        raise Refused(f"{scenario_id} is already paused (decision {sc.get('waived_by')}).")
    if sc["status"] not in ("active", "draft"):
        raise Refused(f"{scenario_id} is {sc['status']}; only an active or draft scenario can be paused.")
    if sc.get("waived_by"):
        raise Refused(f"{scenario_id} is already waived by decision {sc['waived_by']}; there is nothing to pause.")
    running = _running_exam(client)
    if running:
        raise Refused(f"Job {running} has an exam running: pausing a scenario changes what it judges.",
                      fix=f"Let it end (`agentfactory exam end --job {running}`) or void it, then pause.")
    atomic_write_text(path, frontmatter.update(read_text(path), {"status": "paused", "waived_by": did}))
    return {"ok": True, "scenario": scenario_id, "status": "paused", "decision": did,
            "file": f"agents/{agent_slug}/tests/{path.name}"}


def resume(client: Any, agent_slug: str, scenario_id: str) -> dict[str, Any]:
    """``scenarios resume``: a paused scenario is ``active`` again and the waiver is removed."""
    from .errors import Refused

    path, sc = _find(client.dir, agent_slug, scenario_id)
    if sc["status"] != "paused":
        raise Refused(f"{scenario_id} is {sc['status']}, not paused.")
    atomic_write_text(path, frontmatter.update(read_text(path), {"status": "active", "waived_by": None}))
    return {"ok": True, "scenario": scenario_id, "status": "active", "file": f"agents/{agent_slug}/tests/{path.name}"}


def paused_scenarios(client_dir: Path, agent_slug: str) -> list[dict[str, Any]]:
    """The paused scenarios of an agent: ``{"id", "title", "decision"}`` (the gate warns about every one)."""
    out = []
    for sc in list_scenarios(Path(client_dir) / "agents" / agent_slug):
        if sc.get("status") == "paused" and sc.get("id"):
            out.append({"id": sc["id"], "title": sc.get("title"), "decision": sc.get("waived_by")})
    return out


def _h_pause(ctx: Any) -> tuple[Any, int, str]:
    from .agents import load_agent

    a = ctx.args
    load_agent(ctx.client.dir, a.agent)
    out = pause(ctx.client, a.agent, a.scenario, a.decision)
    return out, 0, f"{a.scenario} is paused under decision {out['decision']}: it is no longer watched until it is resumed."


def _h_resume(ctx: Any) -> tuple[Any, int, str]:
    from .agents import load_agent

    a = ctx.args
    load_agent(ctx.client.dir, a.agent)
    out = resume(ctx.client, a.agent, a.scenario)
    return out, 0, f"{a.scenario} runs again."


def _h_list(ctx: Any) -> tuple[Any, int, str]:
    from .agents import load_agent

    client = ctx.client
    load_agent(client.dir, ctx.args.agent)
    items = [_summary(sc) for sc in list_scenarios(client.dir / "agents" / ctx.args.agent)]
    return {"agent": ctx.args.agent, "scenarios": items}, 0, ""


def _h_check(ctx: Any) -> tuple[Any, int, str]:
    from .agents import base_ids, load_agent

    client = ctx.client
    agent = load_agent(client.dir, ctx.args.agent)
    base = base_ids(ctx.templates_root, str(agent.get("archetype")))
    result = check_agent(client.dir, ctx.args.agent, agent, base, known_node_names(ctx.workspace, agent))
    message = "Scenarios are valid." if result["valid"] else f"{len(result['errors'])} scenario error(s)."
    if result["unresolved"]:
        message += f" {len(result['unresolved'])} unresolved reference(s)."
    return result, 0 if result["valid"] else 2, message
