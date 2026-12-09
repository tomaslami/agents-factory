"""Delivery: what happens after the gate passed (SPEC section 9.5).

``agentfactory deliver ID`` reports, and never changes anything::

    {"allowed": true, "action": "publish",
     "publish": [{"key": "main", "workflow_id": "...", "version_id": "..."}],
     "versions": {"main": {"workflow_id": "...", "version_id": "..."}}, "reasons": []}

``action`` is ``wait-for-human`` (delivery not allowed yet, SPEC 6.2 rule 3),
``record`` (nothing to publish), ``hold`` (never published and the preflight item
``channel`` is not ``present``) or ``publish`` (the workflows whose gated content
differs from what is published, in the order ``error``, ``sub``, ``main``; never
``utility``). ``versions`` always lists the gated version id of every gated
workflow. The command refuses (exit 2) when the job is not at stage ``deliver``,
when there is no passing gate, or when a capture newer than the gate shows a
draft-changing call or another draft version (the gate must run again).

``deliver record ID`` ends the delivery the way the action says (publication,
record, adopt, rollback); ``deliver hold ID`` ends it as a held release. Every
write is atomic and the order (snapshot, release line, ``agent.json``,
``job.delivery``, debt) can be repeated after a crash: a job never gets a
second release, because a release already written by the job is found and the
remaining steps are completed from it.

What "published" means for one workflow, newest knowledge first: a publishing
release (``release``, ``adopted``, ``rollback``) written by this job; the live
export in the job folder (``raw/export-<key>-live.json``); the draft export's
``active_version_id`` equal to the gated version; the snapshot of the agent's last
publishing release that holds that workflow. A workflow none of these covers was
never published and always differs.

API: :func:`plan`, :func:`record`, :func:`hold`, :func:`gated_versions`.
"""

from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import Any

from . import captures, releases
from .errors import Refused, UsageError
from .util import iso, parse_iso, read_json, utc_now

PUBLISHING_KINDS = ("release", "adopted", "rollback")
ROLE_ORDER = {"error": 0, "sub": 1, "main": 2}


# ---------------------------------------------------------------------------
# Loading


def _job(store: Any, job_id: str) -> dict[str, Any]:
    return store.load(store.resolve_id(job_id))


def _agent(store: Any, job: dict[str, Any]) -> dict[str, Any]:
    from .agents import load_agent

    if not job.get("agent"):
        raise Refused(f"Job {job['id']} concerns no agent, so there is nothing to deliver.",
                      fix=f"Attach the agent with `agentfactory job set {job['id']} --agent <slug>`.")
    return load_agent(store.client.dir, job["agent"])


def _gate_file(job_dir: Path) -> dict[str, Any] | None:
    try:
        data = read_json(job_dir / "gate.json")
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _non_utility(agent: dict[str, Any]) -> list[dict[str, Any]]:
    return [w for w in agent.get("workflows") or []
            if isinstance(w, dict) and w.get("key") and w.get("id") and w.get("role") != "utility"]


def _export(job_dir: Path, key: str, as_: str) -> dict[str, Any] | None:
    from .export import load_export

    return load_export(job_dir, key, as_)


def gated_export(job_dir: Path, key: str, audit: bool) -> dict[str, Any] | None:
    """The content the gate judged: the draft export; in an audit job the live export when it exists."""
    if audit:
        live = _export(job_dir, key, "live")
        if live is not None:
            return live
    return _export(job_dir, key, "draft")


def gated_versions(gate: dict[str, Any], agent: dict[str, Any], job_dir: Path, audit: bool) -> dict[str, dict[str, Any]]:
    """``{key: {workflow_id, version_id, sha256, role}}`` for every gated non-utility workflow.

    ``gate.json`` -> ``versions`` gives the values; a string value (the ``job.gate``
    summary form) or a missing field is completed from the gated export and ``agent.json``.
    """
    raw = gate.get("versions") if isinstance(gate.get("versions"), dict) else {}
    out: dict[str, dict[str, Any]] = {}
    for workflow in _non_utility(agent):
        key = workflow["key"]
        if key not in raw:
            continue
        value = raw[key]
        entry = dict(value) if isinstance(value, dict) else {"version_id": value}
        export = gated_export(job_dir, key, audit)
        entry["workflow_id"] = entry.get("workflow_id") or workflow["id"]
        entry["version_id"] = entry.get("version_id") or (export or {}).get("version_id")
        entry["sha256"] = entry.get("sha256") or (export or {}).get("sha256")
        entry["role"] = workflow.get("role")
        out[key] = entry
    return out


# ---------------------------------------------------------------------------
# Freshness: did the draft change after the gate?


def _first_publish_after(ws: Any, workflow_id: str, since: _dt.datetime) -> _dt.datetime | None:
    for ref in captures.iter_captures(ws, tool="publish_workflow", key=workflow_id, since=since, newest_first=False):
        if ref.ok:
            return ref.at
    return None


def changed_after_gate(store: Any, job: dict[str, Any], gate_at: _dt.datetime,
                       versions: dict[str, dict[str, Any]], job_dir: Path) -> str | None:
    """Why the gated drafts are no longer current, or None.

    Looks at captures newer than the gate and older than the first successful
    ``publish_workflow`` of that workflow (publishing takes a version id, so what
    happens to the draft afterwards does not change what went live): a successful
    draft-changing call, or a read that shows another draft ``versionId`` than the
    exported draft, means the gate must run again.
    """
    for key, entry in versions.items():
        workflow_id = entry.get("workflow_id")
        if not workflow_id:
            continue
        draft = _export(job_dir, key, "draft")
        expected = (draft or {}).get("version_id") or entry.get("version_id")
        until = _first_publish_after(store.ws, workflow_id, gate_at)
        for ref in captures.iter_captures(store.ws, key=workflow_id, since=gate_at, until=until, newest_first=False):
            if until is not None and ref.at >= until:
                break
            if ref.ok and captures.changes_draft(ref.tool, ref.input):
                return (f"The draft of {key} was changed after the gate ({ref.tool} at {iso(ref.at)}); "
                        "the gate must run again.")
            shown = captures.draft_version_of(ref)
            if shown is not None and expected and shown != expected:
                return (f"A read of {key} at {iso(ref.at)} shows draft version {shown}, not the gated {expected}; "
                        "the gate must run again.")
    return None


# ---------------------------------------------------------------------------
# What is published


def _job_release(agent_dir: Path, job_id: str) -> dict[str, Any] | None:
    """The release this job already wrote (any kind), or None."""
    for release in reversed(releases.read(agent_dir)):
        if release.get("job") == job_id:
            return release
    return None


def _release_sha(agent_dir: Path, release: dict[str, Any], key: str) -> str | None:
    entry = (release.get("workflows") or {}).get(key)
    if isinstance(entry, dict) and entry.get("sha256"):
        return str(entry["sha256"])
    snap = releases.load_snapshot(agent_dir, release, key)
    return (snap or {}).get("sha256")


def _published_sha(agent_dir: Path, job: dict[str, Any], job_dir: Path, key: str,
                   gated: dict[str, Any]) -> tuple[bool, str | None, str]:
    """``(published, sha256, source)`` of what production runs for workflow ``key``.

    ``sha256`` may be None for a published workflow whose content is unknown
    (only the version id matched): then ``source`` is ``"draft-active-version"``.
    """
    own = _job_release(agent_dir, job["id"])
    if own is not None and own.get("kind") in PUBLISHING_KINDS and key in (own.get("workflows") or {}):
        return True, _release_sha(agent_dir, own, key), "this job's release"
    live = _export(job_dir, key, "live")
    if live is not None and live.get("sha256"):
        return True, str(live["sha256"]), "live export"
    draft = _export(job_dir, key, "draft")
    if draft is not None and draft.get("active_version_id") and draft.get("active_version_id") == gated.get("version_id"):
        return True, None, "draft-active-version"
    for release in reversed(releases.read(agent_dir)):
        if release.get("kind") in PUBLISHING_KINDS and key in (release.get("workflows") or {}):
            return True, _release_sha(agent_dir, release, key), f"release {release.get('n')}"
    return False, None, "never published"


def _differs(agent_dir: Path, job: dict[str, Any], job_dir: Path, key: str, gated: dict[str, Any]) -> bool:
    published, sha, source = _published_sha(agent_dir, job, job_dir, key, gated)
    if not published:
        return True
    if source == "draft-active-version":
        return False
    return sha is None or sha != gated.get("sha256")


def never_published(agent_dir: Path, agent: dict[str, Any], job_dir: Path) -> bool:
    """True when the agent was never published: no publishing release, no published version, no live export."""
    if any(r.get("kind") in PUBLISHING_KINDS for r in releases.read(agent_dir)):
        return False
    for workflow in agent.get("workflows") or []:
        if not isinstance(workflow, dict):
            continue
        if workflow.get("published_version"):
            return False
        if workflow.get("key") and _export(job_dir, workflow["key"], "live") is not None:
            return False
    return True


def channel_status(store: Any, agent_slug: str) -> str:
    """The preflight item ``channel`` of the agent (``present`` or ``partial``)."""
    from . import preflight

    report = preflight.run(store.client, store.flows, agent=agent_slug)
    for item in report.get("items") or []:
        if item.get("key") == "channel":
            return str(item.get("status"))
    return "missing"


# ---------------------------------------------------------------------------
# The plan


def _next_is_deliver(job: dict[str, Any]) -> bool:
    """The job's next plan stage is deliver (the report is asked for before advancing into it, SPEC 6.2 rule 3)."""
    plan = list(job.get("plan") or [])
    stage = job.get("stage")
    return stage in plan and plan.index(stage) + 1 < len(plan) and plan[plan.index(stage) + 1] == "deliver"


def _context(store: Any, job_id: str, now: _dt.datetime | None, check_fresh: bool = True,
             before_deliver: bool = False) -> dict[str, Any]:
    """Load and validate everything a delivery needs; refuse (exit 2) when it cannot happen.

    ``before_deliver`` (the report only) also accepts a job whose next stage is deliver.
    """
    from .jobs import TERMINAL

    job = _job(store, job_id)
    jid = job["id"]
    if job.get("status") in TERMINAL:
        raise Refused(f"Job {jid} is {job.get('status')}; a finished job delivers nothing.", job_id=jid)
    if job.get("stage") != "deliver" and not (before_deliver and _next_is_deliver(job)):
        raise Refused(f"Job {jid} is at stage {job.get('stage')}, not deliver"
                      + ("" if not before_deliver else " nor the stage before it") + ".",
                      fix=f"Walk the plan with `agentfactory job advance {jid}` until the job reaches deliver.",
                      job_id=jid, stage=job.get("stage"))
    agent = _agent(store, job)
    job_dir = store.job_dir(jid)
    summary = job.get("gate") or {}
    gate = _gate_file(job_dir)
    if not summary or gate is None:
        raise Refused(f"Job {jid} has no gate verdict" + ("" if summary else " in job.json") +
                      ("" if gate is not None else " (gate.json is missing)") + ".",
                      fix=f"Run `agentfactory gate {jid}`.", job_id=jid)
    if summary.get("pass") is not True or gate.get("pass") is not True:
        raise Refused(f"The last gate of job {jid} did not pass.",
                      fix=f"Read gate.json, fix the reasons, and run `agentfactory gate {jid}` again.", job_id=jid)
    gate_at = parse_iso(gate.get("at")) or parse_iso(summary.get("at"))
    if gate_at is None:
        raise Refused(f"The gate verdict of job {jid} has no time.", fix=f"Run `agentfactory gate {jid}` again.")
    audit = store.flows.is_audit(job["type"])
    versions = gated_versions(gate, agent, job_dir, audit)
    if check_fresh:
        why = changed_after_gate(store, job, gate_at, versions, job_dir)
        if why:
            raise Refused(why, fix=f"Fetch the draft again (level full), take the draft export, and run "
                                   f"`agentfactory gate {jid}` again.", job_id=jid)
    return {"job": job, "agent": agent, "job_dir": job_dir, "gate": gate, "gate_at": gate_at, "audit": audit,
            "versions": versions, "agent_dir": store.client.agent_dir(job["agent"])}


def _compute(store: Any, ctx: dict[str, Any]) -> dict[str, Any]:
    from .jobs import delivery_allowed

    job, agent, job_dir, agent_dir = ctx["job"], ctx["agent"], ctx["job_dir"], ctx["agent_dir"]
    versions = ctx["versions"]
    listed = {k: {"workflow_id": v.get("workflow_id"), "version_id": v.get("version_id")} for k, v in versions.items()}
    out: dict[str, Any] = {"job": job["id"], "agent": job["agent"], "allowed": False, "action": None,
                           "publish": [], "versions": listed, "reasons": []}
    allowed, why = delivery_allowed(store.flows, job)
    if not allowed:
        out.update(action="wait-for-human", reasons=[why])
        return out
    out["allowed"] = True
    if not store.flows.changes_n8n(job["type"]):
        out.update(action="record", reasons=[f"Flow {job['type']} does not change n8n: nothing to publish."])
        return out
    differing = [(k, v) for k, v in versions.items() if _differs(agent_dir, job, job_dir, k, v)]
    if not differing:
        out.update(action="record", reasons=["Every gated workflow already runs that content in production."])
        return out
    if never_published(agent_dir, agent, job_dir):
        channel = channel_status(store, job["agent"])
        if channel != "present":
            out.update(action="hold", reasons=[f"The agent was never published and its channel checklist "
                                               f"(go-live.md) is {channel}: hold the release."])
            return out
    order = {w.get("key"): i for i, w in enumerate(agent.get("workflows") or []) if isinstance(w, dict)}
    differing.sort(key=lambda kv: (ROLE_ORDER.get(kv[1].get("role"), 3), order.get(kv[0], 99)))
    out["action"] = "publish"
    out["publish"] = [{"key": k, "workflow_id": v.get("workflow_id"), "version_id": v.get("version_id")}
                      for k, v in differing]
    out["reasons"] = ["Publish each listed workflow with exactly the listed versionId, in this order, "
                      "fetch each again (level execution), then run `agentfactory deliver record "
                      f"{job['id']}`."]
    return out


def plan(store: Any, job_id: str, now: _dt.datetime | None = None) -> dict[str, Any]:
    """What ``deliver ID`` prints. Never writes. Raises :class:`Refused` (exit 2) when delivery cannot happen."""
    return _compute(store, _context(store, job_id, now, before_deliver=True))


# ---------------------------------------------------------------------------
# Writing


def _gated_exports(ctx: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The gated export of every non-utility workflow (refused when one is missing or changed since the gate)."""
    out: dict[str, dict[str, Any]] = {}
    jid = ctx["job"]["id"]
    for workflow in _non_utility(ctx["agent"]):
        key = workflow["key"]
        export = gated_export(ctx["job_dir"], key, ctx["audit"])
        if export is None:
            raise Refused(f"The gated export of {key} (raw/export-{key}-draft.json) is missing.",
                          fix=f"Run `agentfactory export take --job {jid} --as draft` and `agentfactory gate {jid}`.")
        gated = ctx["versions"].get(key)
        if not ctx["audit"] and gated and gated.get("sha256") and export.get("sha256") != gated["sha256"]:
            raise Refused(f"The draft export of {key} is not the content the gate judged (sha256 differs).",
                          fix=f"Run `agentfactory gate {jid}` again on the current draft export.")
        out[key] = export
    return out


def _release_workflows(exports: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {key: {"id": e.get("workflow_id"), "version_id": e.get("version_id"), "sha256": e.get("sha256"),
                  "settings_sha256": e.get("settings_sha256")} for key, e in sorted(exports.items())}


def _gate_block(gate: dict[str, Any]) -> dict[str, Any]:
    exam = gate.get("exam") if isinstance(gate.get("exam"), dict) else {}
    return {"mode": gate.get("mode"), "risk": gate.get("risk"), "scenarios": exam.get("scenarios"),
            "passed": exam.get("passed"), "tokens": exam.get("tokens")}


def _write_release(ctx: dict[str, Any], kind: str, exports: dict[str, dict[str, Any]], moment: _dt.datetime,
                   extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """Snapshot, then the release line (steps 2 and 3). Reuses the job's release when it exists."""
    from .agents import load_agent

    agent_dir, job = ctx["agent_dir"], ctx["job"]
    existing = _job_release(agent_dir, job["id"])
    if existing is not None:
        return existing
    n = releases.next_number(agent_dir)
    snapshot = releases.write_snapshot(agent_dir, n, exports, load_agent(ctx["store"].client.dir, job["agent"]))
    record = {"n": n, "at": iso(moment), "job": job["id"], "kind": kind,
              "workflows": _release_workflows(exports), "snapshot": snapshot,
              "gate": _gate_block(ctx["gate"]), "approval": job.get("approval")}
    record.update(extra or {})
    return releases.append_release(agent_dir, record)


def _update_agent(ctx: dict[str, Any], published: dict[str, str] | None, moment: _dt.datetime,
                  status: str | None = None, adopted: bool | None = None) -> dict[str, Any]:
    """Set published versions (``{key: version_id}``), ``status`` and ``adopted`` in ``agent.json`` (step 4)."""
    from .agents import load_agent, save_agent

    client_dir, slug = ctx["store"].client.dir, ctx["job"]["agent"]
    agent = load_agent(client_dir, slug)
    changed = False
    for workflow in agent.get("workflows") or []:
        if not isinstance(workflow, dict) or workflow.get("key") not in (published or {}):
            continue
        version = published[workflow["key"]]
        if workflow.get("published_version") != version:
            workflow["published_version"] = version
            workflow["published_at"] = iso(moment)
            changed = True
    if status is not None and agent.get("status") != status:
        agent["status"] = status
        changed = True
    if adopted is not None and agent.get("adopted") is not adopted:
        agent["adopted"] = adopted
        changed = True
    if changed:
        save_agent(client_dir, slug, agent)
    return agent


def _set_delivery(ctx: dict[str, Any], delivery: str, note: str) -> None:
    from .jobs import record_delivery

    store, jid = ctx["store"], ctx["job"]["id"]
    if store.load(jid).get("delivery") != delivery:
        record_delivery(store, jid, delivery, note)


def _shrink_debt(ctx: dict[str, Any]) -> list[dict[str, Any]]:
    from . import debt

    findings = ctx["gate"].get("structure")
    findings = [f for f in findings if isinstance(f, dict)] if isinstance(findings, list) else []
    results = (ctx["gate"].get("exam") or {}).get("results")
    return debt.shrink(ctx["store"].client.dir, ctx["job"]["agent"], findings,
                       results if isinstance(results, list) else None)


def check_published(store: Any, ctx: dict[str, Any], listed: list[dict[str, Any]]) -> None:
    """Step 1: for each listed workflow a read newer than its ``publish_workflow`` shows ``activeVersionId``."""
    for item in listed:
        wid, version, key = item["workflow_id"], item["version_id"], item["key"]
        publish = captures.newest(store.ws, tool="publish_workflow", key=wid, since=ctx["gate_at"],
                                  where=lambda ref: ref.ok)
        if publish is None:
            raise Refused(f"No successful publish_workflow call on {key} ({wid}) is recorded since the gate.",
                          fix=f"Call publish_workflow with workflowId {wid} and versionId {version}, then fetch it "
                              "again (get_workflow_details, level execution) and retry.",
                          workflow=key, call="publish_workflow")
        shown_ref = None
        for ref in captures.iter_captures(store.ws, tool="get_workflow_details", key=wid, since=publish.at):
            if ref.ok and captures.active_version_of(ref)[0]:
                shown_ref = ref
                break
        if shown_ref is None:
            raise Refused(f"No read of {key} ({wid}) newer than its publication is recorded.",
                          fix=f"Call get_workflow_details with workflowId {wid} and detailLevel execution, then retry.",
                          workflow=key, call="get_workflow_details")
        active = captures.active_version_of(shown_ref)[1]
        if active != version:
            raise Refused(f"The newest read of {key} ({iso(shown_ref.at)}) shows published version {active}, "
                          f"not the listed {version}.",
                          fix=f"Call publish_workflow with workflowId {wid} and versionId {version}, fetch it again "
                              "(level execution) and retry.", workflow=key, call="publish_workflow")


def _rollback_target(ctx: dict[str, Any]) -> int:
    path = ctx["job_dir"] / "rollback.json"
    try:
        data = read_json(path)
    except (OSError, ValueError) as exc:
        raise Refused("rollback.json is missing in the job folder.",
                      fix=f"Run `agentfactory rollback plan --job {ctx['job']['id']}`.") from exc
    n = data.get("release") if isinstance(data, dict) else None
    if not isinstance(n, int) or isinstance(n, bool):
        raise Refused("rollback.json names no release.",
                      fix=f"Run `agentfactory rollback plan --job {ctx['job']['id']}` again.")
    return n


def _finish(ctx: dict[str, Any], kind: str, moment: _dt.datetime, listed: list[dict[str, Any]]) -> dict[str, Any]:
    """Steps 2 to 5 for a release of ``kind`` (``release``, ``rollback``, ``record``)."""
    extra = {"returns_to": _rollback_target(ctx)} if kind == "rollback" else None
    exports = _gated_exports(ctx)
    release = _write_release(ctx, kind, exports, moment, extra)
    published = {item["key"]: item["version_id"] for item in listed}
    status = "live" if published else None
    agent = _update_agent(ctx, published, moment, status=status)
    delivery = "published" if published else "recorded"
    _set_delivery(ctx, delivery, f"release {release.get('n')} ({release.get('kind')})")
    removed = _shrink_debt(ctx)
    return {"delivery": delivery, "release": release, "agent_status": agent.get("status"),
            "published": listed, "debt_removed": removed}


def _adopt(ctx: dict[str, Any], moment: _dt.datetime) -> dict[str, Any]:
    """An ``adopt`` job: release 1 (``adopted``) of the live exports, ``status: live``, debt written."""
    from . import debt

    store, job = ctx["store"], ctx["job"]
    existing = _job_release(ctx["agent_dir"], job["id"])
    live: dict[str, dict[str, Any]] = {}
    for workflow in _non_utility(ctx["agent"]):
        export = _export(ctx["job_dir"], workflow["key"], "live")
        if export is not None:
            live[workflow["key"]] = export
    release = None
    if existing is not None:
        release = existing
        live = {k: v for k, v in live.items() if k in (existing.get("workflows") or {})} or live
    elif live:
        release = _write_release(ctx, "adopted", live, moment)
    findings = ctx["gate"].get("structure")
    findings = [f for f in findings if isinstance(f, dict)] if isinstance(findings, list) else []
    document = debt.from_findings(findings, job["id"], day=moment.date(),
                                  existing=debt.load(store.client.dir, job["agent"]))
    debt.write(store.client.dir, job["agent"], document)
    if release is not None:
        published = {key: e.get("version_id") for key, e in live.items()}
        agent = _update_agent(ctx, published, moment, status="live", adopted=True)
    else:
        agent = _update_agent(ctx, None, moment, adopted=True)
    _set_delivery(ctx, "recorded", "adopted" if release is not None else "adopted (not published: no release)")
    return {"delivery": "recorded", "release": release, "agent_status": agent.get("status"),
            "published": [{"key": k, "workflow_id": e.get("workflow_id"), "version_id": e.get("version_id")}
                          for k, e in sorted(live.items())] if release is not None else [],
            "debt": document["findings"]}


def record(store: Any, job_id: str, now: _dt.datetime | None = None) -> dict[str, Any]:
    """``deliver record ID``: end the delivery as the action says (publication, record, adopt, rollback)."""
    moment = now or utc_now()
    ctx = _context(store, job_id, now, check_fresh=False)
    ctx["store"] = store
    job = ctx["job"]
    existing = _job_release(ctx["agent_dir"], job["id"])
    if job["type"] == "adopt":
        result = _compute(store, ctx)
        if result["action"] == "wait-for-human":
            raise Refused(f"Delivery of {job['id']} is not allowed yet: {result['reasons'][0]}",
                          fix=f"Record the owner's answer with `agentfactory job approve {job['id']} --by NAME`.")
        return {"job": job["id"], "action": "record", **_adopt(ctx, moment)}
    if existing is not None:
        # A crash after the release line: finish from it, never write a second one.
        kind = existing.get("kind")
        if kind == "held":
            return {"job": job["id"], "action": "hold", **_finish_hold(ctx, moment)}
        listed = []
        if kind in PUBLISHING_KINDS:
            listed = [{"key": k, "workflow_id": w.get("id"), "version_id": w.get("version_id")}
                      for k, w in (existing.get("workflows") or {}).items()
                      if _published_by(existing, ctx, k)]
        return {"job": job["id"], "action": "publish" if listed else "record", **_finish(ctx, kind, moment, listed)}
    why = changed_after_gate(store, job, ctx["gate_at"], ctx["versions"], ctx["job_dir"])
    if why:
        raise Refused(why, fix=f"Run `agentfactory gate {job['id']}` again.")
    result = _compute(store, ctx)
    action = result["action"]
    if action == "wait-for-human":
        raise Refused(f"Delivery of {job['id']} is not allowed yet: {result['reasons'][0]}",
                      fix=f"Record the owner's answer with `agentfactory job approve {job['id']} --by NAME`.")
    if action == "hold":
        raise Refused(f"Job {job['id']} must be held, not recorded: {result['reasons'][0]}",
                      fix=f"Run `agentfactory deliver hold {job['id']}`, or complete go-live.md first.")
    if action == "publish":
        check_published(store, ctx, result["publish"])
        kind = "rollback" if job["type"] == "rollback" else "release"
        return {"job": job["id"], "action": "publish", **_finish(ctx, kind, moment, result["publish"])}
    if not store.flows.changes_n8n(job["type"]):
        _set_delivery(ctx, "recorded", "nothing to publish")
        return {"job": job["id"], "action": "record", "delivery": "recorded", "release": None,
                "agent_status": ctx["agent"].get("status"), "published": [], "debt_removed": _shrink_debt(ctx)}
    kind = "rollback" if job["type"] == "rollback" else "record"
    return {"job": job["id"], "action": "record", **_finish(ctx, kind, moment, [])}


def _published_by(release: dict[str, Any], ctx: dict[str, Any], key: str) -> bool:
    """Whether the job's release published workflow ``key`` (its version is in production per the captures)."""
    entry = (release.get("workflows") or {}).get(key) or {}
    wid, version = entry.get("id"), entry.get("version_id")
    if not wid:
        return False
    publish = captures.newest(ctx["store"].ws, tool="publish_workflow", key=wid, since=ctx["gate_at"],
                              where=lambda ref: ref.ok)
    return publish is not None and (publish.input.get("versionId") in (None, version))


def _finish_hold(ctx: dict[str, Any], moment: _dt.datetime) -> dict[str, Any]:
    exports = _gated_exports(ctx)
    release = _write_release(ctx, "held", exports, moment)
    agent = _update_agent(ctx, None, moment, status="ready")
    _set_delivery(ctx, "held", f"release {release.get('n')} (held)")
    return {"delivery": "held", "release": release, "agent_status": agent.get("status"), "published": []}


def hold(store: Any, job_id: str, now: _dt.datetime | None = None) -> dict[str, Any]:
    """``deliver hold ID``: a ``held`` release with its snapshot; ``status: ready``; ``job.delivery: held``."""
    moment = now or utc_now()
    ctx = _context(store, job_id, now, check_fresh=False)
    ctx["store"] = store
    job = ctx["job"]
    existing = _job_release(ctx["agent_dir"], job["id"])
    if existing is not None:
        if existing.get("kind") != "held":
            raise Refused(f"Job {job['id']} already wrote release {existing.get('n')} of kind {existing.get('kind')}.",
                          fix=f"Run `agentfactory deliver record {job['id']}` to finish it.")
        return {"job": job["id"], "action": "hold", **_finish_hold(ctx, moment)}
    why = changed_after_gate(store, job, ctx["gate_at"], ctx["versions"], ctx["job_dir"])
    if why:
        raise Refused(why, fix=f"Run `agentfactory gate {job['id']}` again.")
    result = _compute(store, ctx)
    if result["action"] != "hold":
        raise Refused(f"`deliver {job['id']}` answers {result['action']}, not hold.",
                      fix="Act on what `agentfactory deliver` says.", action=result["action"])
    return {"job": job["id"], "action": "hold", **_finish_hold(ctx, moment)}


# ---------------------------------------------------------------------------
# Commands


def register(sub: Any, common: Any) -> None:
    from .runtime import leaf

    p = leaf(sub, "deliver", "Delivery: `deliver ID` (report), `deliver record ID`, `deliver hold ID`.", common)
    p.add_argument("words", nargs="+", metavar="[record|hold] ID")
    p.set_defaults(handler=_h_deliver)


def _store(ctx: Any) -> Any:
    from .jobs import JobStore

    return JobStore(ctx.client, ctx.flows)


def _h_deliver(ctx: Any) -> tuple[Any, int, str]:
    words = list(ctx.args.words)
    if len(words) == 1 and words[0] not in ("record", "hold"):
        result = plan(_store(ctx), words[0])
        listed = ", ".join(f"{p['key']}@{p['version_id']}" for p in result["publish"])
        return result, 0, f"{result['job']}: {result['action']}" + (f" ({listed})." if listed else ".")
    if len(words) == 2 and words[0] in ("record", "hold"):
        fn = record if words[0] == "record" else hold
        result = fn(_store(ctx), words[1])
        return result, 0, f"{result['job']}: delivery {result.get('delivery')}."
    raise UsageError("Usage: agentfactory deliver ID | deliver record ID | deliver hold ID.")
