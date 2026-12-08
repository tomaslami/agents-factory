"""The file baseline of a job: ``jobs/<id>/raw/baseline-files.json`` (SPEC section 6.1).

Hashes (SHA-256 over LF-normalized bytes) of ``project.json``, ``risk-map.json``,
every file under ``rules/`` and ``decisions/``, and every file of the job's agent
folder except ``snapshots/``. Paths are relative to the client folder, with
forward slashes. Every "did this job change file X" question is answered
against it.

File format::

    {"v": 1, "taken_at": "...", "agents": ["ventas"], "files": {"rules/BR-001-x.md": "<sha256>", ...},
     "scenarios": {"agents/ventas/tests/SC-001-x.md": {"id": "SC-001", "status": "active", "level": "behavior",
                                                        "then": 3, "judge": 1}}}

``scenarios`` keeps, for every scenario file of the job's agents, what a hash
cannot tell later: its status and how many ``Then`` checks and ``Judge``
questions it had when the job began. The diff needs it to see a scenario that
was retired or left with fewer checks (SPEC section 8.3).

API: :func:`collect`, :func:`collect_scenarios`, :func:`write`, :func:`add_agent`, :func:`load`, :func:`compare`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import scenarios as _scenarios
from .util import atomic_write_json, file_hash, posix, read_json, utc_now_iso, walk_files

BASELINE_FILE = "baseline-files.json"


def _agent_files(client_dir: Path, agent: str) -> dict[str, str]:
    folder = Path(client_dir) / "agents" / agent
    out = {}
    for path in walk_files(folder, skip_dirs=("snapshots",)):
        out[posix(path.relative_to(client_dir))] = file_hash(path)
    return out


def collect(client_dir: Path, agent: str | None = None) -> dict[str, str]:
    """Current hashes of every baseline file of the client (and of ``agent``)."""
    client_dir = Path(client_dir)
    out: dict[str, str] = {}
    for name in ("project.json", "risk-map.json"):
        if (client_dir / name).is_file():
            out[name] = file_hash(client_dir / name)
    for folder in ("rules", "decisions"):
        for path in walk_files(client_dir / folder):
            out[posix(path.relative_to(client_dir))] = file_hash(path)
    if agent:
        out.update(_agent_files(client_dir, agent))
    return dict(sorted(out.items()))


def collect_scenarios(client_dir: Path, agent: str | None) -> dict[str, dict[str, Any]]:
    """Status and check counts of every scenario file of ``agent``, keyed by client-relative path."""
    if not agent:
        return {}
    client_dir = Path(client_dir)
    out: dict[str, dict[str, Any]] = {}
    for path in _scenarios.scenario_files(client_dir / "agents" / agent):
        try:
            sc = _scenarios.parse_file(path)
        except (OSError, ValueError):
            continue
        out[posix(path.relative_to(client_dir))] = {
            "id": sc.get("id"), "status": sc.get("status"), "level": sc.get("level"),
            "then": len(sc.get("then") or []), "judge": len(sc.get("judge") or []),
        }
    return dict(sorted(out.items()))


def path_for(job_dir: Path) -> Path:
    return Path(job_dir) / "raw" / BASELINE_FILE


def write(job_dir: Path, client_dir: Path, agent: str | None) -> dict[str, Any]:
    data = {"v": 1, "taken_at": utc_now_iso(), "agents": [agent] if agent else [], "files": collect(client_dir, agent),
            "scenarios": collect_scenarios(client_dir, agent)}
    atomic_write_json(path_for(job_dir), data)
    return data


def load(job_dir: Path) -> dict[str, Any] | None:
    try:
        data = read_json(path_for(job_dir))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def add_agent(job_dir: Path, client_dir: Path, agent: str) -> dict[str, Any]:
    """Add an agent's files, as they are now, to an existing baseline."""
    data = load(job_dir) or {"v": 1, "taken_at": utc_now_iso(), "agents": [], "files": {}}
    files = dict(data.get("files") or {})
    files.update(_agent_files(client_dir, agent))
    data["files"] = dict(sorted(files.items()))
    summaries = dict(data.get("scenarios") or {})
    summaries.update(collect_scenarios(client_dir, agent))
    data["scenarios"] = dict(sorted(summaries.items()))
    if agent not in data.setdefault("agents", []):
        data["agents"].append(agent)
    data.setdefault("added", []).append({"agent": agent, "at": utc_now_iso()})
    atomic_write_json(path_for(job_dir), data)
    return data


def compare(client_dir: Path, baseline: dict[str, Any], agent: str | None = None) -> dict[str, list[str]]:
    """``{"added", "removed", "changed"}`` relative paths, current files vs ``baseline``."""
    agents = list(baseline.get("agents") or [])
    if agent and agent not in agents:
        agents.append(agent)
    now: dict[str, str] = collect(client_dir)
    for name in agents:
        now.update(_agent_files(client_dir, name))
    before = baseline.get("files") or {}
    return {
        "added": sorted(p for p in now if p not in before),
        "removed": sorted(p for p in before if p not in now),
        "changed": sorted(p for p in now if p in before and now[p] != before[p]),
    }
