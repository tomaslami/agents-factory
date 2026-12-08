"""Going back to an earlier release (SPEC sections 9.2 and 9.5, flow ``rollback``).

``agentfactory rollback plan --job ID [--release N]`` writes ``rollback.json`` in
the job folder::

    {"release": 2, "from_release": 3,
     "workflows": {"main": {"workflow_id": "...", "version_id": "...", "sha256": "...",
                            "snapshot": "snapshots/r002/main.json"}},
     "agent_json": "snapshots/r002/agent.json", "at": "..."}

Paths are relative to the agent folder, like a release's ``snapshot`` field.
``from_release`` is the release production runs now: the last release that
published (kinds ``release``, ``adopted``, ``rollback``). The default target is
the publishing release before it. An explicit ``--release N`` must be an earlier
release (any kind) with a snapshot. Refused for a job that is not of type
``rollback``.

``agentfactory rollback files --job ID`` restores ``agent.json`` from that
snapshot, keeping the current ``status``, ``adopted`` and each workflow's
``published_version`` / ``published_at`` (delivery rewrites those), then writes
every declared prompt and tool file from the snapshot exports. Scenario files,
workflow settings and data are not rolled back.

API: :func:`plan`, :func:`files`, :func:`load_plan`.
"""

from __future__ import annotations

import copy
import datetime as _dt
from pathlib import Path
from typing import Any

from . import releases
from .errors import Refused, UsageError
from .util import atomic_write_json, iso, posix, read_json, utc_now

PUBLISHING_KINDS = ("release", "adopted", "rollback")
PLAN_FILE = "rollback.json"
NOT_ROLLED_BACK = ["scenario files", "workflow settings", "data"]


def _job(store: Any, job_id: str) -> dict[str, Any]:
    job = store.load(store.resolve_id(job_id))
    if job.get("type") != "rollback":
        raise Refused(f"Job {job['id']} is a {job.get('type')} job; only a rollback job returns to a release.",
                      fix="Create a rollback job: `agentfactory job create --type rollback --agent <slug> --title \"...\"`.",
                      job_id=job["id"])
    if not job.get("agent"):
        raise Refused(f"Job {job['id']} concerns no agent.", fix=f"Run `agentfactory job set {job['id']} --agent <slug>`.")
    return job


def _number(release: dict[str, Any]) -> int | None:
    n = release.get("n")
    return n if isinstance(n, int) and not isinstance(n, bool) else None


def plan(store: Any, job_id: str, release: int | None = None, now: _dt.datetime | None = None) -> dict[str, Any]:
    """Choose the release to return to and write ``rollback.json``; returns its content."""
    job = _job(store, job_id)
    agent_dir = store.client.agent_dir(job["agent"])
    history = releases.read(agent_dir)
    publishing = [r for r in history if r.get("kind") in PUBLISHING_KINDS and _number(r) is not None]
    if not publishing:
        raise Refused(f"Agent {job['agent']} was never published: there is no release to go back from.",
                      fix="Offer a bugfix job instead, or pause the trigger in n8n by hand.")
    current = publishing[-1]
    from_n = _number(current)
    if release is None:
        earlier = [r for r in publishing if _number(r) < from_n]
        if not earlier:
            raise Refused(f"Agent {job['agent']} has no publishing release before release {from_n}.",
                          fix="A rollback needs an earlier release with a snapshot; offer a bugfix job instead.")
        target = earlier[-1]
    else:
        target = releases.get(agent_dir, release)
        if target is None:
            raise Refused(f"Agent {job['agent']} has no release {release}.",
                          fix="Pick a release number from releases.jsonl.", releases=[_number(r) for r in history])
        if release >= from_n:
            raise Refused(f"Release {release} is not earlier than release {from_n}, which production runs now.",
                          fix="Pick an earlier release.")
    n = _number(target)
    exports = releases.snapshot_exports(agent_dir, target)
    agent_json = releases.snapshot_agent(agent_dir, target)
    if not exports or agent_json is None:
        raise Refused(f"Release {n} has no complete snapshot (exports and agent.json), so it cannot be restored.",
                      fix="Pick another release, or offer a bugfix job instead.", release=n)
    folder = posix(Path(target.get("snapshot") or posix(releases.snapshot_dir(agent_dir, n).relative_to(agent_dir))))
    workflows = {}
    for key, export in sorted(exports.items()):
        workflows[key] = {"workflow_id": export.get("workflow_id"), "version_id": export.get("version_id"),
                          "sha256": export.get("sha256"), "snapshot": f"{folder}/{key}.json"}
    data = {"release": n, "from_release": from_n, "workflows": workflows,
            "agent_json": f"{folder}/{releases.AGENT_SNAPSHOT}", "at": iso(now or utc_now())}
    atomic_write_json(store.job_dir(job["id"]) / PLAN_FILE, data)
    return data


def load_plan(store: Any, job: dict[str, Any]) -> dict[str, Any]:
    try:
        data = read_json(store.job_dir(job["id"]) / PLAN_FILE)
    except (OSError, ValueError) as exc:
        raise Refused("rollback.json is missing or invalid in the job folder.",
                      fix=f"Run `agentfactory rollback plan --job {job['id']}` first.") from exc
    if not isinstance(data, dict) or not isinstance(data.get("release"), int):
        raise Refused("rollback.json names no release.", fix=f"Run `agentfactory rollback plan --job {job['id']}` again.")
    return data


def files(store: Any, job_id: str) -> dict[str, Any]:
    """Restore ``agent.json`` and the declared prompt and tool files from the planned snapshot."""
    from . import prompts
    from .agents import load_agent, save_agent

    job = _job(store, job_id)
    data = load_plan(store, job)
    n = data["release"]
    client_dir = store.client.dir
    agent_dir = store.client.agent_dir(job["agent"])
    snap_agent = releases.snapshot_agent(agent_dir, n)
    exports = releases.snapshot_exports(agent_dir, n)
    if snap_agent is None or not exports:
        raise Refused(f"The snapshot of release {n} is missing or incomplete.",
                      fix=f"Run `agentfactory rollback plan --job {job['id']}` with a release that has a snapshot.")
    current = load_agent(client_dir, job["agent"])
    restored = copy.deepcopy(snap_agent)
    restored["status"] = current.get("status")
    restored["adopted"] = current.get("adopted")
    now_by_key = {w.get("key"): w for w in current.get("workflows") or [] if isinstance(w, dict)}
    for workflow in restored.get("workflows") or []:
        if not isinstance(workflow, dict):
            continue
        live = now_by_key.get(workflow.get("key")) or {}
        workflow["published_version"] = live.get("published_version")
        workflow["published_at"] = live.get("published_at")
    snap_keys = {w.get("key") for w in restored.get("workflows") or [] if isinstance(w, dict)}
    dropped = sorted(k for k in now_by_key if k not in snap_keys)
    save_agent(client_dir, job["agent"], restored)
    written: dict[str, Any] = {}
    for key, export in sorted(exports.items()):
        export = dict(export)
        export.setdefault("key", key)
        written[key] = prompts.sync_from_export(client_dir, job["agent"], export)
    return {"job": job["id"], "release": n, "agent_json": f"agents/{job['agent']}/agent.json",
            "kept": ["status", "adopted", "published_version", "published_at"], "workflows_dropped": dropped,
            "prompts": written, "not_rolled_back": NOT_ROLLED_BACK}


# ---------------------------------------------------------------------------
# Commands


def register(sub: Any, common: Any) -> None:
    from .runtime import group, leaf

    g = group(sub, "rollback", "Return an agent to an earlier release.", common)
    p = leaf(g, "plan", "Write rollback.json: the release to return to (default: the one before the last).", common)
    p.add_argument("--job", required=True)
    p.add_argument("--release", type=int)
    p.set_defaults(handler=_h_plan)
    p = leaf(g, "files", "Restore agent.json and the prompt files from the planned snapshot.", common)
    p.add_argument("--job", required=True)
    p.set_defaults(handler=_h_files)


def _store(ctx: Any) -> Any:
    from .jobs import JobStore

    return JobStore(ctx.client, ctx.flows)


def _h_plan(ctx: Any) -> tuple[Any, int, str]:
    if ctx.args.release is not None and ctx.args.release < 1:
        raise UsageError("--release is a release number (1 or more).")
    data = plan(_store(ctx), ctx.args.job, ctx.args.release)
    return data, 0, f"rollback.json written: return to release {data['release']} (from {data['from_release']})."


def _h_files(ctx: Any) -> tuple[Any, int, str]:
    result = files(_store(ctx), ctx.args.job)
    count = sum(len(r.get("written") or []) for r in result["prompts"].values())
    return result, 0, f"agent.json restored from release {result['release']}; {count} prompt file(s) written."
