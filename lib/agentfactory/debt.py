"""Structure debt of an agent: ``agents/<agent>/debt.json`` (SPEC section 8.5).

Debt is the structure errors already in production when an agent was adopted
or audited. Only the CLI writes the file.

* :func:`mark_known` sets ``known: true`` on failing ``error`` findings that match
  a debt entry by (``rule``, ``workflow``, ``node``): the gate reports them and
  does not fail on them.
* :func:`from_findings` turns the failing errors of a structure check into debt
  entries (``adopt`` delivery, ``debt sync``), keeping ``since`` and ``job`` of
  entries that already existed.
* :func:`shrink` removes entries whose rule now passes (every other delivery).
  It never adds.

Command: ``debt sync --job ID`` (only for a flow whose gate mode is ``audit``,
after its gate ran): sets ``debt.json`` to the failing errors of ``gate.json``.
"""

from __future__ import annotations

import copy
import datetime as _dt
import json
from pathlib import Path
from typing import Any

from .agents import agent_dir, load_debt
from .errors import AFError, Refused
from .util import atomic_write_json, read_json, today

SCHEMA_VERSION = 1


def _key(item: dict[str, Any]) -> tuple[Any, Any, Any]:
    return item.get("rule"), item.get("workflow"), item.get("node")


def _failing_error(finding: dict[str, Any]) -> bool:
    return isinstance(finding, dict) and finding.get("severity") == "error" and finding.get("pass") is False


def _entries(debt: dict[str, Any] | None) -> list[dict[str, Any]]:
    findings = (debt or {}).get("findings")
    return [f for f in findings if isinstance(f, dict)] if isinstance(findings, list) else []


def load(client_dir: Path, agent_slug: str) -> dict[str, Any]:
    return load_debt(client_dir, agent_slug)


def mark_known(findings: list[dict[str, Any]], debt: dict[str, Any] | None) -> list[dict[str, Any]]:
    """A copy of ``findings`` where failing errors matching a debt entry carry ``known: true``."""
    keys = {_key(entry) for entry in _entries(debt)}
    out = []
    for finding in findings:
        item = dict(finding)
        item["known"] = bool(_failing_error(item) and _key(item) in keys)
        out.append(item)
    return out


def _day(day: Any) -> str:
    if day is None:
        return today().isoformat()
    if isinstance(day, (_dt.date, _dt.datetime)):
        return (day.date() if isinstance(day, _dt.datetime) else day).isoformat()
    return str(day)


def from_findings(findings: list[dict[str, Any]], job_id: str, day: Any = None,
                  existing: dict[str, Any] | None = None) -> dict[str, Any]:
    """The failing errors of ``findings`` as a debt document.

    An entry that already exists in ``existing`` keeps its ``since`` and ``job``;
    a new one gets ``day`` and ``job_id``.
    """
    previous = {_key(entry): entry for entry in _entries(existing)}
    stamp = _day(day)
    entries: list[dict[str, Any]] = []
    seen: set[tuple[Any, Any, Any]] = set()
    for finding in findings:
        if not _failing_error(finding):
            continue
        key = _key(finding)
        if key in seen:
            continue
        seen.add(key)
        old = previous.get(key)
        entries.append({"rule": key[0], "workflow": key[1], "node": key[2],
                        "since": (old or {}).get("since") or stamp, "job": (old or {}).get("job") or job_id})
    return {"schema_version": SCHEMA_VERSION, "findings": entries}


def write(client_dir: Path, agent_slug: str, debt: dict[str, Any]) -> Path:
    """Write ``debt.json`` atomically (a normalized copy)."""
    if not isinstance(debt, dict) or not isinstance(debt.get("findings"), list):
        raise AFError("A debt document needs a findings list.")
    folder = agent_dir(client_dir, agent_slug)
    if not folder.is_dir():
        raise AFError(f"No agent folder for {agent_slug}.")
    data = {"schema_version": SCHEMA_VERSION, "findings": copy.deepcopy(_entries(debt))}
    path = folder / "debt.json"
    atomic_write_json(path, data)
    return path


def shrink(client_dir: Path, agent_slug: str, findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove the debt entries whose rule now passes; returns the removed entries. Never adds.

    An entry stays while some failing finding (of any severity) matches it. With
    no findings at all nothing is removed: an empty list means the check did not run.
    """
    if not findings:
        return []
    failing = {_key(f) for f in findings if isinstance(f, dict) and f.get("pass") is False}
    debt = load(client_dir, agent_slug)
    kept, removed = [], []
    for entry in _entries(debt):
        (kept if _key(entry) in failing else removed).append(entry)
    if removed:
        write(client_dir, agent_slug, {"schema_version": SCHEMA_VERSION, "findings": kept})
    return removed


# ---------------------------------------------------------------------------
# Command


def sync_job(store: Any, job_id: str, day: Any = None) -> dict[str, Any]:
    """``debt sync``: set ``debt.json`` to the failing structure errors of an audit job's ``gate.json``."""
    job = store.load(store.resolve_id(job_id))
    mode = store.flows.gate_mode(job.get("type"))
    if mode != "audit":
        raise Refused(f"`debt sync` is only for audit flows; job {job['id']} is a {job.get('type')} job "
                      f"(gate mode {mode}).",
                      fix="Debt is set by an adopt delivery or by a review job; other jobs only shrink it at delivery.")
    if not job.get("agent"):
        raise Refused(f"Job {job['id']} has no agent.", fix="Attach one with `agentfactory job set <id> --agent <slug>`.")
    path = store.job_dir(job["id"]) / "gate.json"
    try:
        gate = read_json(path)
    except FileNotFoundError as exc:
        raise Refused(f"Job {job['id']} has no gate.json yet.", fix=f"Run `agentfactory gate {job['id']}` first.") from exc
    except json.JSONDecodeError as exc:
        raise Refused(f"gate.json of job {job['id']} is not valid JSON.", fix=f"Run `agentfactory gate {job['id']}` again.") from exc
    structure = gate.get("structure") if isinstance(gate, dict) else None
    if not isinstance(structure, list):
        raise Refused(f"gate.json of job {job['id']} has no structure list.", fix=f"Run `agentfactory gate {job['id']}` again.")
    if isinstance(gate, dict) and gate.get("mode") not in (None, "audit"):
        raise Refused(f"gate.json of job {job['id']} was written in mode {gate.get('mode')}, not audit.",
                      fix=f"Run `agentfactory gate {job['id']}` again.")
    client_dir = store.client.dir
    existing = load(client_dir, job["agent"])
    new = from_findings(structure, job["id"], day, existing)
    old_keys = {_key(e) for e in _entries(existing)}
    new_keys = {_key(e) for e in new["findings"]}
    write(client_dir, job["agent"], new)
    return {"ok": True, "job": job["id"], "agent": job["agent"], "findings": new["findings"],
            "added": len(new_keys - old_keys), "removed": len(old_keys - new_keys), "kept": len(new_keys & old_keys)}


def register(sub: Any, common: Any) -> None:
    from .runtime import group, leaf

    g = group(sub, "debt", "Structure debt of an agent (debt.json).", common)
    p = leaf(g, "sync", "Set debt.json to the failing structure errors of an audit job's gate.", common)
    p.add_argument("--job", required=True)
    p.set_defaults(handler=_h_sync)


def _h_sync(ctx: Any) -> tuple[Any, int, str]:
    from .jobs import JobStore

    result = sync_job(JobStore(ctx.client, ctx.flows), ctx.args.job)
    return result, 0, (f"debt.json of {result['agent']}: {len(result['findings'])} entr(ies); "
                       f"{result['added']} added, {result['removed']} removed.")
