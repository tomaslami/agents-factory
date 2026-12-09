"""The exam (SPEC section 8.2): ``agentfactory exam plan|begin|next|record|end|transcripts|judge|
record-manual|status|explore-next|explore-record``.

Files in the job folder (beyond the spec's ``exam-plan.json``, ``judgments.jsonl``,
``raw/evidence/``, ``raw/transcripts/``, ``raw/exams/<n>/`` and ``raw/exploration/``):

* ``raw/exam-state.json`` -- where the current exam stands::

    {"v": 1, "exam": 1, "begun_at": null | iso, "versions": {key: {"workflow_id", "version_id"}},
     "lock_token": str | null, "ended_at": null | iso, "end_versions": {...}, "void": false,
     "void_reason": null, "pending": null | {"scenario", "run", "step", "user", "call", "dictated_at"},
     "runs": {scenario: {run: {"user", "turns": [...], "outputs": [...], "imported"}}},
     "tally": {"executions": 0, "tokens": {"input": 0, "output": 0, "cache_read": null}},
     "budget_exhausted": false, "manual": {scenario: {"result", "by", "at", "reason"?}}}

  ``runs`` holds only runs in progress; a complete run becomes an evidence file.
* ``raw/exam-baseline-state.json`` -- the pending baseline call and its run in progress.
* ``raw/evidence/baseline/<scenario>-run1.json`` -- baseline evidence, kept apart
  from exam evidence and never archived by a new plan.
* ``raw/exploration/state.json`` -- exploration sessions and their count.

``exam-plan.json``::

    {"v": 1, "job", "agent", "exam": n, "attempt", "mode", "required_mode", "gate_mode", "risk", "risk_estimate"?,
     "agent_status", "test_door": bool, "planned_at",
     "budget": {"max_tokens", "max_executions"}, "runs_per_scenario",
     "scenarios": [{"id", "file", "level", "runs", "tags", "selected_by": [...], "steps", "judge",
                    "skipped": null | "no-test-door"}],
     "frozen": {"<client-relative path>": "<sha256>"}}

Functions the gate calls: :func:`required_mode`, :func:`result`,
:func:`baseline_result`, :func:`changed_scenarios`. Every function that depends
on the clock takes ``now``; the synthetic user id comes from ``new_id`` (default
``t-`` plus 10 random hex characters).
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import secrets
import shutil
from pathlib import Path
from typing import Any, Callable

from . import captures, evidence, lock as lockmod, scenarios as scmod
from .errors import Refused, UsageError
from .util import (atomic_write_json, atomic_write_text, file_hash, iso, posix, read_json, read_jsonl, read_text,
                   utc_now, walk_files)

PLAN_FILE = "exam-plan.json"
STATE_FILE = "exam-state.json"
BASELINE_STATE_FILE = "exam-baseline-state.json"
JUDGMENTS_FILE = "judgments.jsonl"
LABELS_FILE = "judge-labels.jsonl"
MODE_RANK = {"light": 1, "full": 2}
LEVEL_ORDER = {"plumbing": 0, "behavior": 1, "manual": 2}
CALIBRATION_MIN_LABELS = 5
CALIBRATION_MIN_AGREEMENT = 0.8
_SCENARIO_NAME = re.compile(r"^SC-\d{3,}-[a-z0-9][a-z0-9-]*\.md$")


# ---------------------------------------------------------------------------
# Small helpers


def required_mode(gate_mode: str | None, agent_status: str | None, risk: str | None) -> str | None:
    """The exam a flow's gate mode requires: ``full``, ``light`` or None (no exam).

    ``full`` -> full. ``by-risk`` -> light when the agent is live and the risk is
    green or yellow, else full. ``restore``, ``audit`` and ``none`` -> None.
    """
    if gate_mode == "full":
        return "full"
    if gate_mode == "by-risk":
        return "light" if agent_status == "live" and risk in ("green", "yellow") else "full"
    return None


def new_user_id() -> str:
    return "t-" + secrets.token_hex(5)


def _now(now: _dt.datetime | None) -> _dt.datetime:
    return now or utc_now()


def _job(store: Any, job: Any) -> dict[str, Any]:
    if isinstance(job, dict):
        return job
    return store.load(store.resolve_id(str(job)))


def _agent(store: Any, job: dict[str, Any]) -> tuple[str, dict[str, Any], Path]:
    from .agents import load_agent

    slug = job.get("agent")
    if not slug:
        raise Refused(f"Job {job['id']} has no agent, so it has no exam.",
                      fix=f"Attach the agent with `agentfactory job set {job['id']} --agent <slug>`.")
    agent = load_agent(store.client.dir, slug)
    return slug, agent, store.client.dir / "agents" / slug


def _project(store: Any) -> dict[str, Any]:
    """``project.json`` read now (not the client's cached copy): budgets may change between commands."""
    from .project import load_project

    return load_project(store.client.dir)


def _job_dir(store: Any, job: dict[str, Any]) -> Path:
    return store.job_dir(job["id"])


def _read(path: Path) -> dict[str, Any] | None:
    try:
        data = read_json(path)
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _plan(job_dir: Path) -> dict[str, Any] | None:
    return _read(job_dir / PLAN_FILE)


def _require_plan(job_dir: Path, job_id: str) -> dict[str, Any]:
    plan = _plan(job_dir)
    if plan is None:
        raise Refused("No exam is planned for this job.", fix=f"Run `agentfactory exam plan --job {job_id}`.")
    return plan


def _new_state(exam_number: int = 1) -> dict[str, Any]:
    return {"v": 1, "exam": exam_number, "begun_at": None, "versions": {}, "lock_token": None, "ended_at": None,
            "end_versions": {}, "void": False, "void_reason": None, "pending": None, "runs": {},
            "tally": {"executions": 0, "tokens": {"input": 0, "output": 0, "cache_read": None}},
            "budget_exhausted": False, "manual": {}}


def _state(job_dir: Path, plan: dict[str, Any] | None = None) -> dict[str, Any]:
    state = _read(job_dir / "raw" / STATE_FILE)
    if state is None:
        state = _new_state((plan or {}).get("exam") or 1)
    for key, value in _new_state().items():
        state.setdefault(key, value)
    return state


def _save_state(job_dir: Path, state: dict[str, Any]) -> None:
    atomic_write_json(job_dir / "raw" / STATE_FILE, state)


def _scenario_rel(agent_slug: str, file: str) -> str:
    """``tests/SC-001-x.md`` -> ``agents/<agent>/tests/SC-001-x.md`` (client-relative)."""
    return f"agents/{agent_slug}/{file}"


def _load_scenarios(agent_dir: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for sc in scmod.list_scenarios(agent_dir):
        if sc.get("id") and sc["id"] not in out:
            out[sc["id"]] = sc
    return out


def _frozen_files(client_dir: Path, agent_slug: str) -> dict[str, str]:
    """Hash of every scenario file and fixture of the agent (``judge-labels.jsonl`` is neither)."""
    agent_dir = Path(client_dir) / "agents" / agent_slug
    out: dict[str, str] = {}
    for path in scmod.scenario_files(agent_dir):
        out[posix(path.relative_to(client_dir))] = file_hash(path)
    for path in walk_files(agent_dir / "tests" / "fixtures"):
        out[posix(path.relative_to(client_dir))] = file_hash(path)
    return dict(sorted(out.items()))


def _is_frozen_path(rel: str, agent_slug: str) -> bool:
    prefix = f"agents/{agent_slug}/tests/"
    if not rel.startswith(prefix):
        return False
    rest = rel[len(prefix):]
    if rest.startswith("fixtures/"):
        return True
    return "/" not in rest and bool(_SCENARIO_NAME.match(rest)) and not rest.startswith("SC-000-")


def _frozen_changed(plan: dict[str, Any], client_dir: Path, agent_slug: str) -> list[str]:
    before = plan.get("frozen") or {}
    now = _frozen_files(client_dir, agent_slug)
    changed = [p for p in now if p not in before or before[p] != now[p]]
    changed += [p for p in before if p not in now]
    return sorted(set(changed))


def _read_fixture(agent_dir: Path, value: str) -> Any:
    path = agent_dir / "tests" / value
    if not path.is_file():
        raise Refused(f"Fixture {value} does not exist.", fix=f"Create tests/{value} in the agent folder.")
    try:
        return json.loads(read_text(path))
    except json.JSONDecodeError as exc:
        raise Refused(f"Fixture {value} is not valid JSON ({exc.msg}).", fix=f"Fix tests/{value}.") from exc


def _workflow_id(agent: dict[str, Any], key: str | None) -> str | None:
    for wf in agent.get("workflows") or []:
        if isinstance(wf, dict) and wf.get("key") == key:
            return wf.get("id")
    return None


def _plumbing_workflow(agent: dict[str, Any]) -> str | None:
    door = agent.get("test_door")
    if isinstance(door, dict) and _workflow_id(agent, door.get("workflow")):
        return _workflow_id(agent, door.get("workflow"))
    workflows = [wf for wf in agent.get("workflows") or [] if isinstance(wf, dict) and wf.get("id")]
    for wf in workflows:
        if wf.get("role") == "main":
            return wf["id"]
    return workflows[0]["id"] if workflows else None


def envelope_inputs(door: dict[str, Any], envelope: dict[str, Any]) -> dict[str, Any]:
    """How the test-door envelope travels for each ``test_door.input`` kind (SPEC 8.2)."""
    kind = door.get("input")
    if kind == "chat":
        return {"chatInput": json.dumps(envelope, ensure_ascii=False, separators=(",", ":"))}
    if kind == "webhook":
        return {"webhookData": {"method": "POST", "body": envelope}}
    if kind == "form":
        return {"formData": envelope}
    raise Refused(f"test_door.input {kind!r} is not chat, webhook or form.", fix="Fix test_door in agent.json.")


def behavior_call(agent: dict[str, Any], agent_dir: Path, step: dict[str, Any], user: str) -> dict[str, Any]:
    """The ``execute_workflow`` call for one ``user:`` or ``input:`` step through the test door."""
    door = agent.get("test_door")
    if not isinstance(door, dict):
        raise Refused("The agent has no test door, so no behavior step can run.",
                      fix="Declare test_door in agent.json once the door exists.")
    workflow_id = _workflow_id(agent, door.get("workflow"))
    if not workflow_id:
        raise Refused(f"test_door.workflow {door.get('workflow')!r} names no bound workflow.",
                      fix="Fix test_door.workflow or bind the workflow.")
    if step["kind"] == "user":
        envelope: dict[str, Any] = {"user": user, "text": step["value"]}
    else:
        envelope = {"user": user, "payload": _read_fixture(agent_dir, step["value"])}
    return {"tool": "execute_workflow",
            "input": {"workflowId": workflow_id, "executionMode": "manual", "triggerNodeName": door.get("trigger_node"),
                      "inputs": envelope_inputs(door, envelope)}}


def plumbing_call(agent: dict[str, Any], agent_dir: Path, sc: dict[str, Any], step: dict[str, Any]) -> dict[str, Any]:
    """The ``test_workflow`` call for one ``pin:`` step."""
    workflow_id = _plumbing_workflow(agent)
    if not workflow_id:
        raise Refused("The agent has no bound workflow to test.", fix="Bind the workflow with `agentfactory agent bind`.")
    call_input: dict[str, Any] = {"workflowId": workflow_id, "pinData": _read_fixture(agent_dir, step["value"])}
    if sc.get("trigger"):
        call_input["triggerNodeName"] = sc["trigger"]
    return {"tool": "test_workflow", "input": call_input}


def _output_nodes(sc: dict[str, Any]) -> list[str]:
    return sorted({(c.get("parsed") or {}).get("node") for c in sc.get("then") or []
                   if c.get("check") == "node_output_contains" and (c.get("parsed") or {}).get("node")})


def _step_input(agent_dir: Path, step: dict[str, Any]) -> Any:
    """What a turn's ``input`` holds: the message of a ``user:`` step, the fixture path of the others."""
    return step["value"]


# ---------------------------------------------------------------------------
# The exam lock (locks/exam.lock, stale after 60 minutes)


def _lock_path(ws: Any) -> Path:
    return Path(ws.locks_dir) / lockmod.EXAM_LOCK


def _lock_holder(ws: Any, now: _dt.datetime) -> dict[str, Any] | None:
    holder, raw, mtime = lockmod.read_lock(_lock_path(ws))
    if raw is None:
        return None
    if lockmod.lock_is_stale(holder, mtime, stale_pid=False, max_age=lockmod.EXAM_LOCK_MAX_AGE,
                             now=now.timestamp()):
        return None
    return holder or {"corrupt": True}


def _held_by_other(ws: Any, client: str, job_id: str, now: _dt.datetime) -> dict[str, Any] | None:
    holder = _lock_holder(ws, now)
    if holder and not (holder.get("job") == job_id and holder.get("client") == client):
        return holder
    return None


def _refuse_if_other(ws: Any, client: str, job_id: str, now: _dt.datetime) -> None:
    holder = _held_by_other(ws, client, job_id, now)
    if holder:
        raise Refused(f"Another exam is running in this workspace (job {holder.get('job', 'unknown')} of client "
                      f"{holder.get('client', 'unknown')}, since {holder.get('started_at', 'unknown')}).",
                      fix="Wait for it to end. One exam at a time keeps the n8n server's load small.",
                      holder=holder)


def _acquire_lock(ws: Any, client: str, job_id: str, now: _dt.datetime) -> str:
    _refuse_if_other(ws, client, job_id, now)
    path = _lock_path(ws)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        lockmod.remove_lock(path)
    token = secrets.token_hex(16)
    body = {"pid": os.getpid(), "token": token, "started_at": iso(now), "started_epoch": now.timestamp(),
            "job": job_id, "client": client}
    try:
        fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError as exc:
        raise Refused("Another exam took the exam lock at the same moment.", fix="Retry `exam begin`.") from exc
    try:
        os.write(fd, json.dumps(body).encode("utf-8"))
    finally:
        os.close(fd)
    return token


def _release_lock(ws: Any, token: str | None) -> bool:
    if not token:
        return False
    return lockmod.remove_lock(_lock_path(ws), token)


# ---------------------------------------------------------------------------
# Versions


def _fresh_versions(ws: Any, agent: dict[str, Any], now: _dt.datetime) -> dict[str, dict[str, str]]:
    """``{key: {"workflow_id", "version_id"}}`` from a fresh capture of every non-utility workflow."""
    out: dict[str, dict[str, str]] = {}
    missing: list[str] = []
    for wf in agent.get("workflows") or []:
        if not isinstance(wf, dict) or not wf.get("id") or wf.get("role") == "utility":
            continue
        wid = str(wf["id"])

        def shows(ref: captures.CaptureRef, wid: str = wid) -> bool:
            workflow = captures.response_workflow(ref)
            return ref.ok and bool(workflow) and str(workflow.get("id")) == wid and bool(workflow.get("versionId"))

        ref = captures.newest(ws, tool="get_workflow_details", key=wid, where=shows)
        if ref is None or not captures.is_fresh(ref, now):
            missing.append(f"{wf.get('key')} ({wid})")
            continue
        out[wf["key"]] = {"workflow_id": wid, "version_id": captures.draft_version_of(ref)}
    if missing:
        raise Refused("No fresh capture (15 minutes or newer) of: " + ", ".join(missing) + ".",
                      fix="Call get_workflow_details with detailLevel \"execution\" for each of them, then retry.",
                      missing=missing)
    if not out:
        raise Refused("The agent has no bound workflow to examine.", fix="Bind its workflows with `agentfactory agent bind`.")
    return out


# ---------------------------------------------------------------------------
# Changes made by the job, and the plan


def changed_scenarios(store: Any, job: Any) -> dict[str, list[str]]:
    """Scenario files and fixtures the job added, changed or removed (from the file baseline)."""
    from . import baseline

    job = _job(store, job)
    slug = job.get("agent")
    if not slug:
        return {"added": [], "changed": [], "removed": []}
    base = baseline.load(_job_dir(store, job))
    if base is None:
        return {"added": [], "changed": [], "removed": []}
    diff = baseline.compare(store.client.dir, base, slug)
    return {kind: [p for p in diff.get(kind, []) if _is_frozen_path(p, slug)] for kind in ("added", "changed", "removed")}


def _assess_risk(store: Any, job: dict[str, Any]) -> str | None:
    try:
        from . import risk as riskmod
    except ImportError:
        return None
    return riskmod.assess_job(store, job)["risk"]


def _archive(job_dir: Path) -> int | None:
    """Move the previous exam's plan, state, evidence, transcripts and judgments to ``raw/exams/<n>/``."""
    raw = job_dir / "raw"
    items = [job_dir / PLAN_FILE, raw / STATE_FILE, raw / "transcripts", job_dir / JUDGMENTS_FILE]
    evidence_files = sorted((raw / "evidence").glob("*-run*.json"))
    if not any(p.exists() for p in items) and not evidence_files:
        return None
    numbers = [int(p.name) for p in (raw / "exams").glob("*") if p.is_dir() and p.name.isdigit()]
    n = max(numbers, default=0) + 1
    target = raw / "exams" / str(n)
    target.mkdir(parents=True, exist_ok=True)
    for path in items:
        if path.exists():
            shutil.move(str(path), str(target / path.name))
    if evidence_files:
        (target / "evidence").mkdir(exist_ok=True)
        for path in evidence_files:
            shutil.move(str(path), str(target / "evidence" / path.name))
    return n


def plan(store: Any, job: Any, mode: str | None = None, risk: str | None = None,
         now: _dt.datetime | None = None) -> dict[str, Any]:
    """``exam plan``: choose the mode and the scenarios, freeze them, write ``exam-plan.json``."""
    from .project import setting

    now = _now(now)
    job = _job(store, job)
    slug, agent, agent_dir = _agent(store, job)
    job_dir = _job_dir(store, job)
    gate_mode = store.flows.gate_mode(job["type"])
    status = agent.get("status")
    risk_used = risk
    notes: list[str] = []
    if risk_used is None and gate_mode == "by-risk" and status == "live":
        risk_used = _assess_risk(store, job)
        if risk_used is None:
            notes.append("The risk could not be assessed, so a full exam is required.")
    required = required_mode(gate_mode, status, risk_used)
    if required is None:
        raise Refused(f"Flow {job['type']} has no exam (gate mode {gate_mode}).",
                      fix="Run `agentfactory gate` directly.")
    if mode is not None and mode not in MODE_RANK:
        raise UsageError(f"Unknown exam mode {mode!r}.", fix="Use full or light.")
    chosen = mode or required
    if MODE_RANK[chosen] < MODE_RANK[required]:
        raise Refused(f"A {required} exam is required; a {chosen} exam is lighter.",
                      fix=f"Plan with --mode {required}, or leave --mode out.")
    previous = _read(job_dir / "raw" / STATE_FILE)
    if previous and previous.get("begun_at") and not previous.get("ended_at"):
        raise Refused("The current exam has begun and not ended.",
                      fix=f"Run `agentfactory exam end --job {job['id']}` first.")

    all_scenarios = _load_scenarios(agent_dir)
    active = [sc for sc in all_scenarios.values() if sc.get("status") == "active"]
    broken = [f"{sc['id']}: {sc['errors'][0]['message']}" for sc in active if sc.get("errors")]
    if broken:
        raise Refused("Active scenarios have format errors: " + "; ".join(broken) + ".",
                      fix=f"Run `agentfactory scenarios check --agent {slug}` and fix them.")
    changed = changed_scenarios(store, job)
    touched = set(changed["added"]) | set(changed["changed"])
    areas = set(job.get("areas") or [])
    has_door = isinstance(agent.get("test_door"), dict)

    def select(mode_now: str) -> list[tuple[dict[str, Any], list[str]]]:
        picked: list[tuple[dict[str, Any], list[str]]] = []
        for sc in active:
            reasons: list[str] = []
            if mode_now == "full":
                reasons.append("full")
            else:
                if "smoke" in sc.get("tags", []):
                    reasons.append("smoke")
                reasons += [f"area:{t}" for t in sc.get("tags", []) if t in areas]
                fixtures = {f"agents/{slug}/tests/{s['value']}" for s in sc.get("when") or [] if s["kind"] != "user"}
                if _scenario_rel(slug, sc["file"]) in touched or fixtures & touched:
                    reasons.append("changed")
            if reasons:
                picked.append((sc, reasons))
        return picked

    selected = select(chosen)
    if chosen == "light" and not has_door and any(sc.get("level") == "behavior" for sc, _ in selected):
        # Behavior scenarios that cannot run make the job red (SPEC 8.3), and a red job needs a full exam.
        chosen = required = "full"
        notes.append("The agent has no test door, so the planned behavior scenarios cannot run: that makes the "
                     "risk red and the exam full.")
        selected = select(chosen)
    known = scmod.known_node_names(store.ws, agent)
    pending = []
    for sc, _ in selected:
        pending += scmod.unresolved(sc, agent_dir, agent, known)
    if pending:
        listed = "; ".join(f"{p['scenario']}: {p['check']} {p['name']}" for p in pending)
        raise Refused("Planned scenarios still hold unresolved references: " + listed + ".",
                      fix="Declare the tools in agent.json, fetch the built workflow (get_workflow_details, full) "
                          "and create the fixtures, then plan again.", unresolved=pending)
    selected.sort(key=lambda item: (LEVEL_ORDER.get(item[0].get("level"), 9), item[0]["id"]))
    runs_default = setting(_project(store), "exam", "runs_per_scenario")
    entries = []
    for sc, reasons in selected:
        level = sc.get("level")
        runs = (sc.get("runs") or runs_default) if level == "behavior" else 1
        entries.append({"id": sc["id"], "file": _scenario_rel(slug, sc["file"]), "level": level, "runs": runs,
                        "tags": sc.get("tags", []), "selected_by": reasons, "steps": len(sc.get("when") or []),
                        "judge": len(sc.get("judge") or []),
                        "skipped": "no-test-door" if level == "behavior" and not has_door else None})
    risk_estimate = risk_used
    unrunnable = [e["id"] for e in entries if e["skipped"]]
    if unrunnable and risk_used != "red":
        # The risk of a plan is an estimate made before the exam; behavior that cannot run makes the job red (SPEC 8.3).
        risk_used = "red"
        notes.append(f"Behavior scenarios cannot run without a test door ({', '.join(unrunnable)}), so the risk is "
                     f"red whatever the estimate before the exam was ({risk_estimate or 'unknown'}).")
    archived = _archive(job_dir)
    numbers = [int(p.name) for p in (job_dir / "raw" / "exams").glob("*") if p.is_dir() and p.name.isdigit()]
    document = {
        "v": 1, "job": job["id"], "agent": slug, "exam": max(numbers, default=0) + 1, "attempt": job.get("attempt"),
        "mode": chosen, "required_mode": required, "gate_mode": gate_mode, "risk": risk_used,
        "agent_status": status, "test_door": has_door, "planned_at": iso(now),
        "budget": {"max_tokens": setting(_project(store), "exam", "max_tokens_per_run"),
                   "max_executions": setting(_project(store), "exam", "max_executions_per_run")},
        "runs_per_scenario": runs_default, "scenarios": entries,
        "frozen": _frozen_files(store.client.dir, slug), "notes": notes,
    }
    if risk_estimate != risk_used:
        document["risk_estimate"] = risk_estimate
    atomic_write_json(job_dir / PLAN_FILE, document)
    _save_state(job_dir, _new_state(document["exam"]))
    return {**document, "archived": archived}


# ---------------------------------------------------------------------------
# Begin and end


def begin(store: Any, job: Any, now: _dt.datetime | None = None) -> dict[str, Any]:
    """``exam begin``: record the draft ``versionId``s from fresh captures and take the exam lock."""
    now = _now(now)
    job = _job(store, job)
    _, agent, _ = _agent(store, job)
    job_dir = _job_dir(store, job)
    plan_doc = _require_plan(job_dir, job["id"])
    state = _state(job_dir, plan_doc)
    if state.get("begun_at"):
        raise Refused("This exam has already begun." if not state.get("ended_at") else "This exam has ended.",
                      fix=(f"Continue with `agentfactory exam next --job {job['id']}`." if not state.get("ended_at")
                           else f"Plan a new exam with `agentfactory exam plan --job {job['id']}`."))
    _refuse_if_other(store.ws, store.client.slug, job["id"], now)
    versions = _fresh_versions(store.ws, agent, now)
    token = _acquire_lock(store.ws, store.client.slug, job["id"], now)
    state.update(begun_at=iso(now), versions=versions, lock_token=token)
    _save_state(job_dir, state)
    return {"ok": True, "job": job["id"], "exam": state["exam"], "begun_at": state["begun_at"],
            "versions": versions, "lock": posix(_lock_path(store.ws).relative_to(store.ws.root))}


def end(store: Any, job: Any, now: _dt.datetime | None = None) -> dict[str, Any]:
    """``exam end``: compare fresh ``versionId``s with those of ``begin``; release the lock.

    A changed version makes the exam void (raises :class:`Refused`, exit 2).
    """
    now = _now(now)
    job = _job(store, job)
    _, agent, _ = _agent(store, job)
    job_dir = _job_dir(store, job)
    plan_doc = _require_plan(job_dir, job["id"])
    state = _state(job_dir, plan_doc)
    if not state.get("begun_at"):
        raise Refused("The exam has not begun.", fix=f"Run `agentfactory exam begin --job {job['id']}`.")
    if state.get("ended_at"):
        raise Refused("The exam has already ended.", fix="Read `agentfactory exam status`.")
    current = _fresh_versions(store.ws, agent, now)
    changed = []
    for key, value in (state.get("versions") or {}).items():
        shown = (current.get(key) or {}).get("version_id")
        if shown != value.get("version_id"):
            changed.append({"key": key, "begin": value.get("version_id"), "end": shown})
    state.update(ended_at=iso(now), end_versions=current, void=bool(changed))
    if changed:
        state["void_reason"] = "; ".join(f"{c['key']} went from version {c['begin']} to {c['end']}" for c in changed)
    released = _release_lock(store.ws, state.get("lock_token"))
    _save_state(job_dir, state)
    if changed:
        raise Refused("The exam is void: a workflow changed while it was being examined (" + state["void_reason"] + ").",
                      fix=f"Find out who edited the draft, then plan and run the exam again "
                          f"(`agentfactory exam plan --job {job['id']}`).",
                      void=True, changed=changed, lock_released=released)
    return {"ok": True, "job": job["id"], "ended_at": state["ended_at"], "void": False, "versions": current,
            "lock_released": released, "pending_unrecorded": state.get("pending")}


# ---------------------------------------------------------------------------
# The loop


def _evidence_exists(job_dir: Path, scenario: str, run: int) -> bool:
    return evidence.evidence_path(job_dir, scenario, run).is_file()


def _next_work(plan_doc: dict[str, Any], state: dict[str, Any], job_dir: Path) -> tuple[dict[str, Any], int, int] | None:
    for entry in plan_doc.get("scenarios") or []:
        if entry.get("skipped") or entry.get("level") == "manual":
            continue
        for run in range(1, int(entry.get("runs") or 1) + 1):
            if _evidence_exists(job_dir, entry["id"], run):
                continue
            done = len(((state.get("runs") or {}).get(entry["id"]) or {}).get(str(run), {}).get("turns") or [])
            return entry, run, done + 1
    return None


def _spent(plan_doc: dict[str, Any], state: dict[str, Any]) -> bool:
    budget = plan_doc.get("budget") or {}
    tally = state.get("tally") or {}
    tokens = tally.get("tokens") or {}
    used = (tokens.get("input") or 0) + (tokens.get("output") or 0)
    max_tokens, max_exec = budget.get("max_tokens"), budget.get("max_executions")
    return (isinstance(max_tokens, int) and used >= max_tokens) or \
        (isinstance(max_exec, int) and (tally.get("executions") or 0) >= max_exec)


def _remaining(plan_doc: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    budget = plan_doc.get("budget") or {}
    tally = state.get("tally") or {}
    tokens = tally.get("tokens") or {}
    used = (tokens.get("input") or 0) + (tokens.get("output") or 0)
    return {"tokens": (budget["max_tokens"] - used) if isinstance(budget.get("max_tokens"), int) else None,
            "executions": (budget["max_executions"] - (tally.get("executions") or 0))
            if isinstance(budget.get("max_executions"), int) else None}


def _frozen_scenario(store: Any, plan_doc: dict[str, Any], agent_dir: Path, entry: dict[str, Any]) -> dict[str, Any]:
    """The planned scenario, parsed, refused if its file or one of its fixtures changed since the plan."""
    client_dir = store.client.dir
    path = client_dir / entry["file"]
    frozen = plan_doc.get("frozen") or {}
    if not path.is_file() or frozen.get(entry["file"]) != file_hash(path):
        raise Refused(f"Scenario {entry['id']} changed after the exam was planned.",
                      fix="A frozen scenario must not change. Plan the exam again.")
    sc = scmod.parse_file(path)
    for step in sc.get("when") or []:
        if step["kind"] == "user":
            continue
        rel = posix((agent_dir / "tests" / step["value"]).relative_to(client_dir))
        fixture = client_dir / rel
        if not fixture.is_file() or frozen.get(rel) != file_hash(fixture):
            raise Refused(f"Fixture {step['value']} of {entry['id']} changed after the exam was planned.",
                          fix="A frozen fixture must not change. Plan the exam again.")
    return sc


def _call_for(agent: dict[str, Any], agent_dir: Path, sc: dict[str, Any], step_n: int, user: str | None) -> dict[str, Any]:
    step = sc["when"][step_n - 1]
    if sc.get("level") == "plumbing":
        return plumbing_call(agent, agent_dir, sc, step)
    return behavior_call(agent, agent_dir, step, user or "")


def _answer(pending: dict[str, Any], stop: bool = False) -> dict[str, Any]:
    return {"done": False, "stop": stop, "scenario": pending["scenario"], "run": pending["run"],
            "step": pending["step"], "call": pending["call"]}


def next_call(store: Any, job: Any, phase: str = "exam", scenario: str | None = None,
              now: _dt.datetime | None = None, new_id: Callable[[], str] | None = None) -> dict[str, Any]:
    """``exam next``: the complete next call to make. Idempotent until ``record`` succeeds."""
    if phase == "baseline":
        if not scenario:
            raise UsageError("A baseline run needs --scenario <id>.")
        return _baseline_next(store, job, scenario, now, new_id)
    if phase != "exam":
        raise UsageError(f"Unknown phase {phase!r}.", fix="Use exam or baseline.")
    now = _now(now)
    new_id = new_id or new_user_id
    job = _job(store, job)
    _, agent, agent_dir = _agent(store, job)
    job_dir = _job_dir(store, job)
    plan_doc = _require_plan(job_dir, job["id"])
    state = _state(job_dir, plan_doc)
    if not state.get("begun_at"):
        raise Refused("The exam has not begun.", fix=f"Run `agentfactory exam begin --job {job['id']}`.")
    if state.get("ended_at"):
        raise Refused("The exam has ended.", fix=f"Plan a new exam with `agentfactory exam plan --job {job['id']}`.")
    _refuse_if_other(store.ws, store.client.slug, job["id"], now)
    if state.get("pending"):
        return _answer(state["pending"])
    work = _next_work(plan_doc, state, job_dir)
    if work is None:
        return {"done": True, "stop": False, "scenario": None, "run": None, "step": None, "call": None}
    if _spent(plan_doc, state):
        state["budget_exhausted"] = True
        _save_state(job_dir, state)
        return {"done": False, "stop": True, "scenario": None, "run": None, "step": None, "call": None,
                "reason": "The exam budget is spent.", "budget_remaining": _remaining(plan_doc, state)}
    entry, run, step_n = work
    sc = _frozen_scenario(store, plan_doc, agent_dir, entry)
    runs = state.setdefault("runs", {}).setdefault(entry["id"], {})
    run_state = runs.setdefault(str(run), {"user": None, "turns": [], "outputs": [], "imported": False})
    if run_state.get("user") is None and sc.get("level") == "behavior":
        run_state["user"] = new_id()
    call = _call_for(agent, agent_dir, sc, step_n, run_state.get("user"))
    state["pending"] = {"scenario": entry["id"], "run": run, "step": step_n, "user": run_state.get("user"),
                        "call": call, "dictated_at": iso(now)}
    _save_state(job_dir, state)
    return _answer(state["pending"])


def _all_used(job_dir: Path) -> tuple[set[str], set[str]]:
    ids, paths = evidence.used_identities(job_dir)
    raw = job_dir / "raw"
    holders = [_read(raw / STATE_FILE), _read(raw / BASELINE_STATE_FILE), _read(raw / "exploration" / "state.json")]
    for holder in holders:
        if not holder:
            continue
        turn_lists = []
        for runs in (holder.get("runs") or {}).values():
            for run_state in (runs or {}).values() if isinstance(runs, dict) else []:
                turn_lists.append(run_state.get("turns") or [])
        if isinstance(holder.get("run"), dict):
            turn_lists.append(holder["run"].get("turns") or [])
        for session in holder.get("sessions") or []:
            turn_lists.append(session.get("turns") or [])
        for turns in turn_lists:
            for turn in turns:
                if turn.get("execution_id"):
                    ids.add(str(turn["execution_id"]))
                if turn.get("capture"):
                    paths.add(str(turn["capture"]))
    return ids, paths


def _take_turn(store: Any, job_dir: Path, agent: dict[str, Any], agent_dir: Path, sc: dict[str, Any] | None,
               pending: dict[str, Any], execution: str | None, input_value: Any) -> tuple[dict[str, Any], dict[str, str], bool]:
    used_ids, used_paths = _all_used(job_dir)
    accepted = evidence.accept(store.ws, pending["call"], execution, used_ids, used_paths,
                               since=pending.get("dictated_at"))
    facts = evidence.read_execution(accepted["response"], agent)
    turn = evidence.build_turn(pending["step"], input_value, accepted["execution_id"], facts, accepted["capture"])
    outputs = evidence.node_outputs(accepted["response"], _output_nodes(sc) if sc else [])
    return turn, outputs, accepted["imported"]


def _add_tally(state: dict[str, Any], turn: dict[str, Any]) -> None:
    tally = state.setdefault("tally", {"executions": 0, "tokens": {"input": 0, "output": 0, "cache_read": None}})
    tally["executions"] = (tally.get("executions") or 0) + 1
    tokens = tally.setdefault("tokens", {"input": 0, "output": 0, "cache_read": None})
    usage = turn.get("usage") or {}
    for key in ("input", "output", "cache_read"):
        if isinstance(usage.get(key), int):
            tokens[key] = (tokens.get(key) or 0) + usage[key]


def record(store: Any, job: Any, execution: str | None = None, phase: str | None = None,
           now: _dt.datetime | None = None) -> dict[str, Any]:
    """``exam record``: accept the evidence of the pending call, add the turn, finish the run when complete."""
    now = _now(now)
    job = _job(store, job)
    job_dir = _job_dir(store, job)
    if phase is None:
        exam_pending = bool((_read(job_dir / "raw" / STATE_FILE) or {}).get("pending"))
        base_pending = bool((_read(job_dir / "raw" / BASELINE_STATE_FILE) or {}).get("pending"))
        if exam_pending and base_pending:
            raise UsageError("Both an exam call and a baseline call are pending.", fix="Pass --phase exam or --phase baseline.")
        phase = "baseline" if base_pending else "exam"
    if phase == "baseline":
        return _baseline_record(store, job, execution, now)
    if phase != "exam":
        raise UsageError(f"Unknown phase {phase!r}.", fix="Use exam or baseline.")
    _, agent, agent_dir = _agent(store, job)
    plan_doc = _require_plan(job_dir, job["id"])
    state = _state(job_dir, plan_doc)
    pending = state.get("pending")
    if not pending:
        raise Refused("No call is waiting to be recorded.", fix=f"Ask for the next call with `agentfactory exam next --job {job['id']}`.")
    if state.get("ended_at"):
        raise Refused("The exam has ended.", fix="Plan a new exam.")
    entry = next((e for e in plan_doc.get("scenarios") or [] if e["id"] == pending["scenario"]), None)
    if entry is None:
        raise Refused(f"Scenario {pending['scenario']} is not in the plan.", fix="Plan the exam again.")
    sc = _frozen_scenario(store, plan_doc, agent_dir, entry)
    step = sc["when"][pending["step"] - 1]
    turn, outputs, imported = _take_turn(store, job_dir, agent, agent_dir, sc, pending, execution,
                                         _step_input(agent_dir, step))
    run_state = state["runs"].setdefault(pending["scenario"], {}).setdefault(
        str(pending["run"]), {"user": pending.get("user"), "turns": [], "outputs": [], "imported": False})
    run_state["turns"].append(turn)
    run_state.setdefault("outputs", []).append(outputs)
    run_state["imported"] = bool(run_state.get("imported")) or imported
    _add_tally(state, turn)
    state["pending"] = None
    complete = len(run_state["turns"]) >= len(sc.get("when") or [])
    then_pass = None
    evidence_rel = None
    if complete:
        doc = evidence.evidence_doc(job["id"], sc, pending["run"], "exam", run_state.get("user"), run_state["turns"],
                                    run_state["imported"], now, run_state.get("outputs"))
        path = evidence.write_evidence(job_dir, doc)
        evidence_rel = evidence.rel_to(path, job_dir)
        then_pass = doc["then_pass"]
        del state["runs"][pending["scenario"]][str(pending["run"])]
        if not state["runs"][pending["scenario"]]:
            del state["runs"][pending["scenario"]]
    work_left = _next_work(plan_doc, state, job_dir) is not None
    stop = work_left and _spent(plan_doc, state)
    if stop:
        state["budget_exhausted"] = True
    _save_state(job_dir, state)
    return {"recorded": {"scenario": pending["scenario"], "run": pending["run"], "step": pending["step"],
                         "execution_id": turn["execution_id"], "status": turn["status"], "complete": complete,
                         "evidence": evidence_rel},
            "then_pass": then_pass, "budget_remaining": _remaining(plan_doc, state), "stop": stop,
            "done": not work_left}


# ---------------------------------------------------------------------------
# Baseline runs


def _baseline_state(job_dir: Path) -> dict[str, Any]:
    return _read(job_dir / "raw" / BASELINE_STATE_FILE) or {"v": 1, "pending": None, "run": None}


def _baseline_next(store: Any, job: Any, scenario: str, now: _dt.datetime | None,
                   new_id: Callable[[], str] | None) -> dict[str, Any]:
    now = _now(now)
    new_id = new_id or new_user_id
    job = _job(store, job)
    _, agent, agent_dir = _agent(store, job)
    job_dir = _job_dir(store, job)
    _refuse_if_other(store.ws, store.client.slug, job["id"], now)
    state = _baseline_state(job_dir)
    pending = state.get("pending")
    if pending and pending.get("scenario") == scenario:
        return {**_answer(pending), "phase": "baseline"}
    if pending:
        raise Refused(f"A baseline call for {pending['scenario']} is waiting to be recorded.",
                      fix=f"Record it with `agentfactory exam record --job {job['id']} --phase baseline` first.")
    sc = _load_scenarios(agent_dir).get(scenario)
    if sc is None:
        raise Refused(f"No scenario {scenario} in agent {job['agent']}.", fix="Check the id with `agentfactory scenarios list`.")
    if sc.get("errors"):
        raise Refused(f"Scenario {scenario} has format errors.", fix=f"Run `agentfactory scenarios check --agent {job['agent']}`.")
    if sc.get("level") == "manual":
        raise Refused(f"{scenario} is a manual scenario; a person runs it.", fix="Baseline runs are for plumbing and behavior scenarios.")
    if sc.get("level") == "behavior" and not isinstance(agent.get("test_door"), dict):
        raise Refused(f"The agent has no test door, so {scenario} cannot run (baseline-not-runnable).",
                      fix="The gate rule failing-scenario-first records this case as untested behavior.")
    if not sc.get("when"):
        raise Refused(f"{scenario} has no When steps.", fix="Write its steps first.")
    user = new_id() if sc.get("level") == "behavior" else None
    call = _call_for(agent, agent_dir, sc, 1, user)
    state = {"v": 1, "pending": {"scenario": scenario, "run": 1, "step": 1, "user": user, "call": call,
                                 "dictated_at": iso(now)},
             "run": {"scenario": scenario, "user": user, "turns": [], "outputs": [], "imported": False,
                     "scenario_file": _scenario_rel(job["agent"], sc["file"])}}
    atomic_write_json(job_dir / "raw" / BASELINE_STATE_FILE, state)
    return {**_answer(state["pending"]), "phase": "baseline"}


def _baseline_record(store: Any, job: dict[str, Any], execution: str | None, now: _dt.datetime) -> dict[str, Any]:
    _, agent, agent_dir = _agent(store, job)
    job_dir = _job_dir(store, job)
    state = _baseline_state(job_dir)
    pending = state.get("pending")
    if not pending:
        raise Refused("No baseline call is waiting to be recorded.",
                      fix=f"Ask for one with `agentfactory exam next --job {job['id']} --phase baseline --scenario <id>`.")
    sc = _load_scenarios(agent_dir).get(pending["scenario"])
    if sc is None:
        raise Refused(f"Scenario {pending['scenario']} no longer exists.", fix="Start the baseline run again.")
    step = sc["when"][pending["step"] - 1]
    turn, outputs, imported = _take_turn(store, job_dir, agent, agent_dir, sc, pending, execution,
                                         _step_input(agent_dir, step))
    run = state["run"]
    run["turns"].append(turn)
    run["outputs"].append(outputs)
    run["imported"] = bool(run.get("imported")) or imported
    complete = len(run["turns"]) >= len(sc.get("when") or [])
    result: dict[str, Any] = {"recorded": {"scenario": pending["scenario"], "run": 1, "step": pending["step"],
                                           "execution_id": turn["execution_id"], "status": turn["status"],
                                           "complete": complete, "evidence": None},
                              "then_pass": None, "budget_remaining": None, "stop": False, "phase": "baseline"}
    if complete:
        doc = evidence.evidence_doc(job["id"], sc, 1, "baseline", run.get("user"), run["turns"], run["imported"], now,
                                    run["outputs"])
        path = evidence.write_evidence(job_dir, doc)
        result["recorded"]["evidence"] = evidence.rel_to(path, job_dir)
        result["then_pass"] = doc["then_pass"]
        result["failed"] = doc["pass"] is False
        (job_dir / "raw" / BASELINE_STATE_FILE).unlink()
        return result
    user = run.get("user")
    call = _call_for(agent, agent_dir, sc, pending["step"] + 1, user)
    state["pending"] = {"scenario": pending["scenario"], "run": 1, "step": pending["step"] + 1, "user": user,
                        "call": call, "dictated_at": iso(now)}
    atomic_write_json(job_dir / "raw" / BASELINE_STATE_FILE, state)
    result["next"] = _answer(state["pending"])
    return result


def baseline_result(store: Any, job: Any, scenario_id: str) -> dict[str, Any]:
    """For the gate rule ``failing-scenario-first``: did the job prove that this scenario fails?"""
    job = _job(store, job)
    _, agent, agent_dir = _agent(store, job)
    sc = _load_scenarios(agent_dir).get(scenario_id)
    level = (sc or {}).get("level")
    runnable = True
    detail = ""
    if level == "manual":
        runnable, detail = False, "manual scenario: a person runs it"
    elif level == "behavior" and not isinstance(agent.get("test_door"), dict):
        runnable, detail = False, "baseline-not-runnable"
    doc = evidence.load_evidence(evidence.evidence_path(_job_dir(store, job), scenario_id, 1, "baseline"))
    if doc is None:
        return {"exists": False, "failed": False, "runnable": runnable,
                "detail": detail or f"no baseline run of {scenario_id}"}
    failed = doc.get("then_pass") is False or any(j.get("answer") == "no" for j in doc.get("judge") or [])
    if failed:
        why = [c["check"] + " " + str(c.get("value")) for c in doc.get("checks") or [] if c.get("result") == "fail"]
        why += [f"judge q{j['q']}: no" for j in doc.get("judge") or [] if j.get("answer") == "no"]
        detail = "baseline failed: " + "; ".join(why)
    elif doc.get("then_pass") and any(j.get("answer") is None for j in doc.get("judge") or []):
        detail = "baseline passed its Then checks; Judge answers are missing"
    else:
        detail = "baseline passed"
    return {"exists": True, "failed": failed, "runnable": runnable, "detail": detail}


# ---------------------------------------------------------------------------
# Manual scenarios


MANUAL_RESULTS = ("pass", "fail", "not-run")


def record_manual(store: Any, job: Any, scenario: str, result_value: str, by: str,
                  now: _dt.datetime | None = None, reason: str | None = None) -> dict[str, Any]:
    """``exam record-manual``: the owner's answer for one planned ``manual`` scenario.

    ``not-run`` says nobody can run it honestly today; it needs a ``reason`` and counts as
    untested behavior, not as a pass and not as a failure (SPEC 8.2, 8.6).
    """
    now = _now(now)
    job = _job(store, job)
    job_dir = _job_dir(store, job)
    plan_doc = _require_plan(job_dir, job["id"])
    entry = next((e for e in plan_doc.get("scenarios") or [] if e["id"] == scenario), None)
    if entry is None:
        raise Refused(f"Scenario {scenario} is not in the exam plan.", fix="Read `agentfactory exam status`.")
    if entry.get("level") != "manual":
        raise Refused(f"{scenario} is a {entry.get('level')} scenario; only manual scenarios are recorded by hand.",
                      fix="Run it through `exam next` and `exam record`.")
    if result_value not in MANUAL_RESULTS:
        raise UsageError("--result is pass, fail or not-run.")
    by = " ".join((by or "").split())
    if not by:
        raise UsageError("--by needs the name of the person who ran it.")
    reason = " ".join((reason or "").split())
    if result_value == "not-run" and not reason:
        raise UsageError('--reason needs why nobody could run it, in the owner\'s words: --result not-run --reason "…".')
    state = _state(job_dir, plan_doc)
    entry_state: dict[str, Any] = {"result": result_value, "by": by, "at": iso(now)}
    if reason:
        entry_state["reason"] = reason
    state.setdefault("manual", {})[scenario] = entry_state
    _save_state(job_dir, state)
    return {"ok": True, "scenario": scenario, "result": result_value, "by": by, "at": iso(now),
            **({"reason": reason} if reason else {})}


# ---------------------------------------------------------------------------
# Transcripts and the judge


def transcript_path(job_dir: Path, scenario: str, run: int, phase: str = "exam") -> Path:
    name = f"{scenario}-run{run}.md" if phase == "exam" else f"baseline-{scenario}-run{run}.md"
    return job_dir / "raw" / "transcripts" / name


def render_transcript(doc: dict[str, Any], sc: dict[str, Any], agent_dir: Path) -> str:
    lines = [f"# {doc['scenario']} run {doc['run']}: {sc.get('title') or ''}".rstrip(), "",
             f"Phase: {doc.get('phase')}. Synthetic user: {doc.get('user') or 'none'}.", "",
             "Judgment lines for this transcript carry: " + json.dumps(
                 {"scenario": doc["scenario"], "run": doc["run"], "phase": doc.get("phase") or "exam"}), "",
             "## Given", "",
             (sc.get("given") or "").strip() or "(none)", "", "## Conversation", ""]
    steps = sc.get("when") or []
    for turn in doc.get("turns") or []:
        n = turn.get("n")
        lines.append(f"### Turn {n}")
        lines.append("")
        step = steps[n - 1] if isinstance(n, int) and 0 < n <= len(steps) else {"kind": "user", "value": turn.get("input")}
        if step.get("kind") == "user":
            lines.append(f"User: {step.get('value')}")
        else:
            lines.append(f"Input ({step.get('value')}):")
            lines.append("")
            try:
                payload = json.loads(read_text(agent_dir / "tests" / str(step.get("value"))))
                lines += ["```json", json.dumps(payload, ensure_ascii=False, indent=2), "```"]
            except (OSError, json.JSONDecodeError):
                lines.append("(fixture not readable)")
        lines.append("")
        replies = turn.get("replies") or []
        if replies:
            for reply in replies:
                lines.append(f"Agent: {reply}")
                lines.append("")
        else:
            lines.append("Agent: (no reply captured)")
            lines.append("")
        lines.append("Tools called: " + (", ".join(turn.get("tools_called") or []) or "none"))
        lines.append("")
    lines += ["## Questions", ""]
    for entry in doc.get("judge") or []:
        lines.append(f"{entry['q']}. {entry['question']}")
    return "\n".join(lines).rstrip() + "\n"


def _evidence_files(job_dir: Path, phase: str) -> list[Path]:
    folder = job_dir / "raw" / "evidence"
    if phase == "baseline":
        folder = folder / "baseline"
    return sorted(folder.glob("*-run*.json"))


def transcripts(store: Any, job: Any) -> dict[str, Any]:
    """``exam transcripts``: one Markdown file per run that passed its Then checks and has Judge questions."""
    job = _job(store, job)
    _, _, agent_dir = _agent(store, job)
    job_dir = _job_dir(store, job)
    scs = _load_scenarios(agent_dir)
    written = []
    judged = []
    for phase in ("exam", "baseline"):
        for path in _evidence_files(job_dir, phase):
            doc = evidence.load_evidence(path)
            if not doc or doc.get("then_pass") is not True or not doc.get("judge"):
                continue
            if phase == "baseline" and _fully_judged(doc):
                # Judged before the build: its verdict stands and it is not put before the judge again.
                judged.append({"scenario": doc["scenario"], "run": doc["run"], "phase": phase})
                continue
            sc = scs.get(doc["scenario"]) or {}
            target = transcript_path(job_dir, doc["scenario"], doc["run"], phase)
            atomic_write_text(target, render_transcript(doc, sc, agent_dir))
            written.append({"scenario": doc["scenario"], "run": doc["run"], "phase": phase,
                            "path": evidence.rel_to(target, job_dir), "questions": len(doc["judge"])})
    return {"ok": True, "transcripts": written, "already_judged": judged, "judgments_file": JUDGMENTS_FILE}


def _fully_judged(doc: dict[str, Any]) -> bool:
    entries = doc.get("judge") or []
    return bool(entries) and all(j.get("answer") in ("yes", "no") for j in entries)


def _norm_quote(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def judge(store: Any, job: Any) -> dict[str, Any]:
    """``exam judge``: ingest ``judgments.jsonl``; reject any line whose quote is not verbatim in the transcript."""
    job = _job(store, job)
    job_dir = _job_dir(store, job)
    path = job_dir / JUDGMENTS_FILE
    if not path.is_file():
        raise Refused(f"{JUDGMENTS_FILE} does not exist in the job folder.",
                      fix="Have the judge answer the transcripts into judgments.jsonl first.")
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    ignored: list[dict[str, Any]] = []
    docs: dict[Path, dict[str, Any]] = {}
    settled: dict[Path, bool] = {}
    for number, line in enumerate(read_text(path).split("\n"), start=1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            rejected.append({"line": number, "reason": "not valid JSON"})
            continue
        if not isinstance(item, dict):
            rejected.append({"line": number, "reason": "not a JSON object"})
            continue
        scenario, run, q = item.get("scenario"), item.get("run"), item.get("q")
        phase = item.get("phase")
        if phase is None and isinstance(scenario, str) and isinstance(run, int):
            # A line that does not say: the exam run when there is one, else the baseline run.
            has_exam = evidence.evidence_path(job_dir, scenario, run, "exam").is_file()
            has_base = evidence.evidence_path(job_dir, scenario, run, "baseline").is_file()
            phase = "baseline" if has_base and not has_exam else "exam"
        phase = phase or "exam"
        answer, quote = item.get("answer"), item.get("quote")
        where = {"line": number, "scenario": scenario, "run": run, "q": q}
        if phase not in ("exam", "baseline") or not isinstance(scenario, str) or not isinstance(run, int) \
                or not isinstance(q, int):
            rejected.append({**where, "reason": "scenario, run and q are required"})
            continue
        if answer not in ("yes", "no"):
            rejected.append({**where, "reason": "answer must be yes or no"})
            continue
        epath = evidence.evidence_path(job_dir, scenario, run, phase)
        doc = docs.get(epath) or evidence.load_evidence(epath)
        if doc is None:
            rejected.append({**where, "reason": "no evidence for that run"})
            continue
        if epath not in settled:
            settled[epath] = phase == "baseline" and _fully_judged(doc)
        if settled[epath]:
            ignored.append({**where, "reason": "that baseline run was already judged; its verdict stands"})
            continue
        if doc.get("then_pass") is not True:
            rejected.append({**where, "reason": "that run failed its Then checks; it is not judged"})
            continue
        entry = next((j for j in doc.get("judge") or [] if j.get("q") == q), None)
        if entry is None:
            rejected.append({**where, "reason": f"the scenario has no Judge question {q}"})
            continue
        tpath = transcript_path(job_dir, scenario, run, phase)
        if not tpath.is_file():
            rejected.append({**where, "reason": "no transcript for that run; run `exam transcripts` first"})
            continue
        if not isinstance(quote, str) or not _norm_quote(quote):
            rejected.append({**where, "reason": "quote is empty"})
            continue
        if _norm_quote(quote) not in read_text(tpath).replace("\r\n", "\n"):
            rejected.append({**where, "reason": "quote does not appear verbatim in the transcript"})
            continue
        entry["answer"] = answer
        entry["quote"] = quote
        doc["pass"] = evidence.compute_pass(doc.get("then_pass"), doc.get("judge") or [])
        docs[epath] = doc
        accepted.append(where)
    for epath, doc in docs.items():
        atomic_write_json(epath, doc)
    runs = [{"scenario": d["scenario"], "run": d["run"], "phase": d.get("phase"), "pass": d.get("pass")}
            for d in docs.values()]
    return {"ok": not rejected, "accepted": len(accepted), "rejected": rejected, "ignored": ignored, "runs": runs}


# ---------------------------------------------------------------------------
# Results, calibration, status


def calibration(agent_dir: Path) -> dict[str, Any]:
    """Judge agreement per question from ``tests/judge-labels.jsonl``."""
    groups: dict[tuple[str, int], dict[str, Any]] = {}
    for label in read_jsonl(Path(agent_dir) / "tests" / LABELS_FILE):
        if not isinstance(label, dict) or not label.get("scenario") or not isinstance(label.get("q"), int):
            continue
        if label.get("judge") not in ("yes", "no") or label.get("owner") not in ("yes", "no"):
            continue
        key = (str(label["scenario"]), label["q"])
        group = groups.setdefault(key, {"scenario": key[0], "q": key[1], "question": None, "labels": 0, "agree": 0})
        group["labels"] += 1
        group["agree"] += 1 if label["judge"] == label["owner"] else 0
        if label.get("question"):
            group["question"] = label["question"]
    questions = []
    for key in sorted(groups):
        group = groups[key]
        group["agreement"] = round(group["agree"] / group["labels"], 4)
        group["uncalibrated"] = group["labels"] >= CALIBRATION_MIN_LABELS and \
            group["agreement"] < CALIBRATION_MIN_AGREEMENT
        questions.append(group)
    return {"questions": questions,
            "uncalibrated": [{k: q[k] for k in ("scenario", "q", "question", "labels", "agreement")}
                             for q in questions if q["uncalibrated"]]}


def scenario_results(plan_doc: dict[str, Any], state: dict[str, Any], job_dir: Path) -> list[dict[str, Any]]:
    """Per planned scenario: ``pass``, ``fail``, ``incomplete``, ``pending-judge``, ``skipped``, ``not-recorded``
    or, for a manual one the owner could not run, ``not-run``."""
    out = []
    for entry in plan_doc.get("scenarios") or []:
        item: dict[str, Any] = {"scenario": entry["id"], "level": entry.get("level"), "runs": []}
        if entry.get("skipped"):
            out.append({**item, "result": "skipped", "reason": entry["skipped"]})
            continue
        if entry.get("level") == "manual":
            manual = (state.get("manual") or {}).get(entry["id"])
            if manual:
                out.append({**item, "result": manual["result"], "by": manual.get("by"), "at": manual.get("at"),
                            **({"reason": manual["reason"]} if manual.get("reason") else {})})
            else:
                out.append({**item, "result": "not-recorded"})
            continue
        statuses = []
        for run in range(1, int(entry.get("runs") or 1) + 1):
            doc = evidence.load_evidence(evidence.evidence_path(job_dir, entry["id"], run))
            if doc is None:
                status = "missing"
            elif doc.get("then_pass") is False or doc.get("pass") is False:
                status = "fail"
            elif doc.get("pass") is True:
                status = "pass"
            else:
                status = "pending-judge"
            item["runs"].append({"run": run, "result": status, "imported": bool((doc or {}).get("imported"))})
            statuses.append(status)
        if "fail" in statuses:
            result_value = "fail"
        elif "missing" in statuses:
            result_value = "incomplete"
        elif "pending-judge" in statuses:
            result_value = "pending-judge"
        else:
            result_value = "pass"
        out.append({**item, "result": result_value})
    return out


def _empty_block() -> dict[str, Any]:
    return {"mode": None, "scenarios": 0, "passed": 0, "failed": [], "known_failing": [], "skipped": [],
            "manual": [], "executions": 0,
            "tokens": {"input": 0, "output": 0, "cache_read": None}, "budget_exhausted": False,
            "imported_evidence": 0, "untested_behavior": False, "uncalibrated_questions": [], "results": []}


#: ``exam.results[].result`` (SPEC 8.6) for each per-scenario result of :func:`scenario_results`.
RESULT_OF = {"pass": "pass", "fail": "fail", "skipped": "skipped", "incomplete": "missing",
             "pending-judge": "missing", "not-recorded": "missing"}


def result_entries(plan_doc: dict[str, Any], results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``exam.results`` of ``gate.json``: one entry per planned scenario, in plan order (SPEC 8.6).

    ``runs`` is the number of planned runs and ``passed`` the number that passed.
    A scenario with no complete result (runs or Judge answers missing, a manual
    scenario not recorded) is ``missing``; a manual one is ``manual-pass``,
    ``manual-fail`` or ``manual-not-run``. Evidence under ``raw/`` is not kept: this list is the record.
    """
    planned = {e["id"]: e for e in plan_doc.get("scenarios") or [] if isinstance(e, dict) and e.get("id")}
    out = []
    for item in results:
        entry = planned.get(item["scenario"]) or {}
        runs = entry.get("runs") if isinstance(entry.get("runs"), int) and entry.get("runs") > 0 else 1
        level = item.get("level")
        if level == "manual" and item["result"] in MANUAL_RESULTS:
            value = "manual-" + item["result"]
            passed = 1 if item["result"] == "pass" else 0
        else:
            value = RESULT_OF.get(item["result"], "missing")
            passed = sum(1 for run in item.get("runs") or [] if run.get("result") == "pass")
        out.append({"scenario": item["scenario"], "level": level, "runs": runs, "passed": passed, "result": value})
    return out


def result(store: Any, job: Any, draft_versions: dict[str, str] | None = None,
           required: str | None = None, known_failing: set[str] | None = None) -> dict[str, Any]:
    """The exam as the gate judges it (SPEC 8.6 step 9).

    ``draft_versions``: ``{key: versionId}`` of the draft exports; ``required``: the
    mode the gate requires; ``known_failing``: scenario ids the owner accepted as
    failing (``debt.json``, SPEC 8.5): their failure is listed in ``known_failing``
    of the block and is not a problem. Returns ``exists``, ``ended``, ``void``, ``valid``,
    ``problems``, ``frozen_changed``, ``versions`` (recorded at begin) and
    ``block`` (the ``exam`` object of ``gate.json``).
    """
    job = _job(store, job)
    slug, agent, agent_dir = _agent(store, job)
    job_dir = _job_dir(store, job)
    jid = job["id"]
    plan_doc = _plan(job_dir)
    calib = calibration(agent_dir)
    if plan_doc is None:
        block = _empty_block()
        block["uncalibrated_questions"] = calib["uncalibrated"]
        return {"exists": False, "ended": False, "void": False, "valid": False,
                "problems": [f"No exam was planned for this job. Run `agentfactory exam plan --job {jid}` and run it."],
                "frozen_changed": [], "versions": {}, "block": block, "scenarios": []}
    state = _state(job_dir, plan_doc)
    problems: list[str] = []
    ended = bool(state.get("ended_at"))
    void = bool(state.get("void"))
    versions = {k: (v or {}).get("version_id") for k, v in (state.get("versions") or {}).items()}
    if not state.get("begun_at"):
        problems.append(f"The exam was planned but never begun. Run `agentfactory exam begin --job {jid}` and the loop.")
    elif not ended:
        problems.append(f"The exam has not ended. Fetch every workflow again and run `agentfactory exam end --job {jid}`.")
    if void:
        problems.append(f"The exam is void ({state.get('void_reason')}). Plan the exam again and rerun it on the current draft.")
    if draft_versions is not None and state.get("begun_at"):
        for key, version in sorted(draft_versions.items()):
            if versions.get(key) != version:
                problems.append(f"The exam ran on version {versions.get(key)} of {key}, but the draft export is "
                                f"{version}. Plan and run the exam again on the current draft.")
    if required is not None and MODE_RANK.get(plan_doc.get("mode"), 0) < MODE_RANK.get(required, 0):
        problems.append(f"The exam was {plan_doc.get('mode')}, but a {required} exam is required. "
                        f"Plan again with `agentfactory exam plan --job {jid} --mode {required}`.")
    frozen_changed = _frozen_changed(plan_doc, store.client.dir, slug)
    if frozen_changed:
        problems.append("Scenario files or fixtures changed after the exam was planned: " + ", ".join(frozen_changed)
                        + ". The exam is frozen at the plan: plan it again and rerun it.")
    results = scenario_results(plan_doc, state, job_dir)
    no_result = [r for r in results if r["result"] in ("incomplete", "pending-judge")]
    if no_result:
        listed = ", ".join(f"{r['scenario']} ({'runs missing' if r['result'] == 'incomplete' else 'Judge answers missing'})"
                           for r in no_result)
        problems.append(f"No result yet for: {listed}. Finish the loop (`exam next` / `exam record`), then "
                        "`exam transcripts` and `exam judge`.")
    known_ids = set(known_failing or ())
    failed = [r["scenario"] for r in results if r["result"] == "fail" and r["scenario"] not in known_ids]
    accepted_failing = [r["scenario"] for r in results if r["result"] == "fail" and r["scenario"] in known_ids]
    if failed:
        problems.append("Scenarios failed: " + ", ".join(failed) + ". Read their evidence and send the job back to build.")
    not_recorded = [r["scenario"] for r in results if r["result"] == "not-recorded"]
    if not_recorded:
        problems.append("Manual scenarios not recorded: " + ", ".join(not_recorded) +
                        f". A person runs them; record each with `agentfactory exam record-manual --job {jid} "
                        "--scenario <id> --result pass|fail|not-run --by <name>` (`not-run` also needs "
                        '`--reason "…"`).')
    if state.get("budget_exhausted"):
        problems.append("The exam budget was spent before every run was recorded. Raise exam.max_tokens_per_run or "
                        "exam.max_executions_per_run in project.json with the owner, or plan fewer scenarios, then "
                        "plan again.")
    imported = 0
    for path in _evidence_files(job_dir, "exam"):
        doc = evidence.load_evidence(path)
        if doc and doc.get("imported"):
            imported += 1
    tally = state.get("tally") or {}
    tokens = tally.get("tokens") or {}
    skipped = [{"scenario": r["scenario"], "reason": r["reason"]} for r in results if r["result"] == "skipped"]
    not_run = [r for r in results if r["result"] == "not-run"]
    block = {
        "mode": plan_doc.get("mode"), "scenarios": len(results),
        "passed": sum(1 for r in results if r["result"] == "pass"), "failed": failed,
        "known_failing": accepted_failing, "skipped": skipped,
        "manual": [{"scenario": r["scenario"], "result": r["result"], "by": r.get("by"),
                    **({"reason": r["reason"]} if r.get("reason") else {})}
                   for r in results if r["level"] == "manual"],
        "executions": tally.get("executions") or 0,
        "tokens": {"input": tokens.get("input") or 0, "output": tokens.get("output") or 0,
                   "cache_read": tokens.get("cache_read")},
        "budget_exhausted": bool(state.get("budget_exhausted")), "imported_evidence": imported,
        "untested_behavior": any(s["reason"] == "no-test-door" for s in skipped) or bool(not_run),
        "uncalibrated_questions": calib["uncalibrated"],
        "results": result_entries(plan_doc, results),
    }
    return {"exists": True, "ended": ended, "void": void, "valid": not problems, "problems": problems,
            "frozen_changed": frozen_changed, "versions": versions, "block": block, "scenarios": results}


def status(store: Any, job: Any, now: _dt.datetime | None = None) -> dict[str, Any]:
    """``exam status``: where the exam stands, the tally, per-scenario results, judge calibration."""
    now = _now(now)
    job = _job(store, job)
    _, _, agent_dir = _agent(store, job)
    job_dir = _job_dir(store, job)
    plan_doc = _plan(job_dir)
    calib = calibration(agent_dir)
    baseline_runs = []
    for path in _evidence_files(job_dir, "baseline"):
        doc = evidence.load_evidence(path) or {}
        baseline_runs.append({"scenario": doc.get("scenario"), "then_pass": doc.get("then_pass"), "pass": doc.get("pass")})
    base = {"job": job["id"], "calibration": calib, "baseline": baseline_runs,
            "baseline_pending": (_read(job_dir / "raw" / BASELINE_STATE_FILE) or {}).get("pending")}
    if plan_doc is None:
        return {**base, "planned": False, "stage": "not-planned"}
    state = _state(job_dir, plan_doc)
    full = result(store, job)
    if not state.get("begun_at"):
        stage = "planned"
    elif state.get("void"):
        stage = "void"
    elif state.get("ended_at"):
        stage = "ended"
    else:
        stage = "running"
    holder = _lock_holder(store.ws, now)
    return {**base, "planned": True, "stage": stage, "exam": plan_doc.get("exam"), "mode": plan_doc.get("mode"),
            "required_mode": plan_doc.get("required_mode"), "begun_at": state.get("begun_at"),
            "ended_at": state.get("ended_at"), "void": state.get("void"), "void_reason": state.get("void_reason"),
            "versions": full["versions"], "pending": state.get("pending"), "tally": state.get("tally"),
            "budget": plan_doc.get("budget"), "budget_remaining": _remaining(plan_doc, state),
            "budget_exhausted": state.get("budget_exhausted"), "scenarios": full["scenarios"],
            "frozen_changed": full["frozen_changed"], "valid": full["valid"], "problems": full["problems"],
            "lock": holder}


# ---------------------------------------------------------------------------
# Exploration (the conversation lens)


def _explore_dir(job_dir: Path) -> Path:
    return job_dir / "raw" / "exploration"


def _explore_state(job_dir: Path) -> dict[str, Any]:
    return _read(_explore_dir(job_dir) / "state.json") or {"v": 1, "executions": 0, "sessions": [], "pending": None}


def explore_next(store: Any, job: Any, text: str, new_session: bool = False, now: _dt.datetime | None = None,
                 new_id: Callable[[], str] | None = None) -> dict[str, Any]:
    """``exam explore-next``: one free message through the test door, within ``max_exploratory_executions``."""
    from .project import setting

    now = _now(now)
    new_id = new_id or new_user_id
    job = _job(store, job)
    _, agent, agent_dir = _agent(store, job)
    job_dir = _job_dir(store, job)
    if not isinstance(agent.get("test_door"), dict):
        raise Refused("The agent has no test door, so there is nothing to explore.",
                      fix="The conversation lens is dropped for an agent without a test door.")
    text = (text or "").strip()
    if not text:
        raise UsageError('--text needs the message to send.')
    _refuse_if_other(store.ws, store.client.slug, job["id"], now)
    state = _explore_state(job_dir)
    pending = state.get("pending")
    if pending:
        if pending.get("text") == text and not new_session:
            return {**_answer(pending), "session": pending["session"]}
        raise Refused("An exploration call is waiting to be recorded.",
                      fix=f"Record it with `agentfactory exam explore-record --job {job['id']}` first.")
    limit = setting(_project(store), "exam", "max_exploratory_executions")
    if isinstance(limit, int) and state.get("executions", 0) >= limit:
        return {"done": False, "stop": True, "scenario": None, "run": None, "step": None, "call": None,
                "reason": f"The exploration budget of {limit} executions is spent."}
    sessions = state.setdefault("sessions", [])
    if new_session or not sessions:
        sessions.append({"n": len(sessions) + 1, "user": new_id(), "started_at": iso(now), "turns": []})
    session = sessions[-1]
    step = len(session["turns"]) + 1
    call = behavior_call(agent, agent_dir, {"kind": "user", "value": text}, session["user"])
    state["pending"] = {"scenario": None, "run": None, "session": session["n"], "step": step, "user": session["user"],
                        "text": text, "call": call, "dictated_at": iso(now)}
    atomic_write_json(_explore_dir(job_dir) / "state.json", state)
    return {**_answer(state["pending"]), "session": session["n"]}


def render_session(session: dict[str, Any]) -> str:
    lines = [f"# Exploration session {session['n']}", "", f"Synthetic user: {session.get('user')}.", ""]
    for turn in session.get("turns") or []:
        lines += [f"## Turn {turn['n']}", "", f"User: {turn.get('input')}", ""]
        for reply in turn.get("replies") or ["(no reply captured)"]:
            lines += [f"Agent: {reply}", ""]
        lines.append("Tools called: " + (", ".join(turn.get("tools_called") or []) or "none") +
                     f". Status: {turn.get('status')}.")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def explore_record(store: Any, job: Any, execution: str | None = None, now: _dt.datetime | None = None) -> dict[str, Any]:
    """``exam explore-record``: accept the pending exploration call and render ``session-<N>.md``."""
    from .project import setting

    now = _now(now)
    job = _job(store, job)
    _, agent, agent_dir = _agent(store, job)
    job_dir = _job_dir(store, job)
    state = _explore_state(job_dir)
    pending = state.get("pending")
    if not pending:
        raise Refused("No exploration call is waiting to be recorded.",
                      fix=f"Ask for one with `agentfactory exam explore-next --job {job['id']} --text \"...\"`.")
    turn, _, _ = _take_turn(store, job_dir, agent, agent_dir, None, pending, execution, pending["text"])
    session = next(s for s in state["sessions"] if s["n"] == pending["session"])
    session["turns"].append(turn)
    state["executions"] = state.get("executions", 0) + 1
    state["pending"] = None
    atomic_write_json(_explore_dir(job_dir) / "state.json", state)
    target = _explore_dir(job_dir) / f"session-{session['n']}.md"
    atomic_write_text(target, render_session(session))
    limit = setting(_project(store), "exam", "max_exploratory_executions")
    remaining = (limit - state["executions"]) if isinstance(limit, int) else None
    return {"recorded": {"session": session["n"], "step": turn["n"], "execution_id": turn["execution_id"],
                         "status": turn["status"], "replies": turn["replies"]},
            "transcript": evidence.rel_to(target, job_dir), "remaining": remaining,
            "stop": remaining is not None and remaining <= 0}


# ---------------------------------------------------------------------------
# Commands


def register(sub: Any, common: Any) -> None:
    from .runtime import group, leaf

    g = group(sub, "exam", "Run an agent's scenarios against its draft (SPEC 8.2).", common)
    p = leaf(g, "plan", "Choose the mode and scenarios and freeze them into exam-plan.json.", common)
    p.add_argument("--job", required=True)
    p.add_argument("--mode", choices=sorted(MODE_RANK), help="only to make the exam heavier than required")
    p.set_defaults(handler=_h_plan)
    p = leaf(g, "begin", "Record the draft versions (fresh captures) and take the exam lock.", common)
    p.add_argument("--job", required=True)
    p.set_defaults(handler=_h_begin)
    p = leaf(g, "next", "The next call to make, complete.", common)
    p.add_argument("--job", required=True)
    p.add_argument("--phase", choices=["exam", "baseline"], default="exam")
    p.add_argument("--scenario")
    p.set_defaults(handler=_h_next)
    p = leaf(g, "record", "Record the evidence of the call just made.", common)
    p.add_argument("--job", required=True)
    p.add_argument("--execution", help="the execution id, when the call's result does not say it")
    p.add_argument("--phase", choices=["exam", "baseline"])
    p.set_defaults(handler=_h_record)
    p = leaf(g, "end", "Check the versions again and release the lock.", common)
    p.add_argument("--job", required=True)
    p.set_defaults(handler=_h_end)
    p = leaf(g, "transcripts", "Render transcripts of passing runs that have Judge questions.", common)
    p.add_argument("--job", required=True)
    p.set_defaults(handler=lambda c: (transcripts(_store(c), _jid(c)), 0, ""))
    p = leaf(g, "judge", "Ingest judgments.jsonl (quotes must be verbatim).", common)
    p.add_argument("--job", required=True)
    p.set_defaults(handler=_h_judge)
    p = leaf(g, "record-manual", "Record a person's result for a manual scenario.", common)
    p.add_argument("--job", required=True)
    p.add_argument("--scenario", required=True)
    p.add_argument("--result", required=True, choices=list(MANUAL_RESULTS))
    p.add_argument("--by", required=True)
    p.add_argument("--reason", help="Why nobody could run it (required with --result not-run).")
    p.set_defaults(handler=_h_record_manual)
    p = leaf(g, "status", "Where the exam stands.", common)
    p.add_argument("--job", required=True)
    p.set_defaults(handler=lambda c: (status(_store(c), _jid(c)), 0, ""))
    p = leaf(g, "explore-next", "A free message through the test door (conversation lens).", common)
    p.add_argument("--job", required=True)
    p.add_argument("--text", required=True)
    p.add_argument("--new-session", action="store_true")
    p.set_defaults(handler=_h_explore_next)
    p = leaf(g, "explore-record", "Record the exploration call just made.", common)
    p.add_argument("--job", required=True)
    p.add_argument("--execution")
    p.set_defaults(handler=_h_explore_record)


def _store(ctx: Any) -> Any:
    from .jobs import JobStore

    return JobStore(ctx.client, ctx.flows)


def _jid(ctx: Any) -> str:
    return _store(ctx).resolve_id(ctx.args.job)


def _h_plan(ctx: Any) -> tuple[Any, int, str]:
    out = plan(_store(ctx), _jid(ctx), mode=ctx.args.mode)
    return out, 0, f"Exam {out['exam']} planned: {out['mode']}, {len(out['scenarios'])} scenario(s)."


def _h_begin(ctx: Any) -> tuple[Any, int, str]:
    out = begin(_store(ctx), _jid(ctx))
    return out, 0, "Exam begun; the exam lock is held."


def _h_next(ctx: Any) -> tuple[Any, int, str]:
    out = next_call(_store(ctx), _jid(ctx), phase=ctx.args.phase, scenario=ctx.args.scenario)
    if out.get("done"):
        return out, 0, "Every planned run is recorded."
    if out.get("stop"):
        return out, 0, out.get("reason") or "Stop."
    return out, 0, f"Next: {out['scenario']} run {out['run']} step {out['step']} ({out['call']['tool']})."


def _h_record(ctx: Any) -> tuple[Any, int, str]:
    out = record(_store(ctx), _jid(ctx), execution=ctx.args.execution, phase=ctx.args.phase)
    return out, 0, "Recorded." + (" Budget spent: stop." if out.get("stop") else "")


def _h_end(ctx: Any) -> tuple[Any, int, str]:
    out = end(_store(ctx), _jid(ctx))
    return out, 0, "Exam ended; versions unchanged."


def _h_judge(ctx: Any) -> tuple[Any, int, str]:
    out = judge(_store(ctx), _jid(ctx))
    if out["rejected"]:
        return out, 2, f"{len(out['rejected'])} judgment line(s) rejected."
    return out, 0, f"{out['accepted']} judgment(s) recorded."


def _h_record_manual(ctx: Any) -> tuple[Any, int, str]:
    a = ctx.args
    out = record_manual(_store(ctx), _jid(ctx), a.scenario, a.result, a.by, reason=getattr(a, "reason", None))
    return out, 0, f"{a.scenario}: {a.result} (by {out['by']})."


def _h_explore_next(ctx: Any) -> tuple[Any, int, str]:
    out = explore_next(_store(ctx), _jid(ctx), ctx.args.text, new_session=ctx.args.new_session)
    return out, 0, out.get("reason") or f"Session {out.get('session')}, step {out.get('step')}."


def _h_explore_record(ctx: Any) -> tuple[Any, int, str]:
    out = explore_record(_store(ctx), _jid(ctx), execution=ctx.args.execution)
    return out, 0, f"Recorded; {out['transcript']}."
