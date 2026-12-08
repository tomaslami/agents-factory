"""``agentfactory hook guard``: the guard hook (SPEC sections 14 and 14.2).

Reads the PreToolUse payload on stdin and decides before the call happens:
exit 0 and print nothing to allow; exit 2 with one paragraph on stderr (what was
blocked, why, and the fix) to deny.

* No workspace above the payload's ``cwd``: exit 0 at once, importing nothing
  heavy. Malformed stdin is judged against the process's working folder: outside
  a workspace exit 0, inside one exit 2.
* The workspace has bound connectors and the tool's prefix is not one of them:
  allowed. A workflow no ``agent.json`` of the workspace declares: allowed.
* Then every row of the table of SPEC 14.2 (see :func:`judge`).
* **Fails closed** inside a workspace: any internal error while judging exits 2
  and says to run ``agentfactory doctor``.

Imported by the fast path in ``cli.py``: only ``json``, ``os`` and ``sys`` at import time.

API: :func:`judge(payload, now=None) -> (allowed, message)`, :func:`main() -> int`.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any

GUARDED = ("publish_workflow", "unpublish_workflow", "archive_workflow", "execute_workflow", "update_workflow")
DOCTOR = ("Agents Factory: the guard hook hit an internal error while judging this connector call inside a "
          "workspace ({detail}), so the call is blocked to stay on the safe side. Fix: run `agentfactory doctor`, "
          "repair what it reports, and retry the call.")


def _deny(tool: str, workflow: str, agent: str | None, why: str, fix: str) -> tuple[bool, str]:
    who = f" (agent {agent})" if agent else ""
    return False, f"Agents Factory blocked {tool} on workflow {workflow}{who}: {why} Fix: {fix}"


def _find_root(cwd: Any) -> Any:
    from .workspace import find_root

    return find_root(cwd)


def judge(payload: Any, now: Any = None) -> tuple[bool, str]:
    """The decision for one PreToolUse payload: ``(allowed, message)``. Never raises."""
    if not isinstance(payload, dict):
        root = _find_root(os.getcwd())
        if root is None:
            return True, ""
        return False, DOCTOR.format(detail="the hook payload is not a JSON object")
    cwd = payload.get("cwd")
    root = _find_root(cwd if isinstance(cwd, str) and cwd else os.getcwd())
    if root is None:
        return True, ""
    try:
        return _judge(root, payload, now)
    except Exception as exc:  # noqa: BLE001 - fail closed inside a workspace
        return False, DOCTOR.format(detail=f"{type(exc).__name__}: {exc}")


def _judge(root: Any, payload: dict[str, Any], now: Any) -> tuple[bool, str]:
    from . import captures
    from .workspace import Workspace

    prefix, tool = captures.split_tool_name(str(payload.get("tool_name") or ""))
    ws = Workspace(root)
    bound = ws.bound_prefixes()
    if bound and prefix not in bound:
        return True, ""
    if tool not in GUARDED:
        return True, ""
    tool_input = payload.get("tool_input")
    if tool_input is None:
        tool_input = {}
    if not isinstance(tool_input, dict):
        raise ValueError("tool_input is not an object")
    workflow_id = tool_input.get("workflowId")
    if not workflow_id:
        return _deny(tool, "(none)", None, "the call names no workflowId, so the guard cannot tell whether it "
                     "touches a managed workflow.", "Pass the workflowId of the workflow you mean.")
    from .agents import managed_workflows, unreadable_agents

    info = managed_workflows(ws).get(str(workflow_id))
    if info is None:
        broken = unreadable_agents(ws)
        if broken:
            # An agent file that cannot be read may be the one that declares this workflow.
            return _deny(tool, str(workflow_id), None,
                         "an agent file of this workspace cannot be read (" + ", ".join(broken) + "), so the guard "
                         "cannot tell whether this workflow is managed.",
                         "Restore that file from the last checkpoint, then run `agentfactory doctor`.")
        return True, ""
    return _judge_managed(ws, tool, tool_input, str(workflow_id), info, now)


def _judge_managed(ws: Any, tool: str, tool_input: dict[str, Any], workflow_id: str, info: dict[str, Any],
                   now: Any) -> tuple[bool, str]:
    from pathlib import Path

    from . import flows as flowsmod
    from .agents import load_agent, workflow_by_key
    from .jobs import TERMINAL, JobStore, draft_holder, jobs_for_agent

    client = ws.client(info["client"])
    slug = info["agent"]
    agent = load_agent(client.dir, slug)
    store = JobStore(client, flowsmod.load(Path(__file__).resolve().parents[2]))
    workflow = workflow_by_key(agent, info.get("key")) or {}
    role = workflow.get("role") or info.get("role")

    def at_deliver() -> list[dict[str, Any]]:
        return [j for j in jobs_for_agent(store, slug) if j.get("stage") == "deliver" and j.get("status") not in TERMINAL]

    if tool == "publish_workflow":
        version = tool_input.get("versionId")
        if not version:
            return _deny(tool, workflow_id, slug, "publish_workflow without a versionId would publish whatever the "
                         "draft holds now, not the version the gate approved.",
                         "Call publish_workflow with the versionId that `agentfactory deliver <job>` lists.")
        from . import deliver
        from .errors import Refused

        reasons = []
        for job in at_deliver():
            try:
                result = deliver.plan(store, job["id"], now)
            except Refused as exc:
                reasons.append(f"job {job['id']}: {exc.message}")
                continue
            if result["action"] != "publish":
                reasons.append(f"job {job['id']}: `deliver` answers {result['action']}"
                               + (f" ({result['reasons'][0]})" if result.get("reasons") else ""))
                continue
            for item in result["publish"]:
                if str(item.get("workflow_id")) == workflow_id and str(item.get("version_id")) == str(version):
                    return True, ""
            listed = ", ".join(f"{i['workflow_id']}@{i['version_id']}" for i in result["publish"]) or "nothing"
            reasons.append(f"job {job['id']}: `deliver` lists {listed}, not {workflow_id}@{version}")
        why = ("no job of this agent is at stage deliver." if not reasons else
               "agentfactory deliver does not list this workflow and version (" + "; ".join(reasons) + ").")
        return _deny(tool, workflow_id, slug, f"Production changes only at delivery, and {why}",
                     "Publish only what `agentfactory deliver <job>` lists, with exactly the listed versionId, "
                     "after the gate passed and the delivery is allowed.")

    if tool in ("unpublish_workflow", "archive_workflow"):
        if not _is_published(ws, workflow, workflow_id):
            return True, ""
        for job in at_deliver():
            if job.get("approval"):
                return True, ""
        return _deny(tool, workflow_id, slug, f"the workflow is published, and {tool} takes it out of production; "
                     "that is allowed only for a job of this agent at stage deliver with a person's approval.",
                     "Bring the job to deliver and record the owner's approval with "
                     "`agentfactory job approve <job> --by NAME` first.")

    if tool == "execute_workflow":
        mode = tool_input.get("executionMode")
        if mode == "manual":
            door = agent.get("test_door") if isinstance(agent.get("test_door"), dict) else None
            trigger = (door or {}).get("trigger_node")
            if role == "utility":
                return True, ""
            if trigger and tool_input.get("triggerNodeName") == trigger:
                return True, ""
            got = tool_input.get("triggerNodeName")
            return _deny(tool, workflow_id, slug,
                         f"a manual run of a managed workflow must start at the agent's test door "
                         f"({trigger or 'none is declared'}), not at {got or 'the default trigger'}, so that live "
                         "channels and real customers are never reached.",
                         "Run exactly the call `agentfactory exam next` dictates (triggerNodeName = the test door).")
        if mode is None:
            why = ("the call has no executionMode, so it is judged as a production run (the careful side), and a "
                   "production-mode execution of a managed workflow is never allowed.")
        else:
            why = (f"executionMode {mode!r} is a production run, and a production-mode execution of a managed "
                   "workflow is never allowed.")
        return _deny(tool, workflow_id, slug, why,
                     "Test through the test door with executionMode \"manual\", exactly as `agentfactory exam next` "
                     "dictates.")

    # update_workflow
    from . import captures

    if captures.changes_settings(tool, tool_input) and agent.get("status") == "live":
        holder = draft_holder(store, slug)
        if holder is not None and holder.get("settings_approval"):
            return True, ""
        who = f"job {holder['id']} holds the draft but has no settings approval" if holder else \
            "no job of this agent holds the draft"
        return _deny(tool, workflow_id, slug, "workflow settings apply to production at once, and on a live agent "
                     f"they change only after a person approved that specific change; {who}.",
                     "Describe the change to the owner, record the answer with "
                     "`agentfactory job approve <job> --by NAME --scope settings`, then retry.")
    return True, ""


def _is_published(ws: Any, workflow: dict[str, Any], workflow_id: str) -> bool:
    """Published when ``agent.json`` says so or the newest read shows an ``activeVersionId`` (careful side)."""
    if workflow.get("published_version"):
        return True
    from . import captures

    ref = captures.newest(ws, tool="get_workflow_details", key=workflow_id,
                          where=lambda r: r.ok and captures.active_version_of(r)[0])
    return bool(ref is not None and captures.active_version_of(ref)[1])


def main() -> int:
    try:
        text = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        text = ""
    try:
        payload = json.loads(text) if text.strip() else None
    except ValueError:
        payload = None
    try:
        allowed, message = judge(payload)
    except Exception as exc:  # noqa: BLE001 - judge never raises; this is the last line of defense
        allowed, message = False, DOCTOR.format(detail=f"{type(exc).__name__}: {exc}")
        try:
            cwd = payload.get("cwd") if isinstance(payload, dict) else None
            if _find_root(cwd if isinstance(cwd, str) and cwd else os.getcwd()) is None:
                return 0
        except Exception:  # noqa: BLE001
            pass
    if allowed:
        return 0
    try:
        sys.stderr.write(message.rstrip() + "\n")
        sys.stderr.flush()
    except Exception:  # noqa: BLE001
        pass
    return 2
