"""Business rules and decisions of a client (SPEC section 5.6).

Files numbered zero (``BR-000-*``, ``0000-*``) are templates: never counted,
validated or indexed.

API: :func:`list_rules`, :func:`rule_ids`, :func:`check`, :func:`write_index`,
:func:`list_decisions`, :func:`decision_ids`, :func:`decision_exists`,
:func:`norm_decision_id`.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from . import frontmatter, markdown
from .util import atomic_write_text, parse_date, read_text

RULE_FILE = re.compile(r"^(BR-(\d{3,}))-[a-z0-9][a-z0-9-]*\.md$")
DECISION_FILE = re.compile(r"^(\d{4})-[a-z0-9][a-z0-9-]*\.md$")
RULE_STATUSES = ("proposed", "active", "deprecated")
DECISION_STATUSES = ("proposed", "accepted", "superseded")
RULE_HEADINGS = ("Rule", "Rationale", "Examples", "Where it lives")
DECISION_HEADINGS = ("Context", "Decision", "Alternatives considered", "Consequences")


def norm_decision_id(value: Any) -> str | None:
    """``7``, ``"7"`` and ``"0007"`` -> ``"0007"``; other strings unchanged."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return f"{value:04d}"
    text = str(value).strip()
    return f"{int(text):04d}" if text.isdigit() else text or None


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _is_template(name: str) -> bool:
    return name.startswith("BR-000-") or name.startswith("0000-") or name.startswith("SC-000-")


def list_rules(client_dir: Path) -> list[dict[str, Any]]:
    """Every rule file (templates excluded), with its frontmatter and problems."""
    folder = Path(client_dir) / "rules"
    out: list[dict[str, Any]] = []
    if not folder.is_dir():
        return out
    seen: dict[str, str] = {}
    for path in sorted(folder.glob("*.md")):
        name = path.name
        if name == "INDEX.md" or _is_template(name):
            continue
        item: dict[str, Any] = {"file": f"rules/{name}", "problems": []}
        problems = item["problems"]
        match = RULE_FILE.match(name)
        if not match:
            problems.append("File name must be BR-<NNN>-<slug>.md")
        try:
            meta, body = frontmatter.parse(read_text(path))
        except frontmatter.FrontmatterError as exc:
            item.update(valid=False)
            problems.append(f"Invalid frontmatter: {exc}")
            out.append(item)
            continue
        meta = meta or {}
        rid = meta.get("id")
        item.update(id=rid, title=meta.get("title"), status=meta.get("status"), area=meta.get("area"),
                    agents=_as_list(meta.get("agents")), scenarios=_as_list(meta.get("scenarios")),
                    source=meta.get("source"),
                    last_reviewed=(d.isoformat() if (d := parse_date(meta.get("last_reviewed"))) else None))
        if not isinstance(rid, str) or not re.match(r"^BR-\d{3,}$", rid):
            problems.append("id must be BR-<NNN>")
        elif match and rid != match.group(1):
            problems.append(f"id {rid} does not match the file name")
        elif rid in seen:
            problems.append(f"id {rid} is also used by {seen[rid]}")
        else:
            seen[rid] = item["file"]
        if not isinstance(meta.get("title"), str) or not meta.get("title") or meta.get("title") == markdown.PLACEHOLDER:
            problems.append("title is missing")
        if meta.get("status") not in RULE_STATUSES:
            problems.append("status must be proposed, active or deprecated")
        if not isinstance(meta.get("agents", []), list):
            problems.append("agents must be a list")
        if not isinstance(meta.get("scenarios", []), list):
            problems.append("scenarios must be a list")
        found = markdown.sections(body)
        for heading in RULE_HEADINGS:
            if heading not in found:
                problems.append(f"Section '{heading}' is missing")
        if "Rule" in found and not markdown.meaningful(found["Rule"]):
            problems.append("Section 'Rule' is empty")
        item["valid"] = not problems
        item["enforced"] = bool(item["scenarios"])
        out.append(item)
    return out


def rule_ids(client_dir: Path) -> set[str]:
    return {r["id"] for r in list_rules(client_dir) if isinstance(r.get("id"), str)}


def check(client_dir: Path) -> dict[str, Any]:
    rules = list_rules(client_dir)
    problems = [{"file": r["file"], "problem": p} for r in rules for p in r["problems"]]
    unenforced = [r["id"] for r in rules if r.get("status") == "active" and not r.get("scenarios")]
    return {"valid": not problems, "rules": len(rules), "problems": problems, "unenforced": unenforced,
            "items": [{k: r.get(k) for k in ("id", "title", "status", "area", "agents", "scenarios", "file", "valid")}
                      for r in rules]}


def _cell(value: Any) -> str:
    if isinstance(value, list):
        value = ", ".join(str(v) for v in value)
    return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ")


def write_index(client_dir: Path) -> dict[str, Any]:
    """Regenerate ``rules/INDEX.md``: id, title, status, area, agents, enforced."""
    rules = list_rules(client_dir)
    lines = ["# Business rules", "", "<!-- Generated by `agentfactory rules index`. Do not edit by hand. -->", "",
             "| id | title | status | area | agents | enforced |", "|----|-------|--------|------|--------|----------|"]
    for rule in sorted(rules, key=lambda r: str(r.get("id") or r["file"])):
        lines.append("| " + " | ".join(_cell(x) for x in (
            rule.get("id") or rule["file"], rule.get("title"), rule.get("status"), rule.get("area"),
            rule.get("agents"), "yes" if rule.get("enforced") else "no")) + " |")
    path = Path(client_dir) / "rules" / "INDEX.md"
    atomic_write_text(path, "\n".join(lines) + "\n")
    return {"ok": True, "index": "rules/INDEX.md", "rules": len(rules),
            "invalid": [r["file"] for r in rules if not r.get("valid")]}


def list_decisions(client_dir: Path) -> list[dict[str, Any]]:
    """Every ADR (templates excluded): id, title, status, date, enforced_by, file, problems."""
    folder = Path(client_dir) / "decisions"
    out: list[dict[str, Any]] = []
    if not folder.is_dir():
        return out
    for path in sorted(folder.glob("*.md")):
        if _is_template(path.name) or path.name == "INDEX.md":
            continue
        match = DECISION_FILE.match(path.name)
        item: dict[str, Any] = {"file": f"decisions/{path.name}", "problems": [],
                                "file_id": match.group(1) if match else None}
        if not match:
            item["problems"].append("File name must be <NNNN>-<slug>.md")
        try:
            meta, body = frontmatter.parse(read_text(path))
        except frontmatter.FrontmatterError as exc:
            item["problems"].append(f"Invalid frontmatter: {exc}")
            item["id"] = item["file_id"]
            item["valid"] = False
            out.append(item)
            continue
        meta = meta or {}
        did = norm_decision_id(meta.get("id"))
        item.update(id=did or item["file_id"], title=meta.get("title"), status=meta.get("status"),
                    date=(d.isoformat() if (d := parse_date(meta.get("date"))) else None),
                    enforced_by=_as_list(meta.get("enforced_by")))
        if did is None:
            item["problems"].append("id is missing")
        elif match and did != match.group(1):
            item["problems"].append(f"id {did} does not match the file name")
        if meta.get("status") not in DECISION_STATUSES:
            item["problems"].append("status must be proposed, accepted or superseded")
        found = markdown.sections(body)
        for heading in DECISION_HEADINGS:
            if heading not in found:
                item["problems"].append(f"Section '{heading}' is missing")
        item["valid"] = not item["problems"]
        out.append(item)
    return out


def decision_ids(client_dir: Path) -> set[str]:
    return {d["id"] for d in list_decisions(client_dir) if d.get("id")}


def decision_exists(client_dir: Path, decision_id: Any) -> bool:
    did = norm_decision_id(decision_id)
    return bool(did) and did in decision_ids(client_dir)


def register(sub: Any, common: Any) -> None:
    from .runtime import group, leaf

    g = group(sub, "rules", "Business rules.", common)
    p = leaf(g, "index", "Regenerate rules/INDEX.md.", common)
    p.set_defaults(handler=_h_index)
    p = leaf(g, "check", "Validate rule files and list unenforced rules.", common)
    p.set_defaults(handler=_h_check)


def _h_index(ctx: Any) -> tuple[Any, int, str]:
    result = write_index(ctx.client.dir)
    return result, 0, f"Wrote {result['index']} ({result['rules']} rules)."


def _h_check(ctx: Any) -> tuple[Any, int, str]:
    result = check(ctx.client.dir)
    message = "Rules are valid." if result["valid"] else f"{len(result['problems'])} rule problem(s)."
    if result["unenforced"]:
        message += " Unenforced: " + ", ".join(result["unenforced"]) + "."
    return result, 0 if result["valid"] else 2, message

