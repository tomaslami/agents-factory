"""Exports: the normalized content of one workflow version (SPEC section 7.3).

``agentfactory export take --job ID --as start|draft`` writes, for every
workflow of the job's agent, ``raw/export-<key>-<as>.json`` in the job folder,
built from the newest ``full`` capture of ``get_workflow_details``::

    {"v": 1, "workflow_id": "...", "key": "main", "name": "...", "as": "draft",
     "version_id": "...", "active_version_id": "...",
     "nodes": [], "connections": {}, "node_groups": [], "settings": {},
     "sha256": "...", "settings_sha256": "...",
     "captured_at": "...", "capture": ".agentfactory/captures/...json"}

* ``sha256`` is the content hash of ``nodes`` (sorted by id), ``connections``
  and ``node_groups``: what an n8n version holds. ``settings_sha256`` is apart.
* Live exports: when the workflow is published and its published version is not
  the draft, ``raw/export-<key>-live.json`` comes from the newest
  ``get_workflow_version`` capture of the published version (settings from the
  ``full`` capture). When both ids are equal it is a copy of the draft export.
  An unpublished workflow has no live export.
* An export is stale when a newer capture of a draft-changing call exists for
  that workflow, or a newer capture shows another draft ``versionId``.
* ``--as start`` is taken once per job; a workflow whose start ``sha256``
  differs from its snapshot in the agent's last release is a dirty draft.

``agentfactory export outline --job ID [--as start|draft|live]`` writes
``raw/outline-<key>.md``: a compact rendering for reviewers. It shows credential
types only, never ids, trims long values and redacts anything the secret scan flags.

API: :func:`export_path`, :func:`load_export`, :func:`content_hash`,
:func:`settings_hash`, :func:`build_export`, :func:`find_full_capture`,
:func:`stale_reason`, :func:`confirm_fresh`, :func:`take`, :func:`outline`.
"""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Any

from . import captures, releases
from .errors import Refused, UsageError
from .util import atomic_write_json, atomic_write_text, content_hash as _hash, iso, parse_iso, read_json, utc_now

EXPORT_VERSION = 1
AS_VALUES = ("start", "draft", "live")
TAKE_VALUES = ("start", "draft")
STICKY_TYPE = "n8n-nodes-base.stickyNote"
STICKY_DEFAULT_SIZE = (240, 160)
MAX_VALUE = 80
MAX_PARAMS = 12
MAX_NOTE = 160


# ---------------------------------------------------------------------------
# Paths and hashes


def export_path(job_dir: Path, key: str, as_: str) -> Path:
    return Path(job_dir) / "raw" / f"export-{key}-{as_}.json"


def outline_path(job_dir: Path, key: str) -> Path:
    return Path(job_dir) / "raw" / f"outline-{key}.md"


def load_export(job_dir: Path, key: str, as_: str) -> dict[str, Any] | None:
    """The export file, or None when it is missing or not a JSON object."""
    try:
        data = read_json(export_path(job_dir, key, as_))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _node_sort_key(node: Any) -> tuple[str, str]:
    if not isinstance(node, dict):
        return ("", "")
    return (str(node.get("id") or ""), str(node.get("name") or ""))


def sorted_nodes(nodes: Any) -> list[Any]:
    return sorted(list(nodes or []), key=_node_sort_key)


def content_hash(nodes: Any, connections: Any, node_groups: Any) -> str:
    """SHA-256 of the canonical JSON of nodes (sorted by id), connections and node groups."""
    return _hash({"nodes": sorted_nodes(nodes), "connections": connections or {}, "node_groups": node_groups or []})


def settings_hash(settings: Any) -> str:
    return _hash(settings or {})


# ---------------------------------------------------------------------------
# Building


def _capture_doc(ref: Any) -> tuple[dict[str, Any], str | None, str | None]:
    """``(document, relative path, at)`` of a CaptureRef or a capture dict."""
    if isinstance(ref, captures.CaptureRef):
        return ref.data, ref.rel, ref.data.get("at") or iso(ref.at)
    if isinstance(ref, dict):
        return ref, ref.get("_path") or ref.get("path"), ref.get("at")
    raise UsageError("build_export needs a capture.")


def build_export(capture_ref: Any, key: str, as_: str, settings_ref: Any = None) -> dict[str, Any]:
    """The export dict of one capture (pure).

    ``capture_ref`` is a ``get_workflow_details`` capture at level ``full``, or a
    ``get_workflow_version`` capture for a live export; in the second case
    ``settings_ref`` (the ``full`` capture) supplies the name, settings and
    published version id, and the capture time.
    """
    if as_ not in AS_VALUES:
        raise UsageError(f"--as must be one of {', '.join(AS_VALUES)}.")
    doc, path, at = _capture_doc(capture_ref)
    response = doc.get("response") if isinstance(doc.get("response"), dict) else {}
    if doc.get("tool") == "get_workflow_version":
        side = captures.response_workflow(_capture_doc(settings_ref)[0]) if settings_ref is not None else None
        side = side or {}
        nodes, connections = response.get("nodes"), response.get("connections")
        groups = response.get("nodeGroups")
        workflow_id = response.get("workflowId") or side.get("id")
        version_id = response.get("versionId")
        active = side.get("activeVersionId") if side else version_id
        name = side.get("name") or response.get("name")
        settings = side.get("settings")
        if settings_ref is not None:
            at = _capture_doc(settings_ref)[2] or at
    else:
        workflow = captures.response_workflow(doc) or {}
        nodes, connections, groups = workflow.get("nodes"), workflow.get("connections"), workflow.get("nodeGroups")
        workflow_id = workflow.get("id") or (doc.get("input") or {}).get("workflowId")
        version_id = workflow.get("versionId")
        active = workflow.get("activeVersionId")
        name = workflow.get("name")
        settings = workflow.get("settings")
    nodes = sorted_nodes(nodes if isinstance(nodes, list) else [])
    connections = connections if isinstance(connections, dict) else {}
    groups = groups if isinstance(groups, list) else []
    settings = settings if isinstance(settings, dict) else {}
    return {
        "v": EXPORT_VERSION, "workflow_id": str(workflow_id) if workflow_id is not None else None, "key": key,
        "name": name, "as": as_,
        "version_id": str(version_id) if version_id else None,
        "active_version_id": str(active) if active else None,
        "nodes": nodes, "connections": connections, "node_groups": groups, "settings": settings,
        "sha256": content_hash(nodes, connections, groups), "settings_sha256": settings_hash(settings),
        "captured_at": at, "capture": path,
    }


def _is_full(ref: captures.CaptureRef, workflow_id: str) -> bool:
    if not ref.ok:
        return False
    level = ref.input.get("detailLevel", "full")
    if level not in (None, "full"):
        return False
    workflow = captures.response_workflow(ref)
    return bool(workflow) and isinstance(workflow.get("nodes"), list) and str(workflow.get("id")) == str(workflow_id)


def find_full_capture(ws: Any, workflow_id: str) -> captures.CaptureRef | None:
    """The newest successful ``get_workflow_details`` capture at level ``full`` of a workflow."""
    return captures.newest(ws, tool="get_workflow_details", key=workflow_id, where=lambda r: _is_full(r, workflow_id))


def find_version_capture(ws: Any, workflow_id: str, version_id: str) -> captures.CaptureRef | None:
    """The newest successful ``get_workflow_version`` capture of one version."""
    def where(ref: captures.CaptureRef) -> bool:
        response = ref.response if isinstance(ref.response, dict) else {}
        return (ref.ok and str(response.get("versionId") or ref.input.get("versionId")) == str(version_id)
                and isinstance(response.get("nodes"), list))
    return captures.newest(ws, tool="get_workflow_version", key=workflow_id, where=where)


def _details_call(workflow_id: str, level: str = "full") -> str:
    return f'get_workflow_details with {{"workflowId": "{workflow_id}", "detailLevel": "{level}"}}'


# ---------------------------------------------------------------------------
# Staleness and freshness


def _newer_captures(ws: Any, export: dict[str, Any]):
    """Captures of the export's workflow newer than the capture it was built from, newest first."""
    workflow_id = export.get("workflow_id")
    if not workflow_id:
        return
    own = export.get("capture")
    base_at = parse_iso(export.get("captured_at"))
    for ref in captures.iter_captures(ws, key=str(workflow_id)):
        if own and ref.rel == own:
            return
        if base_at is not None and ref.at < base_at:
            return
        yield ref


def stale_reason(ws: Any, export: dict[str, Any], now: _dt.datetime | None = None) -> str | None:
    """Why an export is stale, or None.

    Draft and start exports: a newer capture of a draft-changing call on that
    workflow, or a newer capture showing another draft ``versionId``. Live
    exports: a newer capture showing another published version, or a newer
    publish / unpublish call.
    """
    live = export.get("as") == "live"
    key = export.get("key")
    for ref in _newer_captures(ws, export):
        when = iso(ref.at)
        if live:
            if ref.tool in ("publish_workflow", "unpublish_workflow", "archive_workflow"):
                return f"{ref.tool} was called on {key} at {when}, after the live export was taken."
            shown, active = captures.active_version_of(ref)
            if shown and active != export.get("version_id"):
                return (f"A capture of {when} shows published version {active} of {key}, "
                        f"not {export.get('version_id')}.")
            continue
        if captures.changes_draft(ref.tool, ref.input):
            return f"{ref.tool} was called on {key} at {when}, after the export was taken."
        shown = captures.draft_version_of(ref)
        if shown is not None and shown != export.get("version_id"):
            return f"A capture of {when} shows draft version {shown} of {key}, not {export.get('version_id')}."
    return None


def confirm_fresh(ws: Any, export: dict[str, Any], now: _dt.datetime | None = None) -> tuple[bool, str]:
    """True when a capture at most 15 minutes old (any detail level) shows the export's version.

    The newest ``get_workflow_details`` capture of the workflow decides: it
    must be fresh and show the export's ``version_id`` (for a live export, its
    published version). That is what catches an edit made in the n8n editor.
    """
    now = now or utc_now()
    workflow_id = export.get("workflow_id")
    key = export.get("key")
    live = export.get("as") == "live"
    fix = f"Fetch it again ({_details_call(workflow_id, 'execution')}) and retry."
    if not workflow_id:
        return False, "The export names no workflow."
    for ref in captures.iter_captures(ws, tool="get_workflow_details", key=str(workflow_id)):
        if not ref.ok or captures.response_workflow(ref) is None:
            continue
        if live:
            shown, version = captures.active_version_of(ref)
            if not shown:
                continue
        else:
            version = captures.draft_version_of(ref)
            if version is None:
                continue
        if not captures.is_fresh(ref, now):
            return False, f"The newest read of {key} is from {iso(ref.at)}, older than 15 minutes. {fix}"
        if version != export.get("version_id"):
            return False, (f"The newest read of {key} ({iso(ref.at)}) shows version {version}, not the exported "
                           f"{export.get('version_id')}: the workflow changed. Fetch it (level full), take the "
                           "export again and retry.")
        return True, ""
    return False, f"No read of {key} exists. {fix}"


# ---------------------------------------------------------------------------
# Taking exports


def _job(store: Any, job: Any) -> dict[str, Any]:
    if isinstance(job, dict):
        return job
    return store.load(store.resolve_id(str(job)))


def _agent(store: Any, job: dict[str, Any]) -> dict[str, Any]:
    from .agents import load_agent

    if not job.get("agent"):
        raise Refused(f"Job {job['id']} concerns no agent, so it has no workflows to export.",
                      fix=f"Attach the agent with `agentfactory job set {job['id']} --agent <slug>`.")
    return load_agent(store.client.dir, job["agent"])


def agent_workflows(agent: dict[str, Any], include_utility: bool = True) -> list[dict[str, Any]]:
    out = []
    for workflow in agent.get("workflows") or []:
        if isinstance(workflow, dict) and workflow.get("key") and workflow.get("id"):
            if include_utility or workflow.get("role") != "utility":
                out.append(workflow)
    return out


def take(store: Any, job: Any, as_: str, now: _dt.datetime | None = None) -> dict[str, Any]:
    """``export take``: write the exports of every workflow of the job's agent; returns the report.

    Nothing is written unless every needed capture exists and no export would
    be stale. ``--as start`` is refused when the job already has start exports.
    """
    if as_ not in TAKE_VALUES:
        raise UsageError(f"--as must be start or draft, not {as_!r}.")
    job = _job(store, job)
    agent = _agent(store, job)
    workflows = agent_workflows(agent)
    jid = job["id"]
    if not workflows:
        raise Refused(f"Agent {job['agent']} has no bound workflow yet.",
                      fix="Bind its workflows with `agentfactory agent bind`, then take the export.")
    job_dir = store.job_dir(jid)
    if as_ == "start":
        taken = [w["key"] for w in workflows if export_path(job_dir, w["key"], "start").is_file()]
        if taken:
            raise Refused(f"The start export of job {jid} was already taken ({', '.join(taken)}); it is taken once.",
                          fix=f"Use `agentfactory export take --job {jid} --as draft` for the current draft.")
    ws = store.ws
    missing: list[str] = []
    stale: list[str] = []
    planned: list[tuple[str, dict[str, Any]]] = []
    lives: list[tuple[str, dict[str, Any] | None]] = []
    for workflow in workflows:
        key, workflow_id = workflow["key"], str(workflow["id"])
        ref = find_full_capture(ws, workflow_id)
        if ref is None:
            missing.append(_details_call(workflow_id))
            continue
        export = build_export(ref, key, as_)
        why = stale_reason(ws, export, now)
        if why:
            stale.append(f"{key}: {why}")
            continue
        planned.append((key, export))
        active, version = export.get("active_version_id"), export.get("version_id")
        if not active:
            lives.append((key, None))
        elif active == version:
            lives.append((key, {**export, "as": "live"}))
        else:
            vref = find_version_capture(ws, workflow_id, active)
            if vref is None:
                missing.append(f'get_workflow_version with {{"workflowId": "{workflow_id}", "versionId": "{active}"}}')
                continue
            lives.append((key, build_export(vref, key, "live", settings_ref=ref)))
    if missing:
        raise Refused("Missing capture(s) for the export: make " + "; ".join(missing) + ".",
                      fix=f"Make those connector calls (the explorer's fetch duty), then run "
                          f"`agentfactory export take --job {jid} --as {as_}` again.", missing=missing)
    if stale:
        raise Refused("The newest full read is stale: " + " ".join(stale),
                      fix=f"Fetch the workflow again (level full), then run "
                          f"`agentfactory export take --job {jid} --as {as_}` again.", stale=stale)
    written = []
    for key, export in planned:
        atomic_write_json(export_path(job_dir, key, as_), export)
        written.append(_summary(job_dir, export))
    live_written = []
    for key, export in lives:
        path = export_path(job_dir, key, "live")
        if export is None:
            if path.is_file():
                path.unlink()
            continue
        atomic_write_json(path, export)
        live_written.append(_summary(job_dir, export))
    report: dict[str, Any] = {"ok": True, "job": jid, "agent": job["agent"], "as": as_, "exports": written,
                              "live": live_written}
    if as_ == "start":
        agent_dir = store.client.agent_dir(job["agent"])
        release = releases.last(agent_dir, releases.KINDS)
        dirty: list[str] = []
        if release is not None:
            for key, export in planned:
                snap = releases.load_snapshot(agent_dir, release, key)
                if snap is not None and snap.get("sha256") != export["sha256"]:
                    dirty.append(key)
        if dirty:
            from .jobs import set_dirty_draft

            set_dirty_draft(store, jid, dirty)
        report["release"] = release.get("n") if release else None
        report["dirty_draft"] = sorted(dirty)
    return report


def _summary(job_dir: Path, export: dict[str, Any]) -> dict[str, Any]:
    path = export_path(job_dir, export["key"], export["as"])
    return {"key": export["key"], "workflow_id": export["workflow_id"], "as": export["as"],
            "path": f"raw/{path.name}", "version_id": export["version_id"],
            "active_version_id": export["active_version_id"], "sha256": export["sha256"],
            "settings_sha256": export["settings_sha256"], "captured_at": export["captured_at"]}


# ---------------------------------------------------------------------------
# Outline


def _safe(text: Any, key: str | None = None, limit: int = MAX_VALUE) -> str:
    """One value for the outline: secrets redacted, whitespace collapsed, trimmed."""
    from .scan import scan_text, scan_value

    if not isinstance(text, str):
        text = json.dumps(text, ensure_ascii=False, sort_keys=True, default=str)
    if scan_value(key, text) or any(f["kind"] == "secret" for f in scan_text(text, personal=False)):
        return "[redacted]"
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 3] + "..."


def _flatten(value: Any, pointer: str = "") -> list[tuple[str, Any]]:
    if isinstance(value, dict) and value:
        out: list[tuple[str, Any]] = []
        for k in value:
            token = str(k).replace("~", "~0").replace("/", "~1")
            out += _flatten(value[k], f"{pointer}/{token}")
        return out
    if isinstance(value, list) and value and len(value) <= 20:
        out = []
        for index, item in enumerate(value):
            out += _flatten(item, f"{pointer}/{index}")
        return out
    return [(pointer or "/", value)]


def _position(node: dict[str, Any]) -> tuple[float, float] | None:
    pos = node.get("position")
    if isinstance(pos, list) and len(pos) >= 2 and all(isinstance(p, (int, float)) for p in pos[:2]):
        return float(pos[0]), float(pos[1])
    return None


def _sections(nodes: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any] | None, list[dict[str, Any]]]]:
    """Nodes grouped by the sticky note whose rectangle holds them (left to right, top to bottom)."""
    stickies = [n for n in nodes if n.get("type") == STICKY_TYPE and _position(n)]
    stickies.sort(key=lambda n: (_position(n)[0], _position(n)[1]))
    others = [n for n in nodes if n.get("type") != STICKY_TYPE]
    others.sort(key=lambda n: (_position(n) or (1e12, 1e12), str(n.get("name"))))
    buckets: list[tuple[str, dict[str, Any] | None, list[dict[str, Any]]]] = []
    for sticky in stickies:
        content = str((sticky.get("parameters") or {}).get("content") or "")
        heading = next((line.strip().lstrip("#").strip() for line in content.split("\n") if line.strip()), "")
        buckets.append((_safe(heading or str(sticky.get("name") or "Note"), limit=60), sticky, []))
    loose: list[dict[str, Any]] = []
    for node in others:
        pos = _position(node)
        placed = False
        if pos:
            for _, sticky, members in buckets:
                sx, sy = _position(sticky)
                params = sticky.get("parameters") or {}
                width = params.get("width") if isinstance(params.get("width"), (int, float)) else STICKY_DEFAULT_SIZE[0]
                height = params.get("height") if isinstance(params.get("height"), (int, float)) else STICKY_DEFAULT_SIZE[1]
                if sx <= pos[0] <= sx + width and sy <= pos[1] <= sy + height:
                    members.append(node)
                    placed = True
                    break
        if not placed:
            loose.append(node)
    buckets.append(("Not in a section", None, loose))
    return buckets


def _node_lines(node: dict[str, Any]) -> list[str]:
    name = _safe(node.get("name"), limit=60)
    bits = [f"`{node.get('type')}`"]
    if node.get("typeVersion") is not None:
        bits[0] += f" v{node.get('typeVersion')}"
    if node.get("disabled"):
        bits.append("disabled")
    creds = node.get("credentials")
    if isinstance(creds, dict) and creds:
        bits.append("credentials: " + ", ".join(sorted(str(t) for t in creds)))
    for setting in ("onError", "retryOnFail"):
        if node.get(setting) not in (None, False):
            bits.append(f"{setting}: {node.get(setting)}")
    lines = [f"- **{name}** — " + " · ".join(bits)]
    if node.get("notes"):
        lines.append(f"  - note: {_safe(node.get('notes'), limit=MAX_NOTE)}")
    params = _flatten(node.get("parameters") or {}) if node.get("parameters") else []
    shown = params[:MAX_PARAMS]
    for pointer, value in shown:
        key = pointer.rsplit("/", 1)[-1]
        lines.append(f"  - `{_safe(pointer, limit=60)}` = {_safe(value, key=key)}")
    if len(params) > len(shown):
        lines.append(f"  - … {len(params) - len(shown)} more parameter(s) in the export")
    return lines


def _edges(connections: dict[str, Any]) -> list[str]:
    lines = []
    for source in sorted(connections):
        by_type = connections[source]
        if not isinstance(by_type, dict):
            continue
        for ctype in sorted(by_type):
            outputs = by_type[ctype]
            if not isinstance(outputs, list):
                continue
            for index, targets in enumerate(outputs):
                for target in targets or []:
                    if isinstance(target, dict):
                        suffix = f" [{ctype} {index}]" if ctype != "main" or len(outputs) > 1 else ""
                        lines.append(f"- {_safe(source, limit=60)} → {_safe(target.get('node'), limit=60)}{suffix}")
    return lines


def render_outline(export: dict[str, Any]) -> str:
    """The Markdown outline of one export (pure)."""
    from .scan import scan_text

    nodes = [n for n in export.get("nodes") or [] if isinstance(n, dict)]
    lines = [f"# Outline: {_safe(export.get('name'), limit=80)} ({export.get('key')}, {export.get('as')})", "",
             f"- Workflow: {export.get('workflow_id')} · version {export.get('version_id')} · published "
             f"{export.get('active_version_id') or 'never'}",
             f"- Content hash: {str(export.get('sha256'))[:12]} · captured {export.get('captured_at')}",
             f"- Nodes: {len([n for n in nodes if n.get('type') != STICKY_TYPE])} · sticky notes: "
             f"{len([n for n in nodes if n.get('type') == STICKY_TYPE])}", "", "## Nodes by section", ""]
    for title, sticky, members in _sections(nodes):
        if sticky is None and not members:
            continue
        lines.append(f"### {title}")
        if sticky is not None:
            content = str((sticky.get("parameters") or {}).get("content") or "")
            lines.append(f"_Note:_ {_safe(content, limit=MAX_NOTE)}")
        lines.append("")
        for node in members:
            lines += _node_lines(node)
        if not members:
            lines.append("- (no nodes)")
        lines.append("")
    lines += ["## Edges", ""] + (_edges(export.get("connections") or {}) or ["- (none)"]) + [""]
    groups = export.get("node_groups") or []
    lines += ["## Groups", ""]
    if not groups:
        lines.append("- (none)")
    for group in groups:
        if isinstance(group, dict):
            label = group.get("name") or group.get("title") or group.get("label") or group.get("id") or "group"
            members = group.get("nodes") or group.get("nodeIds") or group.get("members") or []
            names = [m if isinstance(m, str) else (m.get("name") or m.get("id")) for m in members
                     if isinstance(m, (str, dict))]
            lines.append(f"- {_safe(label, limit=60)}: " + (", ".join(_safe(n, limit=60) for n in names) or "(empty)"))
        else:
            lines.append(f"- {_safe(group, limit=60)}")
    lines += ["", "## Settings", ""]
    settings = export.get("settings") or {}
    if not settings:
        lines.append("- (none)")
    for name in sorted(settings):
        lines.append(f"- {name}: {_safe(settings[name], key=name)}")
    safe_lines = []
    for line in lines:
        hits = [f["pattern"] for f in scan_text(line, personal=False) if f["kind"] == "secret"]
        safe_lines.append(f"[line removed: matched {', '.join(sorted(set(hits)))}]" if hits else line)
    return "\n".join(safe_lines).rstrip("\n") + "\n"


def outline(store: Any, job: Any, as_: str = "draft") -> dict[str, Any]:
    """``export outline``: write ``raw/outline-<key>.md`` for every workflow that has that export."""
    if as_ not in AS_VALUES:
        raise UsageError(f"--as must be one of {', '.join(AS_VALUES)}.")
    job = _job(store, job)
    agent = _agent(store, job)
    job_dir = store.job_dir(job["id"])
    written, missing, unpublished = [], [], []
    for workflow in agent_workflows(agent):
        key = workflow["key"]
        export = load_export(job_dir, key, as_)
        if export is None:
            if as_ == "live" and load_export(job_dir, key, "draft") is not None:
                unpublished.append(key)
            else:
                missing.append(key)
            continue
        path = outline_path(job_dir, key)
        atomic_write_text(path, render_outline(export))
        written.append({"key": key, "as": as_, "path": f"raw/{path.name}"})
    if missing:
        take_as = "draft" if as_ == "live" else as_
        raise Refused(f"No {as_} export for: {', '.join(missing)}.",
                      fix=f"Run `agentfactory export take --job {job['id']} --as {take_as}` first.", missing=missing)
    return {"ok": True, "job": job["id"], "as": as_, "outlines": written, "unpublished": unpublished}


# ---------------------------------------------------------------------------
# Commands


def register(sub: Any, common: Any) -> None:
    from .runtime import group, leaf

    g = group(sub, "export", "Exports of the agent's workflows, from captures.", common)
    p = leaf(g, "take", "Write raw/export-<key>-<as>.json for every workflow of the job's agent.", common)
    p.add_argument("--job", required=True)
    p.add_argument("--as", dest="as_", required=True, choices=TAKE_VALUES)
    p.set_defaults(handler=_h_take)
    p = leaf(g, "outline", "Write raw/outline-<key>.md, a compact rendering of an export.", common)
    p.add_argument("--job", required=True)
    p.add_argument("--as", dest="as_", default="draft", choices=AS_VALUES)
    p.set_defaults(handler=_h_outline)


def _store(ctx: Any) -> Any:
    from .jobs import JobStore

    return JobStore(ctx.client, ctx.flows)


def _h_take(ctx: Any) -> tuple[Any, int, str]:
    store = _store(ctx)
    report = take(store, store.resolve_id(ctx.args.job), ctx.args.as_)
    message = f"Took {len(report['exports'])} {ctx.args.as_} export(s)."
    if report.get("dirty_draft"):
        message += " Dirty draft: " + ", ".join(report["dirty_draft"]) + " (ask the owner what those changes are)."
    return report, 0, message


def _h_outline(ctx: Any) -> tuple[Any, int, str]:
    store = _store(ctx)
    report = outline(store, store.resolve_id(ctx.args.job), ctx.args.as_)
    return report, 0, f"Wrote {len(report['outlines'])} outline(s)."


__all__ = ["export_path", "load_export", "content_hash", "settings_hash", "build_export", "stale_reason",
           "confirm_fresh", "take", "outline", "render_outline", "find_full_capture"]
