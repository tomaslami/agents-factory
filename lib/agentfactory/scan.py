"""Secret and personal-data scan (SPEC section 10). Patterns: ``scan_patterns.json``.

Findings report file, line and pattern name, **never the matched value**.

* Secrets block ``checkpoint`` and fail the ``no-secrets`` structure rule.
* Personal data (phone numbers, e-mail addresses) are warnings, except in
  ``context/business.md``, ``context/operations.md`` and ``go-live.md``. An e-mail
  address at a reserved example domain (RFC 2606: ``example.com``/``.net``/``.org``,
  ``.example``, ``.test``, ``.invalid``, ``.localhost``) is invented by definition and
  is not a finding (the pattern's ``except``).

The scan reads every text file of a client folder except ``jobs/*/raw/`` (not
committed) and binary or very large files.

API: :func:`load_patterns`, :func:`scan_text`, :func:`scan_value` (for lint:
one parameter value and its key), :func:`mask` (replace URLs and every match in
a text: the board and job ids use it), :func:`scan_client`.
"""

from __future__ import annotations

import functools
import json
import re
from pathlib import Path
from typing import Any

from .globs import match_any
from .util import posix, walk_files

PATTERNS_FILE = Path(__file__).with_name("scan_patterns.json")
MAX_BYTES = 2 * 1024 * 1024
#: A web address anywhere in a text (masked with the scan's matches).
URL = re.compile(r"https?://[^\s<>\"'`]+", re.IGNORECASE)


@functools.lru_cache(maxsize=4)
def load_patterns(path: str | None = None) -> dict[str, Any]:
    with open(path or PATTERNS_FILE, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    compiled = {
        "secrets": [(p["name"], re.compile(p["regex"])) for p in data.get("secrets", [])],
        "personal": [(p["name"], re.compile(p["regex"]), re.compile(p["except"]) if p.get("except") else None)
                     for p in data.get("personal", [])],
        "personal_allowed": list(data.get("personal_allowed", [])),
    }
    keys = data.get("secret_keys") or {}
    compiled["key_name"] = keys.get("name", "secret-under-key")
    compiled["key_words"] = [w.lower() for w in keys.get("key_words", [])]
    compiled["key_value"] = re.compile(keys.get("value_regex", "^$"))
    compiled["key_line"] = re.compile(keys.get("line_regex", "(?!)"), re.IGNORECASE)
    return compiled


def scan_text(text: str, personal: bool = True) -> list[dict[str, Any]]:
    """Findings in a text: ``{"line", "pattern", "kind"}`` (kind ``secret`` or ``personal``)."""
    patterns = load_patterns()
    findings: list[dict[str, Any]] = []
    for number, line in enumerate(text.replace("\r\n", "\n").split("\n"), start=1):
        for name, regex in patterns["secrets"]:
            if regex.search(line):
                findings.append({"line": number, "pattern": name, "kind": "secret"})
        if patterns["key_line"].search(line):
            findings.append({"line": number, "pattern": patterns["key_name"], "kind": "secret"})
        if personal:
            for name, regex, exempt in patterns["personal"]:
                if any(not (exempt and exempt.search(m.group(0))) for m in regex.finditer(line)):
                    findings.append({"line": number, "pattern": name, "kind": "personal"})
    return findings


def mask(text: str, replacement: str) -> str:
    """``text`` with every URL, secret, secret-under-key line and personal datum replaced."""
    patterns = load_patterns()
    text = URL.sub(replacement, text)
    for _name, regex in patterns["secrets"]:
        text = regex.sub(replacement, text)
    text = patterns["key_line"].sub(replacement, text)
    for _name, regex, _exempt in patterns["personal"]:
        text = regex.sub(replacement, text)
    return text


def scan_value(key: str | None, value: Any) -> list[str]:
    """Secret pattern names matched by one parameter value (and its key name)."""
    if not isinstance(value, str) or not value:
        return []
    patterns = load_patterns()
    hits = [name for name, regex in patterns["secrets"] if regex.search(value)]
    if key and any(word in key.lower() for word in patterns["key_words"]) and patterns["key_value"].match(value.strip()):
        hits.append(patterns["key_name"])
    return hits


def _is_text(data: bytes) -> bool:
    return b"\x00" not in data[:8192]


def personal_by_file(personal: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Personal-data warnings grouped by file: ``{"file", "count", "patterns"}``, files in order."""
    grouped: dict[str, dict[str, Any]] = {}
    for finding in personal:
        item = grouped.setdefault(finding["file"], {"file": finding["file"], "count": 0, "patterns": []})
        item["count"] += 1
        if finding["pattern"] not in item["patterns"]:
            item["patterns"].append(finding["pattern"])
    return [grouped[name] for name in sorted(grouped)]


def scan_client(client_dir: Path) -> dict[str, Any]:
    client_dir = Path(client_dir)
    patterns = load_patterns()
    secrets: list[dict[str, Any]] = []
    personal: list[dict[str, Any]] = []
    raw_dirs = tuple(f"jobs/{p.name}/raw" for p in (client_dir / "jobs").glob("*") if p.is_dir())
    scanned = 0
    for path in walk_files(client_dir, skip_dirs=raw_dirs):
        relative = posix(path.relative_to(client_dir))
        try:
            if path.stat().st_size > MAX_BYTES:
                continue
            data = path.read_bytes()
        except OSError:
            continue
        if not _is_text(data):
            continue
        scanned += 1
        allowed = match_any(relative, patterns["personal_allowed"]) or relative.endswith("go-live.md")
        for finding in scan_text(data.decode("utf-8", errors="replace"), personal=not allowed):
            entry = {"file": relative, **finding}
            (secrets if finding["kind"] == "secret" else personal).append(entry)
    return {"client": client_dir.name, "files_scanned": scanned, "secrets": secrets, "personal": personal,
            "personal_files": personal_by_file(personal), "clean": not secrets}


def register(sub: Any, common: Any) -> None:
    from .runtime import leaf

    p = leaf(sub, "scan", "Scan the client folder for secrets and personal data.", common)
    p.set_defaults(handler=_h_scan)


def _h_scan(ctx: Any) -> tuple[Any, int, str]:
    result = scan_client(ctx.client.dir)
    message = (f"Scan: {len(result['secrets'])} secret finding(s), {len(result['personal'])} personal-data warning(s) "
               f"in {len(result['personal_files'])} file(s)."
               if result["secrets"] or result["personal"] else "Scan: clean.")
    return result, 0 if result["clean"] else 2, message
