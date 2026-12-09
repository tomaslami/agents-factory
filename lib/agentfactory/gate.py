"""The gate (SPEC section 8.6): ``agentfactory gate ID``.

Decides, from files and recorded connector calls only, whether a job's draft may
go on to review and delivery. The steps run in the order of SPEC 8.6 and stop at
the first hard failure (steps 2, 3 and 5); the later steps (gate rules, structure,
exam) each add every failure they find to ``reasons``:

1. Workspace gate lock (``locks/gate.lock``; a held lock is a refusal, a stale one
   is taken over).
2. Policy files: ``project.json``, ``risk-map.json`` or the agent's ``debt.json``
   changed since the job was created (the file baseline) -> fail.
3. The ``draft`` export of every non-utility workflow: present, not stale, and
   confirmed by a fresh capture of the same ``versionId``.
4. Changes and their risk (:func:`risk.assess_job`; it also loads the baselines).
5. Attribution: a draft-changing capture on a workflow of the agent, taken since
   the job was created, made by anyone but the builder -> fail. When none of them
   carries an ``agent_type`` -> a warning instead.
6. The flow's gate rules.
7. Structure check and known debt.
8. Risk and required weight (a job whose exam skipped behavior scenarios is red);
   the plan is upgraded when a heavier weight is needed.
9. Mode and exam (``full``, ``by-risk`` -> ``full`` / ``light``, ``restore``, ``audit``).
10. ``reviews_required``.
11. ``gate.json`` in the job folder, ``job.gate`` and ``job.risk``; the lock is released.

Exit codes: 0 the gate passed; 2 it ran and failed (the JSON is the verdict, and
``gate.json`` is written) or it could not run (a refusal with a reason); 1 an
internal error.

API: :func:`run` (the verdict dict), and the small step functions the tests aim
at: :func:`policy_changes`, :func:`check_exports`, :func:`workflow_calls`,
:func:`attribution`, :func:`is_builder`, :func:`apply_rules`, :data:`RULES`,
:func:`structure`, :func:`classify`, :func:`judge_exam`, :func:`reviews_required`,
:func:`prompt_changed`, :func:`can_auto_publish`, :func:`acquire_lock`.
"""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Any, Callable

from . import baseline as _baseline
from . import captures
from . import debt as _debt
from . import diff as _diff
from . import exam as _exam
from . import export as _export
from . import jobs as _jobs
from . import lint as _lint
from . import releases
from . import risk as _risk
from . import scenarios as _scenarios
from . import weight as _weight
from .agents import load_agent
from .errors import Refused
from .lock import GATE_LOCK, FileLock, LockHeld
from .project import load_project
from .util import atomic_write_json, file_hash, iso, parse_iso, read_json, utc_now

GATE_FILE = "gate.json"
ROLLBACK_FILE = "rollback.json"
EXAM_MODES = ("full", "by-risk")
NO_EXAM_MODES = ("restore", "audit")
CHANGE_CLASSES = ("draft-changing", "settings-changing")
COSMETIC = ("node-moved", "notes")


class _Stop(Exception):
    """A hard failure: the remaining steps do not run."""


# ---------------------------------------------------------------------------
# The verdict


def _empty_counts() -> dict[str, int]:
    return {"nodes_changed": 0, "files_changed": 0}


def _empty_exam() -> dict[str, Any]:
    return {"mode": None, "scenarios": 0, "passed": 0, "failed": [], "known_failing": [], "skipped": [],
            "manual": [], "executions": 0,
            "tokens": {"input": 0, "output": 0, "cache_read": None}, "budget_exhausted": False,
            "imported_evidence": 0, "untested_behavior": False, "uncalibrated_questions": [], "results": []}


def _initial_mode(gate_mode: str) -> str:
    """The mode reported before the exam step decides it (``by-risk`` counts as full until risk is known)."""
    return "full" if gate_mode in EXAM_MODES else gate_mode


class Verdict:
    """What the gate finds, step by step; :meth:`document` is ``gate.json``."""

    def __init__(self, gate_mode: str, weight: str | None) -> None:
        self.mode = _initial_mode(gate_mode)
        self.risk = "unknown"
        self.weight_required = weight
        self.versions: dict[str, dict[str, Any]] = {}
        self.can_auto_publish = False
        self.reviews_required: list[str] = []
        self.reasons: list[str] = []
        self.warnings: list[str] = []
        self.rules: list[dict[str, Any]] = []
        self.structure: list[dict[str, Any]] = []
        self.changes: list[dict[str, Any]] = []
        self.counts = _empty_counts()
        self.exam = _empty_exam()
        self.untested_behavior = False

    @property
    def passed(self) -> bool:
        return not self.reasons

    def document(self, at: str) -> dict[str, Any]:
        return {
            "pass": self.passed, "mode": self.mode, "risk": self.risk, "weight_required": self.weight_required,
            "versions": self.versions, "can_auto_publish": self.can_auto_publish,
            "reviews_required": self.reviews_required, "reasons": self.reasons, "warnings": self.warnings,
            "rules": self.rules, "structure": self.structure, "changes": self.changes, "counts": self.counts,
            "exam": self.exam, "at": at,
        }


# ---------------------------------------------------------------------------
# Step 1: the lock


def acquire_lock(store: Any, job_id: str) -> FileLock:
    """Take the workspace gate lock; a held lock is refused (exit 2) naming who holds it."""
    lock = FileLock(store.ws.locks_dir / GATE_LOCK, label="workspace gate lock", stale_pid=True,
                    info={"command": "gate", "client": store.client.slug, "job": job_id})
    try:
        lock.acquire()
    except LockHeld as exc:
        holder = exc.details.get("holder") or {}
        who = (f"the gate of job {holder['job']} (client {holder.get('client')})" if holder.get("job")
               else "another process")
        raise Refused(f"The workspace gate lock is held by {who}, PID {holder.get('pid', 'unknown')}, since "
                      f"{holder.get('started_at', 'unknown')}. One gate runs at a time in a workspace.",
                      fix=exc.fix, lock=exc.details.get("lock"), holder=holder) from exc
    return lock


# ---------------------------------------------------------------------------
# Step 2: policy files


def policy_changes(store: Any, job: dict[str, Any]) -> list[str]:
    """Reasons for every policy file (``project.json``, ``risk-map.json``, the agent's ``debt.json``)
    that differs from the job's file baseline. A missing baseline is a reason too."""
    jid = job["id"]
    base = _baseline.load(store.job_dir(jid))
    if base is None:
        return [f"The job's file baseline (raw/baseline-files.json) is missing, so the gate cannot tell whether "
                f"project.json, risk-map.json or debt.json changed during the job. Cancel job {jid} and create a "
                "new one: the baseline is written when a job is created."]
    compared = _baseline.compare(store.client.dir, base, job.get("agent"))
    out = []
    for how in ("changed", "added", "removed"):
        for path in compared[how]:
            if _diff.classify_path(path, job.get("agent")) == "policy-file":
                out.append(f"{path} was {how} since job {jid} was created. A policy change is its own conversation "
                           "with the owner: restore the file as it was when the job began, or cancel this job and "
                           "open a new one once the owner agreed to the change.")
    return out


# ---------------------------------------------------------------------------
# Step 3: draft exports


def check_exports(store: Any, job: dict[str, Any], agent: dict[str, Any], now: _dt.datetime,
                  live_too: bool = False) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """``(draft exports by key, reasons)`` for every non-utility workflow of the agent.

    A missing, foreign or stale export is a reason, and so is the lack of a fresh
    capture that confirms the export's ``version_id``. With ``live_too`` a live
    export that exists is checked for staleness as well (the ``audit`` mode).
    """
    jid = job["id"]
    job_dir = store.job_dir(jid)
    ws = store.ws
    drafts: dict[str, dict[str, Any]] = {}
    reasons: list[str] = []
    take = f"`agentfactory export take --job {jid} --as draft`"
    for workflow in _export.agent_workflows(agent, include_utility=False):
        key, workflow_id = workflow["key"], str(workflow["id"])
        export = _export.load_export(job_dir, key, "draft")
        if export is None:
            reasons.append(f"There is no draft export of workflow {key}. Fetch the draft (get_workflow_details with "
                           f'{{"workflowId": "{workflow_id}", "detailLevel": "full"}}), then run {take}.')
            continue
        if str(export.get("workflow_id")) != workflow_id:
            reasons.append(f"The draft export of {key} is of workflow {export.get('workflow_id')}, but agent.json "
                           f"binds {key} to {workflow_id}. Fetch the right workflow and run {take} again.")
            continue
        drafts[key] = export
        why = _export.stale_reason(ws, export, now)
        if why:
            reasons.append(f"The draft export of {key} is stale: {why} Fetch the workflow again (level full) and "
                           f"run {take}.")
            continue
        ok, why = _export.confirm_fresh(ws, export, now)
        if not ok:
            reasons.append(f"The draft export of {key} has no fresh confirmation: {why}")
            continue
        if live_too:
            live = _export.load_export(job_dir, key, "live")
            why = _export.stale_reason(ws, live, now) if live else None
            if why:
                reasons.append(f"The live export of {key} is stale: {why} Fetch the workflow again (level full, "
                               f"and get_workflow_version for the published version) and run {take}.")
    return drafts, reasons


def _versions(drafts: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {key: {"workflow_id": e.get("workflow_id"), "version_id": e.get("version_id"), "sha256": e.get("sha256")}
            for key, e in drafts.items()}


# ---------------------------------------------------------------------------
# Step 5: attribution (and the capture scan shared with no-workflow-changes)


def is_builder(agent_type: Any) -> bool:
    """The builder role agent: ``builder``, or anything ending in ``:builder`` (``agentfactory:builder``)."""
    return isinstance(agent_type, str) and (agent_type == "builder" or agent_type.endswith(":builder"))


def _key_of(agent: dict[str, Any]) -> dict[str, str]:
    return {str(w["id"]): w["key"] for w in agent.get("workflows") or []
            if isinstance(w, dict) and w.get("id") and w.get("key")}


def workflow_calls(ws: Any, agent: dict[str, Any], since: _dt.datetime | str | None,
                   classes: tuple[str, ...] = ("draft-changing",)) -> list[captures.CaptureRef]:
    """Captures newer than ``since`` of a call in one of ``classes`` on a workflow of the agent, oldest first.

    Every capture counts, whether ``ok`` or not: an unparsed response does not
    prove that the call failed.
    """
    ids = _key_of(agent)
    out = []
    for ref in captures.iter_captures(ws, since=since, newest_first=False):
        if ref.tool not in captures.DRAFT_CHANGING:
            continue
        if not set(captures.call_classes(ref.tool, ref.input)) & set(classes):
            continue
        if captures.workflow_id_of(ref) in ids:
            out.append(ref)
    return out


def _describe(ref: captures.CaptureRef, agent: dict[str, Any]) -> str:
    key = _key_of(agent).get(captures.workflow_id_of(ref) or "", captures.workflow_id_of(ref))
    who = ref.data.get("agent_type") or "a caller with no agent_type (the main session)"
    return f"{ref.tool} on {key} at {iso(ref.at)} by {who}"


def attribution(store: Any, job: dict[str, Any], agent: dict[str, Any]) -> tuple[list[str], list[str]]:
    """``(reasons, warnings)`` of step 5."""
    since = parse_iso(job.get("created_at"))
    refs = workflow_calls(store.ws, agent, since, ("draft-changing",))
    if not refs:
        return [], []
    if not any(ref.data.get("agent_type") for ref in refs):
        return [], [f"None of the {len(refs)} draft-changing capture(s) of this job carries an agent_type, so the "
                    "gate cannot check that only the builder changed the draft (SPEC 14.3 point 5)."]
    others = [ref for ref in refs if not is_builder(ref.data.get("agent_type"))]
    if not others:
        return [], []
    listed = "; ".join(_describe(ref, agent) for ref in others)
    return [f"Only the builder role agent may change the draft, but the captures of this job show: {listed}. Find "
            "out with the owner what that change was. This job cannot pass with it in its record: cancel it "
            f"(`agentfactory job set-status {job['id']} cancelled --reason \"...\"`) and open a new job, whose "
            "start export will include the change."], []


# ---------------------------------------------------------------------------
# Step 6: gate rules


class RuleContext:
    """What every gate rule may read."""

    def __init__(self, store: Any, job: dict[str, Any], agent: dict[str, Any],
                 drafts: dict[str, dict[str, Any]]) -> None:
        self.store = store
        self.job = job
        self.agent = agent
        self.drafts = drafts
        self.untested_behavior = False

    @property
    def jid(self) -> str:
        return self.job["id"]

    @property
    def job_dir(self) -> Path:
        return self.store.job_dir(self.jid)

    @property
    def agent_dir(self) -> Path:
        return self.store.client.agent_dir(self.job["agent"])


RuleResult = tuple[bool, str, str | None]


def _scenario_paths(ctx: RuleContext) -> list[str]:
    """Scenario files (not fixtures) the job added or changed."""
    changed = _exam.changed_scenarios(ctx.store, ctx.job)
    return [p for p in changed["added"] + changed["changed"] if "/tests/fixtures/" not in p]


def _door_at_start(ctx: RuleContext) -> bool:
    """Whether the agent had a test door when the job began.

    ``agent.json`` unchanged since the file baseline: the current declaration.
    Changed: the declaration in the last release's snapshot, else the current one.
    """
    rel = f"agents/{ctx.job['agent']}/agent.json"
    base = _baseline.load(ctx.job_dir) or {}
    path = ctx.store.client.dir / rel
    if path.is_file() and (base.get("files") or {}).get(rel) == file_hash(path):
        return isinstance(ctx.agent.get("test_door"), dict)
    release = releases.last(ctx.agent_dir, releases.KINDS)
    snapshot = releases.snapshot_agent(ctx.agent_dir, release) if release else None
    if snapshot is not None:
        return isinstance(snapshot.get("test_door"), dict)
    return isinstance(ctx.agent.get("test_door"), dict)


def _frozen_hashes(ctx: RuleContext) -> dict[str, str] | None:
    try:
        plan = read_json(ctx.job_dir / _exam.PLAN_FILE)
    except (OSError, json.JSONDecodeError):
        return None
    frozen = plan.get("frozen") if isinstance(plan, dict) else None
    return frozen if isinstance(frozen, dict) else None


def rule_failing_scenario_first(ctx: RuleContext) -> RuleResult:
    jid = ctx.jid
    how = (f"Write a scenario that reproduces the problem, run its baseline on the current version "
           f"(`agentfactory exam next --job {jid} --phase baseline --scenario <id>`, the call, then "
           f"`agentfactory exam record --job {jid}`) and see it fail before the build.")
    paths = _scenario_paths(ctx)
    if not paths:
        return False, "no scenario added or changed", f"The job added or changed no scenario. {how}"
    frozen = _frozen_hashes(ctx)
    door = _door_at_start(ctx)
    proven, not_runnable, other = [], [], []
    for path in paths:
        try:
            sc = _scenarios.parse_file(ctx.store.client.dir / path)
        except (OSError, ValueError):
            other.append(f"{path}: cannot be read")
            continue
        sid = sc.get("id") or path
        if frozen is not None and frozen.get(path) != file_hash(ctx.store.client.dir / path):
            other.append(f"{sid}: changed after the exam plan was frozen")
            continue
        if sc.get("level") == "behavior" and not door:
            not_runnable.append(sid)
            continue
        found = _exam.baseline_result(ctx.store, ctx.job, sid)
        if found["exists"] and found["failed"]:
            proven.append(f"{sid}: {found['detail']}")
        else:
            other.append(f"{sid}: {found['detail']}")
    if proven:
        return True, "; ".join(proven), None
    if not_runnable:
        ctx.untested_behavior = True
        return True, "baseline-not-runnable", None
    return False, "; ".join(other), ("No scenario this job added or changed has a failing baseline run ("
                                      + "; ".join(other) + f"). {how}")


def rule_scenarios_must_not_change(ctx: RuleContext) -> RuleResult:
    changed = _exam.changed_scenarios(ctx.store, ctx.job)
    listed = [f"{p} ({how})" for how in ("added", "changed", "removed") for p in changed[how]]
    if not listed:
        return True, "", None
    return False, ", ".join(listed), ("This flow must not change scenarios or fixtures, but the job did: "
                                      + ", ".join(listed) + ". Restore them as they were when the job began: "
                                      "the unchanged scenarios are the proof that behavior did not change.")


def rule_rule_registered(ctx: RuleContext) -> RuleResult:
    base = _baseline.load(ctx.job_dir) or {}
    compared = _baseline.compare(ctx.store.client.dir, base, ctx.job.get("agent"))
    files = [p for how in ("added", "changed") for p in compared[how]
             if _diff.classify_path(p, ctx.job.get("agent")) == "rule-file"]
    if files:
        return True, ", ".join(files), None
    return False, "no file under rules/ added or changed", (
        "The job added or changed no business rule. Write or update the rule file "
        "(rules/BR-<NNN>-<slug>.md, status proposed) and run `agentfactory rules index`.")


def rule_no_workflow_changes(ctx: RuleContext) -> RuleResult:
    problems = []
    since = parse_iso(ctx.job.get("created_at"))
    refs = workflow_calls(ctx.store.ws, ctx.agent, since, CHANGE_CLASSES)
    if refs:
        problems.append("the captures show " + "; ".join(_describe(ref, ctx.agent) for ref in refs))
    for key, draft in sorted(ctx.drafts.items()):
        start = _export.load_export(ctx.job_dir, key, "start")
        if start is None:
            problems.append(f"there is no start export of {key}: take it with "
                            f"`agentfactory export take --job {ctx.jid} --as start`")
        elif start.get("sha256") != draft.get("sha256"):
            problems.append(f"the draft of {key} differs from its start export")
    if not problems:
        return True, "", None
    return False, "; ".join(problems), ("This flow must not change the agent's workflows, but "
                                        + "; ".join(problems) + ". Find out with the owner what changed; a change "
                                        "belongs in a job of a flow that changes n8n.")


def rule_draft_equals_snapshot(ctx: RuleContext) -> RuleResult:
    path = ctx.job_dir / ROLLBACK_FILE
    fix_plan = f"Run `agentfactory rollback plan --job {ctx.jid}` first."
    try:
        plan = read_json(path)
    except FileNotFoundError:
        return False, "rollback.json is missing", f"The job has no rollback.json, so the release to return to is unknown. {fix_plan}"
    except (OSError, json.JSONDecodeError):
        return False, "rollback.json is not valid JSON", f"rollback.json of the job cannot be read. {fix_plan}"
    number = plan.get("release") if isinstance(plan, dict) else None
    if not isinstance(number, int) or isinstance(number, bool):
        return False, "rollback.json names no release", f"rollback.json names no release number. {fix_plan}"
    problems = []
    for key, draft in sorted(ctx.drafts.items()):
        snapshot = releases.load_snapshot(ctx.agent_dir, number, key)
        if snapshot is None:
            problems.append(f"release {number} has no snapshot of {key}")
        elif snapshot.get("sha256") != draft.get("sha256"):
            problems.append(f"the draft of {key} differs from its snapshot in release {number}")
    if not problems:
        return True, f"release {number}", None
    return False, "; ".join(problems), ("The draft is not the release to return to: " + "; ".join(problems)
                                        + f". Restore the draft to release {number} (restore_workflow_version, or "
                                        "rebuild it from the snapshot file), fetch it, take the draft export and run "
                                        "the gate again.")


#: The gate rules by id (``flows.json`` -> ``gate_rules``).
RULES: dict[str, Callable[[RuleContext], RuleResult]] = {
    "failing-scenario-first": rule_failing_scenario_first,
    "scenarios-must-not-change": rule_scenarios_must_not_change,
    "rule-registered": rule_rule_registered,
    "no-workflow-changes": rule_no_workflow_changes,
    "draft-equals-snapshot": rule_draft_equals_snapshot,
}


def apply_rules(ctx: RuleContext, rule_ids: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
    """``(rules entries of gate.json, reasons)`` for the flow's gate rules, in order."""
    entries, reasons = [], []
    for rule_id in rule_ids:
        check = RULES.get(rule_id)
        if check is None:
            ok, detail, reason = False, "unknown rule", (f"flows.json names gate rule {rule_id!r}, which this build "
                                                         "does not know. Run `agentfactory doctor`.")
        else:
            ok, detail, reason = check(ctx)
        entries.append({"rule": rule_id, "pass": ok, "detail": detail})
        if not ok and reason:
            reasons.append(f"Gate rule {rule_id}: {reason}")
    return entries, reasons


# ---------------------------------------------------------------------------
# Step 7: structure check and debt


def _where(finding: dict[str, Any]) -> str:
    parts = []
    if finding.get("workflow"):
        parts.append(f"workflow {finding['workflow']}")
    if finding.get("node"):
        parts.append(f"node {finding['node']}")
    return ", ".join(parts) or "the agent"


def _fix_for(rule: str, jid: str) -> str:
    if rule == "prompts-match-files":
        return ("Make the node's value equal the prompt file (the file is the source of truth), fetch the draft, "
                f"run `agentfactory export take --job {jid} --as draft` and the gate again.")
    return (f"Fix it in the draft or in the agent's declarations, fetch the draft, run "
            f"`agentfactory export take --job {jid} --as draft` and the gate again.")


def structure(store: Any, job: dict[str, Any], mode: str, templates: Any = None
              ) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """``(structure entries, reasons, warnings)``.

    ``audit`` runs on the live exports (draft where there is none) and nothing
    fails; ``restore`` fails only on ``prompts-match-files``; every other mode
    fails on a failing ``error`` that is not known debt.
    """
    as_ = "live" if mode == "audit" else "draft"
    result = _lint.run_job(store, job, as_, templates)
    findings = _debt.mark_known(result["findings"], _debt.load(store.client.dir, job["agent"]))
    entries = [{"rule": f["rule"], "workflow": f.get("workflow"), "node": f.get("node"), "severity": f["severity"],
                "pass": bool(f["pass"]), "known": bool(f.get("known")), "detail": f.get("detail") or ""}
               for f in findings]
    reasons, warnings = [], []
    errors_seen, warning_rules = 0, []
    for f in entries:
        if f["pass"]:
            continue
        if f["severity"] != "error":
            warning_rules.append(f["rule"])
            continue
        errors_seen += 1
        text = f"structure error {f['rule']} on {_where(f)}" + (f": {f['detail']}" if f["detail"] else "")
        if f["known"]:
            warnings.append(f"Known debt (does not fail the gate): {text}.")
        elif mode == "audit" or (mode == "restore" and f["rule"] != "prompts-match-files"):
            warnings.append(f"Reported, not blocking in mode {mode}: {text}.")
        else:
            reasons.append(text[0].upper() + text[1:] + ". " + _fix_for(f["rule"], job["id"]))
    if warning_rules:
        unique = sorted(set(warning_rules), key=warning_rules.index)
        warnings.append(f"{len(warning_rules)} structure warning(s): {', '.join(unique)}.")
    if mode == "audit":
        warnings.append(f"Audit: {errors_seen} structure error(s) and {len(warning_rules)} warning(s) found "
                        f"(on the {'live' if as_ == 'live' else 'draft'} exports); they are the audit's findings.")
    return entries, reasons, warnings


# ---------------------------------------------------------------------------
# Step 8: risk and weight


def _skipped_behavior(job_dir: Path) -> list[str]:
    """Scenarios the planned exam skips for lack of a test door."""
    try:
        plan = read_json(Path(job_dir) / _exam.PLAN_FILE)
    except (OSError, json.JSONDecodeError):
        return []
    return [e.get("id") for e in (plan.get("scenarios") or []) if isinstance(e, dict)
            and e.get("skipped") == "no-test-door"] if isinstance(plan, dict) else []


def _manual_not_run(job_dir: Path) -> list[str]:
    """Planned manual scenarios the owner recorded as ``not-run`` (SPEC 8.2): untested, like a skipped one."""
    try:
        plan = read_json(Path(job_dir) / _exam.PLAN_FILE)
        state = read_json(Path(job_dir) / "raw" / _exam.STATE_FILE)
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(plan, dict) or not isinstance(state, dict) or not isinstance(state.get("manual"), dict):
        return []
    return [e.get("id") for e in (plan.get("scenarios") or []) if isinstance(e, dict) and e.get("level") == "manual"
            and isinstance(state["manual"].get(e.get("id")), dict) and state["manual"][e["id"]].get("result") == "not-run"]


def classify(store: Any, job: dict[str, Any], assessed: dict[str, Any], exam_planned: bool
             ) -> tuple[str, str, list[dict[str, Any]], list[str]]:
    """``(risk, weight_required, changes, warnings)``; upgrades the job's plan when a heavier weight is needed."""
    risk = assessed.get("risk") or "green"
    changes = list(assessed.get("changes") or [])
    weight_required = assessed.get("weight_required") or job.get("weight")
    skipped = _skipped_behavior(store.job_dir(job["id"])) if exam_planned else []
    not_run = _manual_not_run(store.job_dir(job["id"])) if exam_planned else []
    if skipped:
        changes.append({"workflow": None, "kind": "untested-behavior", "node": None, "file": None,
                        "detail": {"scenarios": skipped}, "risk": "red",
                        "reason": "The exam skipped behavior scenarios: the agent has no test door"})
    if not_run:
        changes.append({"workflow": None, "kind": "untested-behavior", "node": None, "file": None,
                        "detail": {"scenarios": not_run}, "risk": "red",
                        "reason": "The owner recorded manual scenarios as not run: that behavior is untested"})
    if skipped or not_run:
        risk = "red"
        counts = assessed.get("counts") or {}
        weight_required = _weight.compute(store.flows, job["type"], risk, counts.get("nodes_changed"),
                                          counts.get("files_changed"))["weight"]
    warnings = []
    current = job.get("weight") or "fast"
    if _weight.rank(store.flows, weight_required) > _weight.rank(store.flows, current):
        updated = _jobs.upgrade_weight(store, job["id"], weight_required,
                                       note=f"gate: risk {risk} needs weight {weight_required}")
        job.update(weight=updated.get("weight"), plan=updated.get("plan"))
        warnings.append(f"The change needs weight {weight_required}, heavier than the planned {current}: the job's "
                        f"plan was upgraded to {', '.join(updated.get('plan') or [])}.")
    return risk, weight_required, changes, warnings


# ---------------------------------------------------------------------------
# Step 9: mode and exam


def judge_exam(store: Any, job: dict[str, Any], agent: dict[str, Any], gate_mode: str, risk: str,
               drafts: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any], list[str], list[str]]:
    """``(applied mode, exam block, reasons, warnings)``."""
    if gate_mode not in EXAM_MODES:
        return gate_mode, _empty_exam(), [], []
    required = _exam.required_mode(gate_mode, agent.get("status"), risk) or "full"
    versions = {key: e.get("version_id") for key, e in drafts.items()}
    known = {e["scenario"]: e for e in _debt.scenario_entries(_debt.load(store.client.dir, job["agent"]))}
    found = _exam.result(store, job, versions, required, known_failing=set(known))
    block = dict(found["block"])
    warnings = []
    passed_ids = {r.get("scenario") for r in block.get("results") or [] if r.get("result") == "pass"}
    for sid, entry in sorted(known.items()):
        if sid in block.get("known_failing", []):
            warnings.append(f"Known failing (does not fail the gate): {sid}, {entry.get('reason')} (decision "
                            f"{entry.get('decision')}). A person approves the publication while it fails.")
        elif sid in passed_ids:
            warnings.append(f"Known-failing scenario {sid} passes now: remove the mark with `agentfactory debt "
                            f"unmark-scenario --agent {job['agent']} --scenario {sid}`.")
    for q in block.get("uncalibrated_questions") or []:
        warnings.append(f"Judge question {q.get('q')} of {q.get('scenario')} is uncalibrated "
                        f"({q.get('labels')} labels, {q.get('agreement')} agreement with the owner).")
    if block.get("imported_evidence"):
        warnings.append(f"{block['imported_evidence']} evidence file(s) came from imported captures.")
    if block.get("skipped"):
        names = ", ".join(s.get("scenario") for s in block.get("skipped") or [])
        warnings.append(f"Behavior scenarios were skipped because the agent has no test door ({names}): behavior "
                        "is untested.")
    for item in block.get("manual") or []:
        if isinstance(item, dict) and item.get("result") == "not-run":
            warnings.append(f"Manual scenario {item.get('scenario')} was not run ({item.get('reason') or 'no reason given'}):"
                            " that behavior is untested, so the risk is red and a person approves the publication.")
    return required, block, list(found["problems"]), warnings


def paused_warnings(store: Any, job: dict[str, Any]) -> list[str]:
    """One warning for every paused scenario of the agent: that behavior is not watched (SPEC 8.6)."""
    if not job.get("agent"):
        return []
    return [f"Scenario {p['id']} is paused under decision {p['decision']}: that behavior is not watched until it is "
            f"resumed (`agentfactory scenarios resume --agent {job['agent']} --scenario {p['id']}`)."
            for p in _scenarios.paused_scenarios(store.client.dir, job["agent"])]


# ---------------------------------------------------------------------------
# Step 10: reviews


def _tool_nodes(agent: dict[str, Any] | None) -> set[str]:
    tools = ((agent or {}).get("ai") or {}).get("tools") or []
    return {t.get("node") for t in tools if isinstance(t, dict) and t.get("node")}


def _model_nodes(agent: dict[str, Any] | None) -> set[str]:
    nodes = ((agent or {}).get("ai") or {}).get("model_nodes") or []
    return {n for n in nodes if isinstance(n, str)}


def prompt_changed(changes: list[dict[str, Any]], agent: dict[str, Any],
                   previous: dict[str, Any] | None = None) -> bool:
    """A ``prompt-file`` or ``tool-file`` changed, a tool was added or removed, or a model node changed.

    ``previous`` is the agent declaration before the job (the last release's
    snapshot), so that a removed tool or model node is still recognized.
    """
    tool_nodes = _tool_nodes(agent) | _tool_nodes(previous)
    model_nodes = _model_nodes(agent) | _model_nodes(previous)
    for c in changes:
        kind = c.get("kind")
        detail = c.get("detail") or {}
        if kind in ("prompt-file", "tool-file"):
            return True
        if kind == "agent-declaration":
            if detail.get("area") == "ai.tools" and detail.get("action") in ("added", "removed"):
                return True
            if detail.get("area") == "ai.model_nodes":
                return True
        if c.get("workflow") is None:
            continue
        if kind in ("node-added", "node-removed") and c.get("node") in tool_nodes:
            return True
        if kind not in COSMETIC and c.get("node") in model_nodes:
            return True
        if kind == "node-renamed" and (detail.get("from") in model_nodes or detail.get("to") in model_nodes):
            return True
    return False


def reviews_required(flows: Any, work_type: str, agent: dict[str, Any], changes: list[dict[str, Any]],
                     risk: str, previous: dict[str, Any] | None = None) -> list[str]:
    """Lenses that must review this job, in the order of ``flows.json`` -> ``reviews.lenses`` (SPEC 8.6 step 10)."""
    reviews = flows.reviews
    wanted = list(reviews.get("always") or [])
    if prompt_changed(changes, agent, previous):
        wanted += list(reviews.get("if_prompt_changed") or [])
    if risk == "red":
        wanted += list(reviews.get("if_risk_red") or [])
    if agent.get("customer_facing") is True and risk in ("yellow", "red"):
        wanted += list(reviews.get("if_customer_facing") or [])
    wanted += list(flows.flow(work_type).get("extra_reviews") or [])
    if not isinstance(agent.get("test_door"), dict):
        wanted = [lens for lens in wanted if lens != "conversation"]
    order = list(flows.lenses)
    unique = list(dict.fromkeys(wanted))
    return sorted(unique, key=lambda lens: order.index(lens) if lens in order else len(order) + unique.index(lens))


# ---------------------------------------------------------------------------
# Step 11: can_auto_publish


def _sub_changed(agent: dict[str, Any], changes: list[dict[str, Any]]) -> list[str]:
    subs = {w.get("key") for w in agent.get("workflows") or [] if isinstance(w, dict) and w.get("role") == "sub"}
    return sorted({c["workflow"] for c in changes if c.get("workflow") in subs})


def can_auto_publish(passed: bool, risk: str, project: dict[str, Any], human_approval: str,
                     exam_block: dict[str, Any], changes: list[dict[str, Any]], agent: dict[str, Any]
                     ) -> tuple[bool, list[str]]:
    """``(can_auto_publish, warnings)`` as defined after the ``gate.json`` example (SPEC 8.6, 17)."""
    risks = (project.get("publish") or {}).get("auto_publish_risks") or []
    subs = _sub_changed(agent, changes)
    warnings = []
    if subs:
        warnings.append(f"Workflow(s) with role sub changed ({', '.join(subs)}): this job cannot be published "
                        "without a person, because which version of a sub workflow runs when its parent is executed "
                        "manually is not confirmed yet (SPEC 17).")
    ok = (bool(passed) and risk in risks and human_approval == "policy"
          and not exam_block.get("untested_behavior") and not exam_block.get("imported_evidence") and not subs
          and not exam_block.get("known_failing"))
    return ok, warnings


# ---------------------------------------------------------------------------
# The run


def _prepare(store: Any, job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Refusals that mean the gate cannot run: ``(gate mode, agent)``."""
    jid = job["id"]
    if job.get("status") in _jobs.TERMINAL:
        raise Refused(f"Job {jid} is {job['status']}; a finished job has no gate.",
                      fix="Create a new job for further work.")
    gate_mode = store.flows.gate_mode(job["type"])
    if gate_mode == "none":
        raise Refused(f"Flow {job['type']} has no gate (gate mode none); its result is its deliverable.",
                      fix=f"Advance job {jid} through its plan instead.")
    if gate_mode not in EXAM_MODES + NO_EXAM_MODES:
        raise Refused(f"Flow {job['type']} names gate mode {gate_mode!r}, which this build does not know.",
                      fix="Run `agentfactory doctor`.")
    if not job.get("agent"):
        raise Refused(f"Job {jid} concerns no agent, so there is no draft to judge.",
                      fix=f"Attach the agent with `agentfactory job set {jid} --agent <slug>`.")
    agent = load_agent(store.client.dir, job["agent"])
    if not _export.agent_workflows(agent, include_utility=False):
        raise Refused(f"Agent {job['agent']} has no bound workflow to judge.",
                      fix="Bind its workflows with `agentfactory agent bind`, then take the draft export.")
    return gate_mode, agent


def _previous_agent(store: Any, slug: str) -> dict[str, Any] | None:
    agent_dir = store.client.agent_dir(slug)
    release = releases.last(agent_dir, releases.KINDS)
    return releases.snapshot_agent(agent_dir, release) if release else None


def _judge(store: Any, job: dict[str, Any], gate_mode: str, agent: dict[str, Any], now: _dt.datetime,
           templates: Any) -> Verdict:
    v = Verdict(gate_mode, job.get("weight"))
    audit = gate_mode == "audit"
    drafts: dict[str, dict[str, Any]] = {}
    try:
        # Step 2
        v.reasons += policy_changes(store, job)
        if v.reasons:
            raise _Stop
        # Step 3
        drafts, reasons = check_exports(store, job, agent, now, live_too=audit)
        v.versions = _versions(drafts)
        if reasons:
            v.reasons += reasons
            raise _Stop
        # Steps 4 and 5 (skipped in audit)
        assessed: dict[str, Any] = {}
        if not audit:
            assessed = _risk.assess_job(store, job)
            v.changes = list(assessed.get("changes") or [])
            v.counts = dict(assessed.get("counts") or _empty_counts())
            reasons, warnings = attribution(store, job, agent)
            v.warnings += warnings
            if reasons:
                v.reasons += reasons
                raise _Stop
        # Step 6
        ctx = RuleContext(store, job, agent, drafts)
        v.rules, reasons = apply_rules(ctx, store.flows.gate_rules(job["type"]))
        v.reasons += reasons
        v.untested_behavior = ctx.untested_behavior
        # Step 7
        v.structure, reasons, warnings = structure(store, job, gate_mode, templates)
        v.reasons += reasons
        v.warnings += warnings
        # Step 8 (skipped in audit: risk stays unknown)
        if not audit:
            v.risk, v.weight_required, v.changes, warnings = classify(store, job, assessed,
                                                                      gate_mode in EXAM_MODES)
            v.warnings += warnings
        # Step 9
        v.mode, v.exam, reasons, warnings = judge_exam(store, job, agent, gate_mode, v.risk, drafts)
        v.reasons += reasons
        v.warnings += warnings
        v.warnings += paused_warnings(store, job)
        if v.untested_behavior:
            v.exam["untested_behavior"] = True
            v.warnings.append("Gate rule failing-scenario-first passed as baseline-not-runnable: the agent had no "
                              "test door when the job began, so the new behavior scenario never ran before the "
                              "build.")
        # Step 10
        v.reviews_required = reviews_required(store.flows, job["type"], agent, v.changes, v.risk,
                                              _previous_agent(store, job["agent"]))
    except _Stop:
        pass
    ok, warnings = can_auto_publish(v.passed, v.risk, load_project(store.client.dir),
                                    store.flows.human_approval(job["type"]), v.exam, v.changes, agent)
    v.can_auto_publish = ok
    v.warnings += warnings
    return v


def _record(store: Any, job: dict[str, Any], v: Verdict, at: str) -> dict[str, Any]:
    """Step 11: ``gate.json``, ``job.risk`` and ``job.gate``."""
    jid = job["id"]
    document = v.document(at)
    atomic_write_json(store.job_dir(jid) / GATE_FILE, document)
    current = store.load(jid)
    if current.get("risk") != v.risk:
        _jobs.set_risk(store, jid, v.risk)
    summary = {"pass": v.passed, "mode": v.mode, "risk": v.risk,
               "versions": {key: value.get("version_id") for key, value in v.versions.items()},
               "can_auto_publish": v.can_auto_publish, "reviews_required": list(v.reviews_required), "at": at}
    note = (f"passed (mode {v.mode}, risk {v.risk})" if v.passed
            else f"failed: {v.reasons[0]}" if v.reasons else "failed")
    _jobs.record_gate(store, jid, summary, note[:300])
    return document


def run(store: Any, job_id: str, now: _dt.datetime | None = None, templates: Any = None) -> dict[str, Any]:
    """Run the gate on a job; returns the verdict (the content of ``gate.json``).

    Raises :class:`Refused` when the gate cannot run (a held lock, a finished
    job, a flow with no gate, no agent or no bound workflow).
    """
    now = now or utc_now()
    jid = store.resolve_id(str(job_id))
    job = store.load(jid)
    gate_mode, agent = _prepare(store, job)
    lock = acquire_lock(store, jid)
    try:
        verdict = _judge(store, store.load(jid), gate_mode, agent, now, templates)
        if lock.took_over:
            verdict.warnings.append(f"A stale gate lock (PID {lock.took_over.get('pid', 'unknown')}) was taken over.")
        return _record(store, job, verdict, iso(now))
    finally:
        lock.release()


# ---------------------------------------------------------------------------
# Command


def register(sub: Any, common: Any) -> None:
    from .runtime import leaf

    p = leaf(sub, "gate", "Judge a job's draft and issue the verdict (SPEC 8.6); writes gate.json.", common)
    p.add_argument("id", metavar="ID", help="job id (or a unique prefix)")
    p.set_defaults(handler=_h_gate)


def _h_gate(ctx: Any) -> tuple[Any, int, str]:
    from .jobs import JobStore

    store = JobStore(ctx.client, ctx.flows)
    verdict = run(store, ctx.args.id, templates=ctx.templates_root)
    if verdict["pass"]:
        message = (f"Gate passed (mode {verdict['mode']}, risk {verdict['risk']}). Reviews required: "
                   f"{', '.join(verdict['reviews_required']) or 'none'}.")
        return verdict, 0, message
    first = verdict["reasons"][0] if verdict["reasons"] else "see gate.json"
    return verdict, 2, f"Gate failed ({len(verdict['reasons'])} reason(s)). First: {first}"
