"""Declared prompts and tool descriptions versus their files (SPEC sections 5.7, 8.4, 9.2).

A declared prompt (``ai.prompts[]``) or tool description (``ai.tools[]`` with
``file`` and ``parameter``) *matches* when the value at its JSON Pointer in the
node's ``parameters`` equals the file's content, both normalized: line endings
to LF, trailing whitespace trimmed from every line and from the end.

Commands: ``prompts check --job ID`` (draft exports; exit 2 when anything does
not match) and ``prompts sync --agent A --from-export FILE`` (writes the
declared files from an export; used by ``adopt`` and ``rollback``).

API: :func:`normalize`, :func:`declarations`, :func:`compare`,
:func:`first_difference`, :func:`sync_from_export`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .agents import agent_dir as _agent_dir
from .agents import load_agent, resolve_pointer, workflow_by_key
from .errors import Refused, UsageError
from .util import atomic_write_text, is_within, posix, read_json, read_text

HINT_CHARS = 24


def normalize(text: str) -> str:
    """LF line endings, trailing whitespace trimmed on every line and at the end."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return "\n".join(line.rstrip() for line in lines).rstrip()


def declarations(agent: dict[str, Any]) -> list[dict[str, Any]]:
    """Every declared prompt and tool description that has a file and a pointer.

    Each item: ``{"kind", "name", "workflow", "node", "file", "parameter", "decl"}``.
    """
    ai = agent.get("ai") if isinstance(agent.get("ai"), dict) else {}
    out: list[dict[str, Any]] = []
    for prompt in ai.get("prompts") or []:
        if not isinstance(prompt, dict):
            continue
        file = prompt.get("file") if isinstance(prompt.get("file"), str) else ""
        out.append({"kind": "prompt", "name": Path(file).stem if file else None, "workflow": prompt.get("workflow"),
                    "node": prompt.get("node"), "file": file, "parameter": prompt.get("parameter"), "decl": prompt})
    for tool in ai.get("tools") or []:
        if not isinstance(tool, dict) or not tool.get("file") or not tool.get("parameter"):
            continue
        out.append({"kind": "tool", "name": tool.get("name"), "workflow": tool.get("workflow"),
                    "node": tool.get("node"), "file": tool.get("file"), "parameter": tool.get("parameter"),
                    "decl": tool})
    return out


def _find_node(export: dict[str, Any], name: Any) -> dict[str, Any] | None:
    for node in export.get("nodes") or []:
        if isinstance(node, dict) and node.get("name") == name:
            return node
    return None


def resolve_value(export: dict[str, Any] | None, node_name: Any, parameter: Any) -> tuple[str | None, Any]:
    """``(problem, value)`` of a declared pointer in an export (problem is None when it resolves)."""
    if not isinstance(export, dict):
        return "workflow has no export", None
    node = _find_node(export, node_name)
    if node is None:
        return f"node {node_name!r} is missing from the export", None
    params = node.get("parameters") if isinstance(node.get("parameters"), dict) else {}
    found, value = resolve_pointer(params, parameter)
    if not found:
        return f"pointer {parameter} does not resolve in node {node_name!r}", None
    return None, value


def _file_path(folder: Path, file: str) -> Path | None:
    if not file:
        return None
    path = folder / file
    return path if is_within(path, folder) else None


def first_difference(expected: str, actual: str) -> str:
    """A short hint at the first difference between two normalized texts (never the whole text)."""
    limit = min(len(expected), len(actual))
    index = next((i for i in range(limit) if expected[i] != actual[i]), limit)
    line = expected.count("\n", 0, index) + 1
    column = index - (expected.rfind("\n", 0, index) + 1) + 1

    def snippet(text: str) -> str:
        part = text[index:index + HINT_CHARS]
        if not part:
            return "(end)"
        return json.dumps(part + ("..." if len(text) > index + HINT_CHARS else ""), ensure_ascii=False)

    return f"line {line}, column {column}: file has {snippet(expected)}, export has {snippet(actual)}"


def compare(agent: dict[str, Any], exports: dict[str, dict[str, Any]], agent_dir: Path) -> list[dict[str, Any]]:
    """Compare every declaration with its file.

    ``exports`` is keyed by workflow key. Each item: ``{"kind", "name", "workflow",
    "node", "file", "match", "problem"}``; ``problem`` is ``""`` on a match.
    """
    folder = Path(agent_dir)
    out: list[dict[str, Any]] = []
    for item in declarations(agent):
        result = {k: item[k] for k in ("kind", "name", "workflow", "node", "file")}
        problem, value = resolve_value(exports.get(item["workflow"]), item["node"], item["parameter"])
        if problem == "workflow has no export":
            problem = f"workflow {item['workflow']!r} has no export"
        if problem is None:
            path = _file_path(folder, item["file"])
            if path is None:
                problem = f"file {item['file']!r} is outside the agent folder" if item["file"] else "no file declared"
            elif not path.is_file():
                problem = f"file {item['file']} is missing"
            elif not isinstance(value, str):
                problem = f"value at {item['parameter']} is not text"
            else:
                expected, actual = normalize(read_text(path)), normalize(value)
                if expected != actual:
                    problem = "value differs: " + first_difference(expected, actual)
        result["match"] = problem is None
        result["problem"] = problem or ""
        out.append(result)
    return out


def sync_from_export(client_dir: Path, agent_slug: str, export: dict[str, Any]) -> dict[str, Any]:
    """Write every declared file of the export's workflow from the export's value.

    A leading ``=`` (n8n expression marker) is kept. Files that are not declared
    are never touched. Returns ``{"written", "unchanged", "skipped"}``.
    """
    agent = load_agent(client_dir, agent_slug)
    key = export.get("key")
    workflow = workflow_by_key(agent, key) if isinstance(key, str) else None
    if workflow is None:
        raise Refused(f"The export is of workflow key {key!r}, which agent {agent_slug} does not declare.",
                      fix="Pass an export of one of the agent's workflows (raw/export-<key>-<as>.json or a snapshot).")
    if export.get("workflow_id") and workflow.get("id") and export["workflow_id"] != workflow["id"]:
        raise Refused(f"The export is of workflow {export['workflow_id']}, but {agent_slug}'s key {key!r} is bound "
                      f"to {workflow['id']}.", fix="Pass the export of the bound workflow.")
    folder = _agent_dir(client_dir, agent_slug)
    written: list[dict[str, Any]] = []
    unchanged: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for item in declarations(agent):
        if item["workflow"] != key:
            continue
        entry = {"kind": item["kind"], "name": item["name"], "node": item["node"], "file": item["file"]}
        problem, value = resolve_value(export, item["node"], item["parameter"])
        path = _file_path(folder, item["file"])
        if problem is None and path is None:
            problem = "file is outside the agent folder"
        if problem is None and not isinstance(value, str):
            problem = f"value at {item['parameter']} is not text"
        if problem is not None:
            skipped.append({**entry, "reason": problem})
            continue
        text = value.replace("\r\n", "\n").replace("\r", "\n")
        if not text.endswith("\n"):
            text += "\n"
        if path.is_file() and read_text(path) == text:
            unchanged.append(entry)
            continue
        atomic_write_text(path, text)
        written.append(entry)
    return {"written": written, "unchanged": unchanged, "skipped": skipped}


# ---------------------------------------------------------------------------
# Commands


def register(sub: Any, common: Any) -> None:
    from .runtime import group, leaf

    g = group(sub, "prompts", "Compare declared prompts with their files; write the files from an export.", common)
    p = leaf(g, "check", "Compare every declared prompt and tool description with its file (draft exports).", common)
    p.add_argument("--job", required=True)
    p.set_defaults(handler=_h_check)
    p = leaf(g, "sync", "Write the declared prompt and tool files from an export.", common)
    p.add_argument("--agent", required=True)
    p.add_argument("--from-export", required=True, dest="from_export")
    p.set_defaults(handler=_h_sync)


def load_job_exports(store: Any, job: dict[str, Any], keys: list[str], as_: str = "draft") -> dict[str, dict[str, Any]]:
    """Exports ``raw/export-<key>-<as>.json`` of a job; exit 2 naming the command when one is missing."""
    raw = store.job_dir(job["id"]) / "raw"
    out: dict[str, dict[str, Any]] = {}
    for key in keys:
        path = raw / f"export-{key}-{as_}.json"
        try:
            data = read_json(path)
        except FileNotFoundError as exc:
            take = "draft" if as_ == "live" else as_
            raise Refused(f"No {as_} export of workflow {key!r} for job {job['id']}.",
                          fix=f"Run `agentfactory export take --job {job['id']} --as {take}` first.") from exc
        except json.JSONDecodeError as exc:
            raise Refused(f"raw/export-{key}-{as_}.json of job {job['id']} is not valid JSON.",
                          fix=f"Run `agentfactory export take --job {job['id']} --as {as_}` again.") from exc
        out[key] = data
    return out


def _job_and_agent(ctx: Any) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    from .jobs import JobStore

    store = JobStore(ctx.client, ctx.flows)
    job = store.load(store.resolve_id(ctx.args.job))
    if not job.get("agent"):
        raise Refused(f"Job {job['id']} has no agent.", fix="Attach one with `agentfactory job set <id> --agent <slug>`.")
    agent = load_agent(ctx.client.dir, job["agent"])
    return store, job, agent


def _h_check(ctx: Any) -> tuple[Any, int, str]:
    store, job, agent = _job_and_agent(ctx)
    keys: list[str] = []
    for item in declarations(agent):
        if isinstance(item["workflow"], str) and item["workflow"] not in keys and workflow_by_key(agent, item["workflow"]):
            keys.append(item["workflow"])
    exports = load_job_exports(store, job, keys, "draft")
    items = compare(agent, exports, _agent_dir(ctx.client.dir, job["agent"]))
    bad = [i for i in items if not i["match"]]
    payload = {"ok": not bad, "job": job["id"], "agent": job["agent"], "items": items, "mismatches": len(bad)}
    if bad:
        return payload, 2, f"{len(bad)} declared prompt(s) or tool description(s) do not match their files."
    return payload, 0, f"All {len(items)} declared prompt(s) and tool description(s) match their files."


def _h_sync(ctx: Any) -> tuple[Any, int, str]:
    path = Path(ctx.args.from_export)
    if not path.is_absolute():
        path = ctx.cwd / path
    try:
        export = read_json(path)
    except FileNotFoundError as exc:
        raise UsageError(f"Export file not found: {posix(path)}") from exc
    except json.JSONDecodeError as exc:
        raise UsageError(f"Export file is not valid JSON: {posix(path)}") from exc
    if not isinstance(export, dict):
        raise UsageError("An export file must hold a JSON object.")
    result = sync_from_export(ctx.client.dir, ctx.args.agent, export)
    payload = {"ok": not result["skipped"], "agent": ctx.args.agent, "workflow": export.get("key"), **result}
    message = (f"Wrote {len(result['written'])} file(s), {len(result['unchanged'])} unchanged, "
               f"{len(result['skipped'])} skipped.")
    return payload, 2 if result["skipped"] else 0, message
