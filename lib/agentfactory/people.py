"""Who approved: the names a client folder records for a person's approval (SPEC section 16).

The board masks every one of these names in its text, and a new job id never carries one. Sources, as
the engine writes them:

* ``jobs/*/job.json``: ``approval.by`` and ``settings_approval.by`` (``job approve``), and the notes of
  the ``approved`` and ``settings-approved`` history entries (:func:`approval_note`), which keep the name
  after a loop back to build clears ``approval``;
* ``events.jsonl``: those notes on their events, and every ``by`` in the ``record`` of a terminal line
  (the job and its exam, so a deleted job folder still counts);
* ``jobs/*/gate.json``, ``jobs/*/raw/exam-state.json`` and ``exam-baseline-state.json``: the ``by`` of
  each manual scenario result (``exam manual``);
* ``agents/*/releases.jsonl``: the ``approval.by`` of every release line (``deliver``, ``rollback``);
* ``agents/*/tests/judge-labels.jsonl``: the ``by`` of each owner label;
* ``project.json``: ``publish.approvers``.

Matching (:func:`pattern`): case-insensitive and accent-insensitive (a Latin letter matches its accented
forms, so ``Ramon`` matches ``Ramón`` and the other way round), on word boundaries; the full name and each
of its words of 3 letters or more.

API: :func:`approval_note`, :data:`APPROVED_BY`, :func:`collect`, :func:`pattern`.
"""

from __future__ import annotations

import functools
import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Iterable

#: The note ``job approve`` writes on the ``approved`` / ``settings-approved`` history entry.
APPROVAL_NOTES = {"delivery": "delivery approved by ", "settings": "settings change approved by "}
APPROVED_BY = re.compile(r"^(?:delivery|settings change) approved by (?P<name>.+)$")
APPROVAL_EVENTS = ("approved", "settings-approved")
EXAM_STATE_FILES = ("exam-state.json", "exam-baseline-state.json")
MIN_WORD = 3


def approval_note(scope: str, by: str) -> str:
    """The history note of an approval of ``scope`` (``delivery`` or ``settings``) by ``by``."""
    return APPROVAL_NOTES[scope] + by


def _json(path: Path) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def _jsonl(path: Path) -> list[Any]:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def _by_values(value: Any, into: set[str]) -> None:
    """Every string under a ``by`` key, at any depth."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "by" and isinstance(item, str):
                _add(item, into)
            else:
                _by_values(item, into)
    elif isinstance(value, list):
        for item in value:
            _by_values(item, into)


def _add(name: Any, into: set[str]) -> None:
    if isinstance(name, str):
        name = " ".join(name.split())
        if name:
            into.add(name)


def _from_note(entry: Any, into: set[str]) -> None:
    if isinstance(entry, dict) and entry.get("event") in APPROVAL_EVENTS and isinstance(entry.get("note"), str):
        match = APPROVED_BY.match(entry["note"].strip())
        if match:
            _add(match.group("name"), into)


def _job_folders(client_dir: Path) -> list[dict[str, Any]]:
    folder = client_dir / "jobs"
    if not folder.is_dir():
        return []
    out = []
    for job_dir in sorted(folder.iterdir()):
        job = _json(job_dir / "job.json") if job_dir.is_dir() else None
        if isinstance(job, dict):
            out.append(job)
    return out


def collect(client_dir: Path, project: dict[str, Any] | None = None,
            jobs: Iterable[dict[str, Any]] | None = None, events: Iterable[dict[str, Any]] | None = None) -> list[str]:
    """Every approver name the client folder records, sorted. ``jobs`` / ``events`` save a second read."""
    client_dir = Path(client_dir)
    names: set[str] = set()
    project = project if isinstance(project, dict) else _json(client_dir / "project.json")
    publish = project.get("publish") if isinstance(project, dict) else None
    if isinstance(publish, dict) and isinstance(publish.get("approvers"), list):
        for name in publish["approvers"]:
            _add(name, names)
    if jobs is None:
        job_list: list[Any] = _job_folders(client_dir)
    else:
        job_list = list(jobs.values() if isinstance(jobs, dict) else jobs)
    for job in job_list:
        if not isinstance(job, dict):
            continue
        _by_values({k: v for k, v in job.items() if k != "history"}, names)
        for entry in job.get("history") or []:
            _from_note(entry, names)
        job_id = job.get("id")
        if isinstance(job_id, str):
            job_dir = client_dir / "jobs" / job_id
            _by_values(_json(job_dir / "gate.json"), names)
            for name in EXAM_STATE_FILES:
                _by_values(_json(job_dir / "raw" / name), names)
    for line in events if events is not None else _jsonl(client_dir / "events.jsonl"):
        if isinstance(line, dict):
            _from_note(line, names)
            _by_values(line.get("record"), names)
    agents = client_dir / "agents"
    if agents.is_dir():
        for agent_dir in sorted(agents.iterdir()):
            if agent_dir.is_dir():
                _by_values(_jsonl(agent_dir / "releases.jsonl"), names)
                _by_values(_jsonl(agent_dir / "tests" / "judge-labels.jsonl"), names)
    return sorted(names)


@functools.lru_cache(maxsize=1)
def _letter_classes() -> dict[str, str]:
    """Each ASCII letter -> a character class of it and its accented Latin forms (lowercase)."""
    groups: dict[str, set[str]] = {}
    for code in range(0x00C0, 0x0250):
        char = chr(code)
        base = unicodedata.normalize("NFKD", char)[0].lower()
        if "a" <= base <= "z" and char.lower() != base:
            groups.setdefault(base, {base}).add(char.lower())
    return {base: "[" + "".join(sorted(chars)) + "]" for base, chars in groups.items()}


def _word_regex(word: str) -> str:
    classes = _letter_classes()
    out = []
    for char in word:
        base = unicodedata.normalize("NFKD", char)[0].lower() if char else char
        out.append(classes.get(base) or re.escape(char))
    return "".join(out)


def pattern(names: Iterable[str]) -> re.Pattern[str] | None:
    """One regex for every full name and every word of 3 letters or more; None when there is no name."""
    alternatives: set[str] = set()
    for name in names:
        words = re.findall(r"[^\W\d_]+", name or "")
        if not words:
            continue
        alternatives.add(r"[\W_]+".join(_word_regex(w) for w in words))
        alternatives.update(_word_regex(w) for w in words if len(w) >= MIN_WORD)
    if not alternatives:
        return None
    ordered = sorted(alternatives, key=lambda a: (-len(a), a))
    return re.compile(r"(?<!\w)(?:" + "|".join(ordered) + r")(?!\w)", re.IGNORECASE)
