"""The client's append-only event log ``events.jsonl`` (SPEC section 16).

One line per entry appended to any job's ``history``, written when the job is
saved. ``actor`` is ``"human"`` for approval entries. The line that takes a job
to a terminal status also carries ``record``: the final ``job.json`` plus the
``counts`` and ``exam`` blocks of its last ``gate.json`` (null when none).

API: :func:`event_line`, :func:`append_job_events`, :func:`read_events`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .util import append_jsonl, read_json, read_jsonl

HUMAN_EVENTS = ("approved", "settings-approved")
TERMINAL = ("done", "cancelled", "rejected", "split")


def event_line(client: str, job: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "v": 1, "at": entry.get("at"), "client": client, "agent": job.get("agent"), "job": job.get("id"),
        "type": job.get("type"), "title": job.get("title"), "event": entry.get("event"),
        "from": entry.get("from"), "to": entry.get("to"), "note": entry.get("note") or "",
        "actor": "human" if entry.get("event") in HUMAN_EVENTS else "agent",
        "stage": job.get("stage"), "status": job.get("status"), "risk": job.get("risk"),
    }


def _gate_blocks(job_dir: Path) -> dict[str, Any]:
    try:
        gate = read_json(Path(job_dir) / "gate.json")
    except (OSError, json.JSONDecodeError):
        gate = None
    gate = gate if isinstance(gate, dict) else {}
    return {"counts": gate.get("counts"), "exam": gate.get("exam")}


def append_job_events(events_path: Path, client: str, job: dict[str, Any], new_entries: list[dict[str, Any]],
                      previous_status: str | None, job_dir: Path) -> int:
    """Append one line per new history entry. Returns the number of lines written."""
    terminal_now = job.get("status") in TERMINAL and previous_status not in TERMINAL
    for index, entry in enumerate(new_entries):
        line = event_line(client, job, entry)
        if terminal_now and index == len(new_entries) - 1:
            line["record"] = {"job": job, **_gate_blocks(job_dir)}
        append_jsonl(events_path, line)
    return len(new_entries)


def read_events(events_path: Path) -> list[dict[str, Any]]:
    return [e for e in read_jsonl(events_path) if isinstance(e, dict)]
