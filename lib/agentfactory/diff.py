"""What a job changed (SPEC section 8.3).

``agentfactory diff --job ID`` compares the draft export of every non-utility
workflow of the job's agent with its baseline (the snapshot in the agent's last
release; empty when the agent has no release), and the client's files with the
job's ``raw/baseline-files.json``.

A change is a dict ``{"workflow", "kind", "node", "file", "detail"}``.

Workflow change kinds: ``node-added``, ``node-removed``, ``node-renamed``,
``node-moved``, ``node-parameters`` (``detail.pointers``: the changed JSON
pointers inside ``parameters``), ``node-credentials`` (``added``, ``removed``,
``swapped`` credential types), ``node-settings`` (``detail.keys``),
``node-type-version``, ``connection-added``, ``connection-removed``,
``workflow-settings`` (``detail.keys``) and ``notes`` (sticky notes, node notes
and node groups). Nodes are matched by ``id``, falling back to name.

File change kinds: ``prompt-file``, ``tool-file``, ``data-file``,
``scenario-file`` (``detail.change``: ``added``, ``removed``, ``retired``,
``weakened`` or ``changed``; fixtures carry ``detail.fixture: true``),
``rule-file``, ``decision-file``, ``agent-declaration`` (one change per changed
declaration area, ``detail.area``), ``design-file``, ``labels-file``
(``tests/judge-labels.jsonl``), and ``policy-file`` for ``project.json``,
``risk-map.json`` and the agent's ``debt.json``: the gate fails on those.

API: :func:`compare_exports` (pure), :func:`classify_path`,
:func:`file_changes`, :func:`declaration_changes`, :func:`compute`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import baseline as _baseline
from . import export as _export
from . import releases
from .errors import Refused

STICKY_TYPE = _export.STICKY_TYPE
#: Node keys compared on their own; every other key is a node setting.
NODE_CORE = ("id", "name", "type", "typeVersion", "position", "parameters", "credentials", "notes", "notesInFlow")
#: agent.json fields that the delivery writes; never a declaration change.
VOLATILE = ("schema_version", "status", "adopted")
WORKFLOW_VOLATILE = ("published_version", "published_at")
TEMPLATE_PREFIXES = ("SC-000-", "BR-000-", "0000-")
EMPTY_EXPORT = {"nodes": [], "connections": {}, "node_groups": [], "settings": {}}


def change(workflow: str | None, kind: str, node: str | None = None, file: str | None = None,
           **detail: Any) -> dict[str, Any]:
    return {"workflow": workflow, "kind": kind, "node": node, "file": file, "detail": detail}


# ---------------------------------------------------------------------------
# Workflows


def _pointer_token(key: Any) -> str:
    return str(key).replace("~", "~0").replace("/", "~1")


def changed_pointers(before: Any, after: Any, pointer: str = "") -> list[str]:
    """JSON pointers where two values differ (dicts by key, equal-length lists by index)."""
    if isinstance(before, dict) and isinstance(after, dict):
        out: list[str] = []
        for key in sorted(set(before) | set(after), key=str):
            sub = f"{pointer}/{_pointer_token(key)}"
            if key not in before or key not in after:
                out.append(sub)
            else:
                out += changed_pointers(before[key], after[key], sub)
        return out
    if isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        out = []
        for index, (a, b) in enumerate(zip(before, after)):
            out += changed_pointers(a, b, f"{pointer}/{index}")
        return out
    if before == after and type(before) is type(after):
        return []
    return [pointer or "/"]


def _is_sticky(node: dict[str, Any]) -> bool:
    return node.get("type") == STICKY_TYPE


def _nodes(export: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [n for n in (export or {}).get("nodes") or [] if isinstance(n, dict)]


def match_nodes(before: list[dict[str, Any]], after: list[dict[str, Any]]
                ) -> tuple[list[tuple[dict[str, Any], dict[str, Any]]], list[dict[str, Any]], list[dict[str, Any]]]:
    """``(pairs, removed, added)``: nodes matched by ``id``, then by name among the rest."""
    pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    by_id = {n["id"]: n for n in before if n.get("id")}
    used_before: set[int] = set()
    rest_after: list[dict[str, Any]] = []
    for node in after:
        old = by_id.get(node.get("id")) if node.get("id") else None
        if old is not None and id(old) not in used_before:
            pairs.append((old, node))
            used_before.add(id(old))
        else:
            rest_after.append(node)
    rest_before = [n for n in before if id(n) not in used_before]
    by_name: dict[Any, dict[str, Any]] = {}
    for node in rest_before:
        by_name.setdefault(node.get("name"), node)
    added = []
    for node in rest_after:
        old = by_name.get(node.get("name"))
        if old is not None and id(old) not in used_before:
            pairs.append((old, node))
            used_before.add(id(old))
        else:
            added.append(node)
    removed = [n for n in before if id(n) not in used_before]
    return pairs, removed, added


def _cred_map(node: dict[str, Any]) -> dict[str, Any]:
    creds = node.get("credentials")
    if not isinstance(creds, dict):
        return {}
    out = {}
    for ctype, value in creds.items():
        out[str(ctype)] = value.get("id") if isinstance(value, dict) else value
    return out


def _connections(export: dict[str, Any] | None, rename: dict[str, str] | None = None) -> set[tuple]:
    """Every edge as ``(source, type, output, target, target_type, input)``, names mapped through ``rename``."""
    rename = rename or {}
    out: set[tuple] = set()
    for source, by_type in ((export or {}).get("connections") or {}).items():
        if not isinstance(by_type, dict):
            continue
        for ctype, outputs in by_type.items():
            if not isinstance(outputs, list):
                continue
            for index, targets in enumerate(outputs):
                for target in targets or []:
                    if not isinstance(target, dict):
                        continue
                    out.add((rename.get(source, source), str(ctype), index,
                             rename.get(target.get("node"), target.get("node")), str(target.get("type") or ctype),
                             target.get("index") if isinstance(target.get("index"), int) else 0))
    return out


def compare_exports(baseline_export: dict[str, Any] | None, draft_export: dict[str, Any], key: str
                    ) -> list[dict[str, Any]]:
    """Every change from ``baseline_export`` (None: empty) to ``draft_export`` (pure)."""
    before, after = _nodes(baseline_export), _nodes(draft_export)
    pairs, removed, added = match_nodes(before, after)
    out: list[dict[str, Any]] = []
    for node in sorted(added, key=lambda n: str(n.get("name"))):
        if _is_sticky(node):
            out.append(change(key, "notes", node.get("name"), action="added", sticky=True, node_id=node.get("id")))
        else:
            out.append(change(key, "node-added", node.get("name"), node_id=node.get("id"), type=node.get("type"),
                              credentials=sorted(_cred_map(node))))
    for node in sorted(removed, key=lambda n: str(n.get("name"))):
        if _is_sticky(node):
            out.append(change(key, "notes", node.get("name"), action="removed", sticky=True, node_id=node.get("id")))
        else:
            out.append(change(key, "node-removed", node.get("name"), node_id=node.get("id"), type=node.get("type"),
                              credentials=sorted(_cred_map(node))))
    for old, new in sorted(pairs, key=lambda p: str(p[1].get("name"))):
        name = new.get("name")
        nid = new.get("id")
        if old.get("name") != name:
            out.append(change(key, "node-renamed", name, node_id=nid, **{"from": old.get("name"), "to": name}))
        if old.get("position") != new.get("position"):
            out.append(change(key, "node-moved", name, node_id=nid))
        if old.get("type") != new.get("type") or old.get("typeVersion") != new.get("typeVersion"):
            out.append(change(key, "node-type-version", name, node_id=nid, type_before=old.get("type"),
                              type_after=new.get("type"), version_before=old.get("typeVersion"),
                              version_after=new.get("typeVersion")))
        pointers = changed_pointers(old.get("parameters") or {}, new.get("parameters") or {})
        if pointers:
            if _is_sticky(new):
                out.append(change(key, "notes", name, action="changed", sticky=True, node_id=nid))
            else:
                out.append(change(key, "node-parameters", name, node_id=nid, pointers=pointers))
        if (old.get("notes"), old.get("notesInFlow")) != (new.get("notes"), new.get("notesInFlow")):
            out.append(change(key, "notes", name, action="changed", sticky=False, node_id=nid))
        before_creds, after_creds = _cred_map(old), _cred_map(new)
        if before_creds != after_creds:
            out.append(change(key, "node-credentials", name, node_id=nid,
                              added=sorted(t for t in after_creds if t not in before_creds),
                              removed=sorted(t for t in before_creds if t not in after_creds),
                              swapped=sorted(t for t in after_creds if t in before_creds
                                             and after_creds[t] != before_creds[t])))
        setting_keys = sorted(k for k in set(old) | set(new) if k not in NODE_CORE and old.get(k) != new.get(k))
        if setting_keys:
            out.append(change(key, "node-settings", name, node_id=nid, keys=setting_keys))
    rename = {old.get("name"): new.get("name") for old, new in pairs if old.get("name") != new.get("name")}
    edges_before = _connections(baseline_export, rename)
    edges_after = _connections(draft_export)
    for kind, edges in (("connection-added", edges_after - edges_before), ("connection-removed", edges_before - edges_after)):
        for source, ctype, output, target, ttype, index in sorted(edges, key=lambda e: tuple(str(x) for x in e)):
            out.append(change(key, kind, source, **{"from": source, "to": target, "type": ctype, "output": output,
                                                    "input": index, "target_type": ttype}))
    groups_before = (baseline_export or {}).get("node_groups") or []
    groups_after = draft_export.get("node_groups") or []
    if groups_before != groups_after:
        out.append(change(key, "notes", None, action="changed", node_groups=True))
    settings_before = (baseline_export or {}).get("settings") or {}
    settings_after = draft_export.get("settings") or {}
    keys = sorted(k for k in set(settings_before) | set(settings_after) if settings_before.get(k) != settings_after.get(k)
                  or (k in settings_before) != (k in settings_after))
    if keys:
        # A workflow with no baseline was never released: its settings are new with it (SPEC 8.3).
        extra = {"new_workflow": True} if baseline_export is None else {}
        out.append(change(key, "workflow-settings", None, keys=keys, **extra))
    return out


# ---------------------------------------------------------------------------
# Files


def classify_path(path: str, agent: str | None) -> str | None:
    """The change kind of a client-relative file path, or None when the path is not reported."""
    name = path.rsplit("/", 1)[-1]
    if name.startswith(TEMPLATE_PREFIXES):
        return None
    if path in ("project.json", "risk-map.json"):
        return "policy-file"
    if path.startswith("rules/"):
        return None if name == "INDEX.md" else "rule-file"
    if path.startswith("decisions/"):
        return "decision-file"
    parts = path.split("/")
    if len(parts) < 3 or parts[0] != "agents" or (agent and parts[1] != agent):
        return None
    inner = "/".join(parts[2:])
    if inner == "debt.json":
        return "policy-file"
    if inner == "releases.jsonl":
        return None  # written only by the CLI when a delivery is recorded
    if inner == "agent.json":
        return "agent-declaration"
    if inner.startswith("prompts/tools/"):
        return "tool-file"
    if inner.startswith("prompts/"):
        return "prompt-file"
    if inner.startswith("data/"):
        return "data-file"
    if inner == "tests/judge-labels.jsonl":
        return "labels-file"
    if inner.startswith("tests/"):
        return "scenario-file"
    return "design-file"


def _scenario_change(client_dir: Path, path: str, how: str, base: dict[str, Any]) -> dict[str, Any]:
    from . import scenarios as _scenarios

    fixture = not path.rsplit("/", 1)[-1].startswith("SC-") or "/fixtures/" in path
    if fixture:
        return {"change": how, "fixture": True}
    if how in ("added", "removed"):
        return {"change": how, "fixture": False}
    before = (base.get("scenarios") or {}).get(path)
    if not isinstance(before, dict):
        return {"change": "weakened", "fixture": False, "why": "no record of the scenario at the start of the job"}
    try:
        now = _scenarios.parse_file(Path(client_dir) / path)
    except (OSError, ValueError):
        return {"change": "weakened", "fixture": False, "why": "the scenario cannot be read"}
    detail = {"fixture": False, "status_before": before.get("status"), "status_after": now.get("status"),
              "then_before": before.get("then"), "then_after": len(now.get("then") or []),
              "judge_before": before.get("judge"), "judge_after": len(now.get("judge") or [])}
    if now.get("errors") and not (now.get("then") or now.get("judge")):
        return {"change": "weakened", **detail, "why": "the scenario no longer parses"}
    if now.get("status") != before.get("status") and before.get("status") == "active":
        return {"change": "retired", **detail}
    if now.get("status") == "retired" and before.get("status") != "retired":
        return {"change": "retired", **detail}
    if (isinstance(before.get("then"), int) and detail["then_after"] < before["then"]) or \
            (isinstance(before.get("judge"), int) and detail["judge_after"] < before["judge"]):
        return {"change": "weakened", **detail}
    return {"change": "changed", **detail}


def _declaration_areas(before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
    """Changed declaration areas between two ``agent.json`` documents."""
    areas: list[dict[str, Any]] = []
    for key in sorted(set(before) | set(after)):
        if key in VOLATILE:
            continue
        old, new = before.get(key), after.get(key)
        if key == "workflows":
            def strip(items: Any) -> Any:
                if not isinstance(items, list):
                    return items
                return [{k: v for k, v in w.items() if k not in WORKFLOW_VOLATILE} if isinstance(w, dict) else w
                        for w in items]
            old, new = strip(old), strip(new)
            if old != new:
                areas.append({"area": "workflows"})
        elif key == "entry":
            old_d, new_d = old if isinstance(old, dict) else {}, new if isinstance(new, dict) else {}
            for sub in sorted(set(old_d) | set(new_d)):
                if old_d.get(sub) != new_d.get(sub):
                    areas.append({"area": f"entry.{sub}", "before": old_d.get(sub), "after": new_d.get(sub)})
        elif key == "ai":
            old_d, new_d = old if isinstance(old, dict) else {}, new if isinstance(new, dict) else {}
            for sub in sorted(set(old_d) | set(new_d)):
                if sub == "tools":
                    areas += _tool_areas(old_d.get("tools") or [], new_d.get("tools") or [])
                elif old_d.get(sub) != new_d.get(sub):
                    areas.append({"area": f"ai.{sub}"})
        elif old != new:
            areas.append({"area": key})
    return areas


def _tool_areas(old: list[Any], new: list[Any]) -> list[dict[str, Any]]:
    by_old = {t.get("name"): t for t in old if isinstance(t, dict)}
    by_new = {t.get("name"): t for t in new if isinstance(t, dict)}
    out = []
    for name in sorted(set(by_old) | set(by_new), key=str):
        a, b = by_old.get(name), by_new.get(name)
        if a == b:
            continue
        if a is None:
            out.append({"area": "ai.tools", "tool": name, "action": "added", "effect": b.get("effect"),
                        "fields": sorted(b)})
        elif b is None:
            out.append({"area": "ai.tools", "tool": name, "action": "removed", "effect": a.get("effect"),
                        "fields": sorted(a)})
        else:
            fields = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
            out.append({"area": "ai.tools", "tool": name, "action": "changed", "effect": b.get("effect"),
                        "effect_before": a.get("effect"), "fields": fields})
    return out


def declaration_changes(agent_dir: Path, current: dict[str, Any] | None, path: str) -> list[dict[str, Any]]:
    """``agent-declaration`` changes: the current ``agent.json`` against the one in the last release's snapshot.

    The file baseline keeps hashes only, so the content an ``agent.json`` had
    before the job is not known; the snapshot of the last release is what is in
    production, and the right thing to judge a declaration change against. With
    no release the declarations are compared against an empty document.
    """
    release = releases.last(agent_dir, releases.KINDS)
    before = (releases.snapshot_agent(agent_dir, release) if release else None) or {}
    after = current if isinstance(current, dict) else {}
    areas = _declaration_areas(before, after)
    if not areas:
        return [change(None, "agent-declaration", None, path, area=None)]
    return [change(None, "agent-declaration", None, path, **area) for area in areas]


def file_changes(client_dir: Path, base: dict[str, Any] | None, agent: str | None) -> list[dict[str, Any]]:
    """File changes since the job's baseline, classified by path."""
    from .agents import load_agent

    if not base:
        return []
    compared = _baseline.compare(client_dir, base, agent)
    out: list[dict[str, Any]] = []
    for how in ("added", "removed", "changed"):
        for path in compared[how]:
            parts = path.split("/")
            owner = parts[1] if len(parts) > 2 and parts[0] == "agents" else agent
            kind = classify_path(path, owner)
            if kind is None:
                continue
            if kind == "scenario-file":
                out.append(change(None, kind, None, path, **_scenario_change(client_dir, path, how, base)))
            elif kind == "agent-declaration":
                current = None
                if how != "removed":
                    try:
                        current = load_agent(client_dir, owner)
                    except Exception:  # noqa: BLE001 - an unreadable agent.json is still a declaration change
                        current = None
                out += [{**c, "detail": {**c["detail"], "change": how}}
                        for c in declaration_changes(Path(client_dir) / "agents" / owner, current, path)]
            else:
                out.append(change(None, kind, None, path, change=how))
    return out


# ---------------------------------------------------------------------------
# Job


def _job(store: Any, job: Any) -> dict[str, Any]:
    if isinstance(job, dict):
        return job
    return store.load(store.resolve_id(str(job)))


def count_nodes(changes: list[dict[str, Any]]) -> int:
    """Distinct nodes with a change other than a move (sticky notes included)."""
    seen = set()
    for c in changes:
        if c.get("workflow") is None or c.get("node") is None:
            continue
        if c["kind"] in ("node-moved", "workflow-settings") or c["kind"].startswith("connection-"):
            continue
        seen.add((c["workflow"], c["detail"].get("node_id") or c["node"]))
    return len(seen)


def count_files(changes: list[dict[str, Any]]) -> int:
    return len({c["file"] for c in changes if c.get("file")})


def collect(store: Any, job: Any) -> dict[str, Any]:
    """Everything the diff and the risk need: changes, counts, workflows, draft exports and baselines."""
    from .agents import load_agent

    job = _job(store, job)
    jid = job["id"]
    if not job.get("agent"):
        raise Refused(f"Job {jid} concerns no agent, so there is nothing to compare.",
                      fix=f"Attach the agent with `agentfactory job set {jid} --agent <slug>`.")
    client_dir = store.client.dir
    agent = load_agent(client_dir, job["agent"])
    agent_dir = store.client.agent_dir(job["agent"])
    job_dir = store.job_dir(jid)
    workflows = _export.agent_workflows(agent, include_utility=False)
    drafts: dict[str, dict[str, Any]] = {}
    missing = []
    for workflow in workflows:
        export = _export.load_export(job_dir, workflow["key"], "draft")
        if export is None:
            missing.append(workflow["key"])
        else:
            drafts[workflow["key"]] = export
    if missing:
        raise Refused(f"No draft export for: {', '.join(missing)}.",
                      fix=f"Fetch the draft (get_workflow_details, level full), then run "
                          f"`agentfactory export take --job {jid} --as draft`.", missing=missing)
    baselines = releases.baseline_exports(agent_dir)
    changes: list[dict[str, Any]] = []
    summary: dict[str, Any] = {}
    for key in list(drafts) + sorted(k for k in baselines if k not in drafts):
        draft = drafts.get(key)
        base = baselines.get(key)
        changes += compare_exports(base, draft if draft is not None else EMPTY_EXPORT, key)
        summary[key] = {"baseline": base is not None, "sha256_before": (base or {}).get("sha256"),
                        "sha256_after": (draft or {}).get("sha256")}
    changes += file_changes(client_dir, _baseline.load(job_dir), job["agent"])
    counts = {"nodes_changed": count_nodes(changes), "files_changed": count_files(changes)}
    return {"job": job, "agent": agent, "changes": changes, "counts": counts, "workflows": summary,
            "exports": drafts, "baselines": baselines}


def compute(store: Any, job: Any) -> dict[str, Any]:
    """``{"changes", "counts", "workflows"}`` for a job (refused when a draft export is missing)."""
    data = collect(store, job)
    return {"changes": data["changes"], "counts": data["counts"], "workflows": data["workflows"]}


# ---------------------------------------------------------------------------
# Command


def register(sub: Any, common: Any) -> None:
    from .runtime import leaf

    p = leaf(sub, "diff", "What the job changed: draft exports against the baseline, files against the job's start.",
             common)
    p.add_argument("--job", required=True)
    p.set_defaults(handler=_h_diff)


def _h_diff(ctx: Any) -> tuple[Any, int, str]:
    from .jobs import JobStore

    store = JobStore(ctx.client, ctx.flows)
    result = compute(store, store.resolve_id(ctx.args.job))
    counts = result["counts"]
    return result, 0, (f"{len(result['changes'])} change(s): {counts['nodes_changed']} node(s), "
                       f"{counts['files_changed']} file(s).")
