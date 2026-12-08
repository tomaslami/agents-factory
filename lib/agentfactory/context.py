"""The client brief in ``context/`` (SPEC section 5.5): status and ``touch``.

A section counts as filled when, after removing HTML comments, it has text
other than ``_TODO_``. An empty section whose heading matches an entry of the
frontmatter ``unknown`` list counts as answered (match: the normalized entry
equals, or is contained in, the normalized heading).

API: :data:`CONTEXT_TYPES`, :data:`REQUIRED_HEADINGS`, :func:`evaluate`,
:func:`status_report`, :func:`touch`.
"""

from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path
from typing import Any

from . import frontmatter, markdown
from .errors import Refused, UsageError
from .util import atomic_write_text, parse_date, read_text, today

CONTEXT_TYPES = ("business", "audience", "operations", "systems", "voice", "status", "glossary")
REQUIRED_HEADINGS: dict[str, tuple[str, ...]] = {
    "business": ("What it is", "What it sells", "Who buys", "Value proposition and alternatives",
                 "Pricing and commercial policy", "Goals and key metrics", "Constraints and non-negotiables",
                 "Out of scope"),
    "audience": ("Who writes", "What they ask", "Objections and sensitive topics", "How they write"),
    "operations": ("Hours and availability", "Team and roles", "Handoff to a person", "Processes worth automating",
                   "Response times and commitments"),
    "systems": ("Where data lives", "Channels and their status", "Credentials present in n8n",
                "Integrations and limits"),
    "voice": ("Persona", "Tone", "Vocabulary", "Always and never", "Example replies"),
    "status": ("What is live today", "Known problems", "Current priorities"),
    "glossary": ("Terms",),
}
STATUSES = ("draft", "confirmed")
SOURCES = ("owner", "inferred", "mixed")


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^0-9a-z]+", " ", str(text).lower()).split())


def _is_unknown(heading: str, unknown: list[Any]) -> bool:
    target = _norm(heading)
    for entry in unknown:
        value = _norm(entry)
        if value and (value == target or value in target):
            return True
    return False


def context_path(client_dir: Path, key: str) -> Path:
    return Path(client_dir) / "context" / f"{key}.md"


def evaluate(client_dir: Path, key: str, project: dict[str, Any] | None = None,
             day: _dt.date | None = None) -> dict[str, Any]:
    """Status of one context file: ``present`` | ``partial`` | ``draft`` | ``stale`` | ``missing``.

    Precedence when several apply: missing, partial, draft, stale. ``problems``
    lists every finding; ``flags`` holds draft/stale even when partial wins.
    """
    if key not in CONTEXT_TYPES:
        raise UsageError(f"Unknown context key {key!r}.", fix="Use one of: " + ", ".join(CONTEXT_TYPES) + ".")
    day = day or today()
    path = context_path(client_dir, key)
    item: dict[str, Any] = {"key": key, "path": f"context/{key}.md", "status": "missing", "problems": [],
                            "flags": [], "last_reviewed": None, "unknown": [], "empty_sections": []}
    if not path.is_file():
        item["problems"].append(f"context/{key}.md does not exist")
        return item
    try:
        meta, body = frontmatter.parse(read_text(path))
    except frontmatter.FrontmatterError as exc:
        item["status"] = "partial"
        item["problems"].append(f"Invalid frontmatter: {exc}")
        return item
    meta = meta or {}
    problems = item["problems"]
    if meta.get("type") not in (None, key):
        problems.append(f"Frontmatter type is {meta.get('type')!r}, expected {key!r}")
    if meta.get("status") not in STATUSES:
        problems.append("Frontmatter status must be draft or confirmed")
    if meta.get("source") is not None and meta.get("source") not in SOURCES:
        problems.append("Frontmatter source must be owner, inferred or mixed")
    unknown = meta.get("unknown") or []
    if not isinstance(unknown, list):
        unknown = [unknown]
    item["unknown"] = unknown
    reviewed = parse_date(meta.get("last_reviewed"))
    item["last_reviewed"] = reviewed.isoformat() if reviewed else None
    found = markdown.sections(body)
    partial = False
    for heading in REQUIRED_HEADINGS[key]:
        if heading not in found:
            problems.append(f"Section '{heading}' is missing")
            partial = True
        elif not markdown.meaningful(found[heading]) and not _is_unknown(heading, unknown):
            problems.append(f"Section '{heading}' is empty")
            item["empty_sections"].append(heading)
            partial = True
    if meta.get("status") not in STATUSES:
        partial = True
    if meta.get("status") == "draft":
        item["flags"].append("draft")
    limit = ((project or {}).get("review_after_days") or {}).get(key)
    if isinstance(limit, int) and not isinstance(limit, bool):
        if reviewed is None:
            item["flags"].append("stale")
            problems.append("last_reviewed is not set")
        elif (day - reviewed).days > limit:
            item["flags"].append("stale")
            problems.append(f"Last reviewed {reviewed.isoformat()}, more than {limit} days ago")
    if partial:
        item["status"] = "partial"
    elif "draft" in item["flags"]:
        item["status"] = "draft"
        problems.append("Not confirmed by the owner (status: draft)")
    elif "stale" in item["flags"]:
        item["status"] = "stale"
    else:
        item["status"] = "present"
    return item


def status_report(client: Any, day: _dt.date | None = None) -> dict[str, Any]:
    project = client.project
    items = [evaluate(client.dir, key, project, day) for key in CONTEXT_TYPES]
    return {"client": client.slug, "items": items,
            "complete": all(item["status"] == "present" for item in items)}


def touch(client: Any, key: str, confirm: bool = False, day: _dt.date | None = None) -> dict[str, Any]:
    """Set ``last_reviewed`` to today (and ``status: confirmed`` with ``confirm``)."""
    if key not in CONTEXT_TYPES:
        raise UsageError(f"Unknown context key {key!r}.", fix="Use one of: " + ", ".join(CONTEXT_TYPES) + ".")
    path = context_path(client.dir, key)
    if not path.is_file():
        raise Refused(f"context/{key}.md does not exist.", fix="Write it first (copy it from templates/client/context/).")
    day = day or today()
    updates: dict[str, Any] = {"last_reviewed": day}
    if confirm:
        updates["status"] = "confirmed"
    try:
        text = frontmatter.update(read_text(path), updates)
    except frontmatter.FrontmatterError as exc:
        raise Refused(f"context/{key}.md has no valid frontmatter: {exc}") from exc
    atomic_write_text(path, text)
    return {"ok": True, "key": key, "path": f"context/{key}.md", "last_reviewed": day.isoformat(),
            "status": "confirmed" if confirm else (frontmatter.parse(text)[0] or {}).get("status")}


def register(sub: Any, common: Any) -> None:
    from .runtime import group, leaf

    g = group(sub, "context", "The client brief.", common)
    p = leaf(g, "status", "Show the status of every context file.", common)
    p.set_defaults(handler=lambda c: (status_report(c.client), 0, ""))
    p = leaf(g, "touch", "Set last_reviewed to today (and status: confirmed with --confirm).", common)
    p.add_argument("key", choices=CONTEXT_TYPES)
    p.add_argument("--confirm", action="store_true")
    p.set_defaults(handler=_h_touch)


def _h_touch(ctx: Any) -> tuple[Any, int, str]:
    result = touch(ctx.client, ctx.args.key, ctx.args.confirm)
    return result, 0, f"{result['path']}: last_reviewed {result['last_reviewed']}."
