"""Structure debt of an agent: ``agents/<agent>/debt.json`` (SPEC section 8.5).

Debt is the structure errors already in production when an agent was adopted
or audited. Only the CLI writes the file.

* :func:`mark_known` sets ``known: true`` on failing ``error`` findings that match
  a debt entry by (``rule``, ``workflow``, ``node``): the gate reports them and
  does not fail on them.
* :func:`from_findings` turns the failing errors of a structure check into debt
  entries (``adopt`` delivery, ``debt sync``), keeping ``since`` and ``job`` of
  entries that already existed.
* :func:`shrink` removes entries whose rule now passes (every other delivery), and
  the known-failing scenarios that passed in the job's exam. It never adds.
* Known-failing scenarios (``scenarios`` in the file, SPEC 8.5): scenarios the owner
  accepted as failing, under an accepted decision. :func:`mark_scenario` and
  :func:`unmark_scenario` are the only writers; the exam still runs them and the
  gate does not fail on their failure.

Commands: ``debt sync --job ID`` (only for a flow whose gate mode is ``audit``,
after its gate ran): sets ``debt.json`` to the failing errors of ``gate.json``;
``debt mark-scenario`` and ``debt unmark-scenario``.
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


def scenario_entries(debt: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The known-failing scenarios of a debt document: ``{"scenario", "reason", "decision", "since"}``."""
    items = (debt or {}).get("scenarios")
    return [e for e in items if isinstance(e, dict) and isinstance(e.get("scenario"), str)] \
        if isinstance(items, list) else []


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
    kept_scenarios = copy.deepcopy(scenario_entries(existing))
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
    document: dict[str, Any] = {"schema_version": SCHEMA_VERSION, "findings": entries}
    if kept_scenarios:
        document["scenarios"] = kept_scenarios
    return document


def write(client_dir: Path, agent_slug: str, debt: dict[str, Any]) -> Path:
    """Write ``debt.json`` atomically (a normalized copy)."""
    if not isinstance(debt, dict) or not isinstance(debt.get("findings"), list):
        raise AFError("A debt document needs a findings list.")
    folder = agent_dir(client_dir, agent_slug)
    if not folder.is_dir():
        raise AFError(f"No agent folder for {agent_slug}.")
    data: dict[str, Any] = {"schema_version": SCHEMA_VERSION, "findings": copy.deepcopy(_entries(debt))}
    if scenario_entries(debt):
        data["scenarios"] = copy.deepcopy(scenario_entries(debt))
    path = folder / "debt.json"
    atomic_write_json(path, data)
    return path


def shrink(client_dir: Path, agent_slug: str, findings: list[dict[str, Any]],
           results: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Remove the debt entries whose rule now passes; returns the removed entries. Never adds.

    An entry stays while some failing finding (of any severity) matches it. With
    no findings at all nothing is removed: an empty list means the check did not run.
    ``results`` is the job's ``exam.results``: a known-failing scenario that passed
    in that exam is removed too.
    """
    debt = load(client_dir, agent_slug)
    passed = {r.get("scenario") for r in results or [] if isinstance(r, dict) and r.get("result") == "pass"}
    kept_scenarios, removed_scenarios = [], []
    for entry in scenario_entries(debt):
        (removed_scenarios if entry["scenario"] in passed else kept_scenarios).append(entry)
    kept, removed = _entries(debt), []
    if findings:
        failing = {_key(f) for f in findings if isinstance(f, dict) and f.get("pass") is False}
        kept = [e for e in _entries(debt) if _key(e) in failing]
        removed = [e for e in _entries(debt) if _key(e) not in failing]
    if removed or removed_scenarios:
        write(client_dir, agent_slug, {"schema_version": SCHEMA_VERSION, "findings": kept,
                                       "scenarios": kept_scenarios})
    return removed + removed_scenarios


# ---------------------------------------------------------------------------
# Known-failing scenarios (SPEC 8.5)


def mark_scenario(client_dir: Path, agent_slug: str, scenario: str, decision: Any, reason: str,
                  day: Any = None) -> dict[str, Any]:
    """``debt mark-scenario``: the owner accepted that an ``active`` scenario fails for now."""
    from .rules import list_decisions, norm_decision_id
    from .scenarios import list_scenarios

    reason = " ".join((reason or "").split())
    if not reason:
        raise Refused("--reason needs why the scenario fails and where the fix is queued.")
    found = next((s for s in list_scenarios(agent_dir(client_dir, agent_slug)) if s.get("id") == scenario), None)
    if found is None:
        raise Refused(f"Agent {agent_slug} has no scenario {scenario}.")
    if found.get("status") != "active":
        raise Refused(f"{scenario} is {found.get('status')}: only an active scenario can be known failing.",
                      fix="A draft never runs; a paused or retired one is not watched at all.")
    did = norm_decision_id(decision)
    decided = next((d for d in list_decisions(client_dir) if d.get("id") == did), None)
    if decided is None or decided.get("status") != "accepted":
        raise Refused(f"Decision {decision} does not exist or is not accepted.",
                      fix="Accepting that a scenario fails for now is the owner's decision: file it first.")
    debt = load(client_dir, agent_slug)
    if any(e["scenario"] == scenario for e in scenario_entries(debt)):
        raise Refused(f"{scenario} is already marked as known failing.",
                      fix="Remove it first with `agentfactory debt unmark-scenario` if the reason changed.")
    entry = {"scenario": scenario, "reason": reason, "decision": did, "since": _day(day)}
    write(client_dir, agent_slug, {"schema_version": SCHEMA_VERSION, "findings": _entries(debt),
                                   "scenarios": scenario_entries(debt) + [entry]})
    return {"ok": True, "agent": agent_slug, **entry}


def unmark_scenario(client_dir: Path, agent_slug: str, scenario: str) -> dict[str, Any]:
    """``debt unmark-scenario``: the scenario is expected to pass again."""
    debt = load(client_dir, agent_slug)
    entries = scenario_entries(debt)
    kept = [e for e in entries if e["scenario"] != scenario]
    if len(kept) == len(entries):
        raise Refused(f"{scenario} is not marked as known failing in {agent_slug}.")
    write(client_dir, agent_slug, {"schema_version": SCHEMA_VERSION, "findings": _entries(debt), "scenarios": kept})
    return {"ok": True, "agent": agent_slug, "scenario": scenario}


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
    p = leaf(g, "mark-scenario", "Accept that an active scenario fails for now (needs an accepted decision).", common)
    p.add_argument("--agent", required=True)
    p.add_argument("--scenario", required=True)
    p.add_argument("--decision", required=True)
    p.add_argument("--reason", required=True, help="Why it fails and where the fix is queued.")
    p.set_defaults(handler=_h_mark_scenario)
    p = leaf(g, "unmark-scenario", "The scenario is expected to pass again.", common)
    p.add_argument("--agent", required=True)
    p.add_argument("--scenario", required=True)
    p.set_defaults(handler=_h_unmark_scenario)


def _h_mark_scenario(ctx: Any) -> tuple[Any, int, str]:
    from .agents import load_agent

    a = ctx.args
    load_agent(ctx.client.dir, a.agent)
    out = mark_scenario(ctx.client.dir, a.agent, a.scenario, a.decision, a.reason)
    return out, 0, (f"{a.scenario} is known failing under decision {out['decision']}: the exam still runs it and "
                    "a person approves every publication while it fails.")


def _h_unmark_scenario(ctx: Any) -> tuple[Any, int, str]:
    from .agents import load_agent

    a = ctx.args
    load_agent(ctx.client.dir, a.agent)
    out = unmark_scenario(ctx.client.dir, a.agent, a.scenario)
    return out, 0, f"{a.scenario} is no longer known failing."


def _h_sync(ctx: Any) -> tuple[Any, int, str]:
    from .jobs import JobStore

    result = sync_job(JobStore(ctx.client, ctx.flows), ctx.args.job)
    return result, 0, (f"debt.json of {result['agent']}: {len(result['findings'])} entr(ies); "
                       f"{result['added']} added, {result['removed']} removed.")
