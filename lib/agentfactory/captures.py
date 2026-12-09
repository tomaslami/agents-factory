"""The capture store (SPEC section 7.2).

A capture is one connector response saved by the recorder hook (or imported):
``.agentfactory/captures/<YYYYMMDD>/<HHMMSSmmm>-<tool>-<key>.json``. File names
sort in time order (UTC, milliseconds); a same-millisecond clash gets a ``~N``
suffix. Captures are scrubbed when written: every ``resumeToken`` key is removed
at any depth, and for ``get_workflow_execution`` ``data.executionData`` is
reduced to ``runtimeData.source`` and ``runtimeData.triggerNode``.

This module is imported by the hook fast path: no argparse at import time.

API for other modules:

* Writing: :func:`parse_response`, :func:`scrub`, :func:`build_capture`,
  :func:`write_capture`, :func:`import_capture`.
* Reading: :func:`iter_captures` (newest first, filters by tool / key / time),
  :func:`newest`, :func:`captures_since`, :func:`by_agent_type`,
  :func:`find_by_input`, :func:`input_equals`, :func:`is_fresh`, :class:`CaptureRef`.
* Reading fields: :func:`response_workflow`, :func:`workflow_id_of`,
  :func:`draft_version_of`, :func:`active_version_of`, :func:`execution_id_of`,
  :func:`workflow_exists_in`.
* Call classes (SPEC 9.3): :func:`call_classes`, :func:`changes_draft`,
  :func:`changes_settings`.
* Retention: :func:`prune`, :func:`maybe_prune`.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
from pathlib import Path
from typing import Any, Callable, Iterator

from .errors import Refused, UsageError
from .util import atomic_write_bytes, canonical_json, iso, parse_iso, posix, read_json, read_text, utc_now

CAPTURE_VERSION = 1
FRESH_MINUTES = 15
RAW_LIMIT = 2 * 1024 * 1024
PRUNE_MARKER = ".last-prune"

#: Tools recorded by the PostToolUse hook (SPEC section 14).
RECORDED_TOOLS = (
    "search_workflows", "list_credentials", "get_workflow_details", "get_workflow_version",
    "get_workflow_history", "get_workflow_execution", "search_workflow_executions",
    "create_workflow_from_code", "update_workflow", "restore_workflow_version", "test_workflow",
    "execute_workflow", "publish_workflow", "unpublish_workflow", "archive_workflow",
)

DRAFT_CHANGING = ("create_workflow_from_code", "update_workflow", "restore_workflow_version")
PRODUCTION_CHANGING = ("publish_workflow", "unpublish_workflow", "archive_workflow")
READ_PREFIXES = ("search_", "get_", "list_", "validate_")
READ_TOOLS = ("explore_node_resources", "prepare_workflow_pin_data")

_NAME = re.compile(r"^(\d{9})-([A-Za-z0-9_]+)-(.+?)(?:~(\d+))?\.json$")
_DAY = re.compile(r"^\d{8}$")
_RESUME_RAW = re.compile(r'("resumeToken"\s*:\s*)"(?:[^"\\]|\\.)*"')


# ---------------------------------------------------------------------------
# Tool names


def split_tool_name(name: str) -> tuple[str | None, str]:
    """``mcp__srv__get_x`` -> (``mcp__srv__``, ``get_x``): the prefix ends at the second ``__``."""
    if isinstance(name, str) and name.startswith("mcp__"):
        cut = name.find("__", 5)
        if cut != -1:
            return name[:cut + 2], name[cut + 2:]
    return None, name


def sanitize_key(value: Any) -> str:
    if value is None or value == "":
        return "x"
    key = re.sub(r"[^A-Za-z0-9_-]", "_", str(value))[:64].strip("_")
    return key or "x"


def key_for_input(tool_input: Any) -> str:
    if isinstance(tool_input, dict):
        for field in ("workflowId", "executionId"):
            if tool_input.get(field) not in (None, ""):
                return sanitize_key(tool_input[field])
    return "x"


# ---------------------------------------------------------------------------
# Parsing every response shape (SPEC 7.2)


def _try_json(text: str) -> Any:
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError, ValueError):
        return _NOPE


class _Nope:
    pass


_NOPE = _Nope()


def _blocks_text(blocks: list[Any]) -> str | None:
    """Join the ``text`` parts of MCP content blocks; None when ``blocks`` is not a block list."""
    if not blocks or not all(isinstance(b, dict) and "type" in b for b in blocks):
        return None
    parts = [b.get("text") for b in blocks if b.get("type") == "text" and isinstance(b.get("text"), str)]
    return "".join(parts) if parts else None


def _from_text(text: str, depth: int) -> Any:
    value = _try_json(text)
    if value is _NOPE:
        stripped = text.strip()
        value = _try_json(stripped) if stripped != text else _NOPE
    if value is _NOPE:
        return _NOPE
    return _shape(value, depth + 1)


def _shape(value: Any, depth: int = 0) -> Any:
    if depth > 4:
        return value
    if isinstance(value, str):
        return _from_text(value, depth)
    if isinstance(value, list):
        text = _blocks_text(value)
        if text is not None:
            return _from_text(text, depth)
        return value
    if isinstance(value, dict):
        structured = value.get("structuredContent")
        if isinstance(structured, (dict, list)):
            return structured
        content = value.get("content")
        if isinstance(content, list) and set(value) <= {"content", "isError", "is_error", "_meta", "meta"}:
            text = _blocks_text(content)
            if text is not None:
                return _from_text(text, depth)
        if isinstance(content, str) and set(value) <= {"content", "isError", "is_error", "_meta", "meta"}:
            return _from_text(content, depth)
        return value
    return _NOPE


def _error_flag(raw: Any) -> bool:
    if isinstance(raw, dict):
        return raw.get("isError") is True or raw.get("is_error") is True
    return False


def _raw_text(raw: Any) -> str:
    if isinstance(raw, str):
        text = raw
    else:
        try:
            text = json.dumps(raw, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            text = str(raw)
    return text


def parse_response(raw: Any) -> tuple[Any, bool]:
    """``(parsed, ok)``. ``parsed`` is None when no shape parses.

    Accepted: a JSON object; a JSON string; a list of content blocks whose
    ``text`` parts join into JSON; an object carrying ``structuredContent`` or
    ``content``. ``ok`` is False when nothing parses, when the envelope says
    ``isError``, or when the result says ``success: false`` or is only an error.
    """
    if raw is None:
        return None, False
    value = _shape(raw)
    if isinstance(value, _Nope) or not isinstance(value, (dict, list)):
        return None, False
    ok = not _error_flag(raw)
    if isinstance(value, dict):
        if value.get("success") is False or value.get("isError") is True:
            ok = False
        elif "error" in value and not ({"workflow", "data", "execution", "versions", "nodes"} & set(value)):
            ok = False
    return value, ok


def _drop_resume_tokens(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _drop_resume_tokens(v) for k, v in value.items() if k != "resumeToken"}
    if isinstance(value, list):
        return [_drop_resume_tokens(v) for v in value]
    return value


def scrub(tool: str, value: Any) -> Any:
    """Remove ``resumeToken`` everywhere; reduce execution data of ``get_workflow_execution``."""
    value = _drop_resume_tokens(value)
    if tool == "get_workflow_execution" and isinstance(value, dict):
        data = value.get("data")
        if isinstance(data, dict) and "executionData" in data:
            runtime = ((data.get("executionData") or {}).get("runtimeData") or {}) if isinstance(data.get("executionData"), dict) else {}
            reduced = {}
            if isinstance(runtime, dict):
                reduced = {k: runtime[k] for k in ("source", "triggerNode") if k in runtime}
            data["executionData"] = {"runtimeData": reduced}
    return value


def scrub_raw(text: str) -> str:
    return _RESUME_RAW.sub(r'\1"[removed]"', text)


def build_capture(tool: str, tool_input: Any, raw_response: Any, *, at: _dt.datetime | None = None,
                  connector_prefix: str | None = None, instance: str | None = None, imported: bool = False,
                  session_id: str | None = None, agent_type: str | None = None,
                  tool_use_id: str | None = None) -> dict[str, Any]:
    """The capture document for one call (scrubbed)."""
    at = at or utc_now()
    parsed, ok = parse_response(raw_response)
    response_raw = None
    if parsed is None:
        response_raw = scrub_raw(_raw_text(raw_response))[:RAW_LIMIT] if raw_response is not None else None
    return {
        "v": CAPTURE_VERSION, "at": iso(at), "tool": tool, "connector_prefix": connector_prefix,
        "instance": instance, "input": scrub(tool, tool_input if tool_input is not None else {}),
        "ok": bool(ok), "response": scrub(tool, parsed) if parsed is not None else None,
        "response_raw": response_raw, "imported": bool(imported), "session_id": session_id,
        "agent_type": agent_type, "tool_use_id": tool_use_id,
    }


def capture_dir(ws: Any) -> Path:
    return Path(ws.captures_dir) if hasattr(ws, "captures_dir") else Path(ws) / ".agentfactory" / "captures"


def write_capture(ws: Any, capture: dict[str, Any], at: _dt.datetime | None = None) -> Path:
    """Write ``capture`` under the workspace's capture folder; returns the file path."""
    at = (at or parse_iso(capture.get("at")) or utc_now()).astimezone(_dt.timezone.utc)
    folder = capture_dir(ws) / at.strftime("%Y%m%d")
    folder.mkdir(parents=True, exist_ok=True)
    stamp = at.strftime("%H%M%S") + f"{at.microsecond // 1000:03d}"
    base = f"{stamp}-{capture.get('tool') or 'unknown'}-{key_for_input(capture.get('input'))}"
    data = json.dumps(capture, ensure_ascii=False, indent=1).encode("utf-8") + b"\n"
    for attempt in range(1000):
        name = f"{base}.json" if attempt == 0 else f"{base}~{attempt + 1}.json"
        path = folder / name
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            continue
        os.close(fd)
        atomic_write_bytes(path, data)
        return path
    raise OSError("could not allocate a capture file name")


# ---------------------------------------------------------------------------
# Reading


class CaptureRef:
    """One capture file: time, tool and key from its name; content loaded on demand."""

    __slots__ = ("path", "at", "tool", "key", "seq", "_data", "_root")

    def __init__(self, path: Path, at: _dt.datetime, tool: str, key: str, seq: int, root: Path) -> None:
        self.path = path
        self.at = at
        self.tool = tool
        self.key = key
        self.seq = seq
        self._root = root
        self._data: dict[str, Any] | None = None

    @property
    def data(self) -> dict[str, Any]:
        if self._data is None:
            try:
                loaded = read_json(self.path)
            except (OSError, json.JSONDecodeError):
                loaded = {}
            self._data = loaded if isinstance(loaded, dict) else {}
        return self._data

    @property
    def rel(self) -> str:
        """Path relative to the workspace root (``.agentfactory/captures/...``)."""
        try:
            return posix(self.path.relative_to(self._root))
        except ValueError:
            return posix(self.path)

    @property
    def input(self) -> dict[str, Any]:
        value = self.data.get("input")
        return value if isinstance(value, dict) else {}

    @property
    def response(self) -> Any:
        return self.data.get("response")

    @property
    def ok(self) -> bool:
        return self.data.get("ok") is True

    def summary(self) -> dict[str, Any]:
        data = self.data
        return {"path": self.rel, "at": data.get("at") or iso(self.at), "tool": self.tool, "key": self.key,
                "ok": data.get("ok"), "imported": data.get("imported"), "instance": data.get("instance"),
                "agent_type": data.get("agent_type")}

    def sort_key(self) -> tuple[Any, ...]:
        return (self.at, self.seq)


def _parse_name(day: str, name: str) -> tuple[_dt.datetime, str, str, int] | None:
    match = _NAME.match(name)
    if not match or not _DAY.match(day):
        return None
    stamp = match.group(1)
    try:
        at = _dt.datetime(int(day[:4]), int(day[4:6]), int(day[6:8]), int(stamp[:2]), int(stamp[2:4]),
                          int(stamp[4:6]), int(stamp[6:9]) * 1000, tzinfo=_dt.timezone.utc)
    except ValueError:
        return None
    return at, match.group(2), match.group(3), int(match.group(4) or 1)


def iter_captures(ws: Any, tool: str | None = None, key: str | None = None,
                  since: _dt.datetime | str | None = None, until: _dt.datetime | str | None = None,
                  newest_first: bool = True) -> Iterator[CaptureRef]:
    """Captures filtered by tool, key and time (``since`` exclusive, ``until`` inclusive)."""
    folder = capture_dir(ws)
    root = Path(ws.root) if hasattr(ws, "root") else Path(ws)
    if not folder.is_dir():
        return
    since_dt = parse_iso(since) if since is not None else None
    until_dt = parse_iso(until) if until is not None else None
    key_s = sanitize_key(key) if key is not None else None
    days = sorted((d for d in os.listdir(folder) if _DAY.match(d)), reverse=newest_first)
    for day in days:
        if since_dt and day < since_dt.strftime("%Y%m%d"):
            if newest_first:
                break
            continue
        if until_dt and day > until_dt.strftime("%Y%m%d"):
            continue
        refs = []
        try:
            names = os.listdir(folder / day)
        except OSError:
            continue
        for name in names:
            parsed = _parse_name(day, name)
            if parsed is None:
                continue
            at, ctool, ckey, seq = parsed
            if tool and ctool != tool:
                continue
            if key_s is not None and ckey != key_s:
                continue
            if since_dt and at <= since_dt:
                continue
            if until_dt and at > until_dt:
                continue
            refs.append(CaptureRef(folder / day / name, at, ctool, ckey, seq, root))
        refs.sort(key=CaptureRef.sort_key, reverse=newest_first)
        yield from refs


def newest(ws: Any, tool: str | None = None, key: str | None = None,
           where: Callable[[CaptureRef], bool] | None = None,
           since: _dt.datetime | str | None = None) -> CaptureRef | None:
    """The newest capture matching the filters (``where`` gets each candidate)."""
    for ref in iter_captures(ws, tool=tool, key=key, since=since):
        if where is None or where(ref):
            return ref
    return None


def captures_since(ws: Any, moment: _dt.datetime | str, tool: str | None = None) -> list[CaptureRef]:
    """Captures strictly newer than ``moment``, oldest first."""
    return list(iter_captures(ws, tool=tool, since=moment, newest_first=False))


def by_agent_type(ws: Any, agent_type: str | None, since: _dt.datetime | str | None = None) -> list[CaptureRef]:
    """Captures made by one role agent (``agent_type`` as the hook reported it), oldest first."""
    return [ref for ref in iter_captures(ws, since=since, newest_first=False)
            if ref.data.get("agent_type") == agent_type]


def input_equals(a: Any, b: Any) -> bool:
    """Deep equality of two tool inputs (canonical JSON)."""
    return canonical_json(a) == canonical_json(b)


def input_contains(actual: Any, subset: dict[str, Any]) -> bool:
    """True when every key of ``subset`` is in ``actual`` with an equal value."""
    if not isinstance(actual, dict):
        return False
    return all(k in actual and canonical_json(actual[k]) == canonical_json(v) for k, v in subset.items())


def find_by_input(ws: Any, tool: str, tool_input: dict[str, Any], exact: bool = True,
                  since: _dt.datetime | str | None = None) -> CaptureRef | None:
    """Newest capture of ``tool`` whose input equals (or, with ``exact=False``, contains) ``tool_input``.

    The file name narrows the search only when it is certain: for an exact match the stored input is
    ``tool_input``, so its key is the one computed here; for a partial one the stored input may carry a
    ``workflowId`` the partial input lacks (the recorder names a capture after it first), so only a partial
    input that names the workflow is narrowed.
    """
    key = key_for_input(tool_input)
    narrow = key != "x" and (exact or tool_input.get("workflowId") not in (None, ""))
    match = input_equals if exact else input_contains
    return newest(ws, tool=tool, key=key if narrow else None, since=since,
                  where=lambda ref: match(ref.input, tool_input))


def is_fresh(ref: CaptureRef | dict[str, Any], now: _dt.datetime | None = None,
             minutes: int = FRESH_MINUTES) -> bool:
    """A capture is fresh when it is at most 15 minutes old."""
    at = ref.at if isinstance(ref, CaptureRef) else parse_iso(ref.get("at"))
    if at is None:
        return False
    now = now or utc_now()
    return (now - at) <= _dt.timedelta(minutes=minutes)


# ---------------------------------------------------------------------------
# Fields


def _data(ref: CaptureRef | dict[str, Any]) -> dict[str, Any]:
    return ref.data if isinstance(ref, CaptureRef) else ref


def response_workflow(ref: CaptureRef | dict[str, Any]) -> dict[str, Any] | None:
    """The ``workflow`` object of a ``get_workflow_details``-like response."""
    response = _data(ref).get("response")
    if isinstance(response, dict):
        workflow = response.get("workflow")
        if isinstance(workflow, dict):
            return workflow
    return None


def workflow_id_of(ref: CaptureRef | dict[str, Any]) -> str | None:
    """The workflow a call concerns: input ``workflowId``, else the response's id."""
    data = _data(ref)
    value = (data.get("input") or {}).get("workflowId") if isinstance(data.get("input"), dict) else None
    if value:
        return str(value)
    workflow = response_workflow(data)
    if workflow and workflow.get("id"):
        return str(workflow["id"])
    response = data.get("response")
    if isinstance(response, dict) and response.get("workflowId"):
        return str(response["workflowId"])
    return None


def draft_version_of(ref: CaptureRef | dict[str, Any]) -> str | None:
    """The draft ``versionId`` a capture shows, when it shows one.

    ``get_workflow_details`` (either level) carries it in ``workflow.versionId``.
    For draft-changing calls, whose responses were not observed, the same field
    is read when present, else a top-level ``versionId``. ``get_workflow_version``
    never counts: its ``versionId`` is the version asked for, not the draft.
    """
    data = _data(ref)
    tool = data.get("tool")
    if tool == "get_workflow_version":
        return None
    workflow = response_workflow(data)
    if workflow and workflow.get("versionId"):
        return str(workflow["versionId"])
    if tool in DRAFT_CHANGING:
        response = data.get("response")
        if isinstance(response, dict) and response.get("versionId"):
            return str(response["versionId"])
    return None


def active_version_of(ref: CaptureRef | dict[str, Any]) -> tuple[bool, str | None]:
    """``(shown, activeVersionId)`` from a ``get_workflow_details`` response."""
    workflow = response_workflow(ref)
    if workflow is None or "activeVersionId" not in workflow:
        return False, None
    value = workflow.get("activeVersionId")
    return True, (str(value) if value else None)


def execution_id_of(ref: CaptureRef | dict[str, Any]) -> str | None:
    """Execution id: input ``executionId``, else response ``execution.id`` / ``executionId`` / ``id``."""
    data = _data(ref)
    value = (data.get("input") or {}).get("executionId") if isinstance(data.get("input"), dict) else None
    if value:
        return str(value)
    response = data.get("response")
    if isinstance(response, dict):
        execution = response.get("execution")
        if isinstance(execution, dict) and execution.get("id") is not None:
            return str(execution["id"])
        for field in ("executionId", "id"):
            if response.get(field) is not None and not isinstance(response.get(field), (dict, list)):
                return str(response[field])
    return None


def workflow_exists_in(ref: CaptureRef | dict[str, Any], workflow_id: str) -> bool:
    """True when a successful capture shows that ``workflow_id`` exists."""
    data = _data(ref)
    if data.get("ok") is not True:
        return False
    response = data.get("response")
    tool = data.get("tool")
    if tool == "search_workflows" and isinstance(response, dict):
        return any(isinstance(w, dict) and str(w.get("id")) == str(workflow_id) for w in response.get("data") or [])
    if tool == "get_workflow_details":
        workflow = response_workflow(data)
        return bool(workflow) and str(workflow.get("id")) == str(workflow_id)
    if tool == "get_workflow_version" and isinstance(response, dict):
        return str(response.get("workflowId")) == str(workflow_id)
    if tool == "create_workflow_from_code":
        workflow = response_workflow(data)
        if workflow and str(workflow.get("id")) == str(workflow_id):
            return True
        return isinstance(response, dict) and str(response.get("id") or response.get("workflowId")) == str(workflow_id)
    return False


# ---------------------------------------------------------------------------
# Call classes (SPEC 9.3)


def _operations(tool_input: Any) -> list[dict[str, Any]]:
    ops = tool_input.get("operations") if isinstance(tool_input, dict) else None
    return [op for op in ops if isinstance(op, dict)] if isinstance(ops, list) else []


def changes_settings(tool: str, tool_input: Any) -> bool:
    return tool == "update_workflow" and any(op.get("type") == "setWorkflowSettings" for op in _operations(tool_input))


def changes_draft(tool: str, tool_input: Any) -> bool:
    if tool in ("create_workflow_from_code", "restore_workflow_version"):
        return True
    if tool == "update_workflow":
        ops = _operations(tool_input)
        return not ops or any(op.get("type") != "setWorkflowSettings" for op in ops)
    return False


def call_classes(tool: str, tool_input: Any = None) -> set[str]:
    """Classes of one call: read, run, draft-changing, settings-changing, production-changing."""
    classes: set[str] = set()
    mode = (tool_input or {}).get("executionMode") if isinstance(tool_input, dict) else None
    if tool == "test_workflow" or (tool == "execute_workflow" and mode == "manual"):
        classes.add("run")
    if tool in PRODUCTION_CHANGING or (tool == "execute_workflow" and mode == "production"):
        classes.add("production-changing")
    if tool == "execute_workflow" and mode not in ("manual", "production"):
        classes.add("production-changing")
    if changes_draft(tool, tool_input):
        classes.add("draft-changing")
    if changes_settings(tool, tool_input):
        classes.add("settings-changing")
    if not classes and (tool.startswith(READ_PREFIXES) or tool in READ_TOOLS):
        classes.add("read")
    return classes


# ---------------------------------------------------------------------------
# Retention


def prune(ws: Any, now: _dt.datetime | None = None, retention_days: int | None = None) -> dict[str, Any]:
    """Delete captures older than ``captures.retention_days``; empty day folders go too."""
    folder = capture_dir(ws)
    now = now or utc_now()
    days = retention_days if retention_days is not None else getattr(ws, "retention_days", 14)
    cutoff = now - _dt.timedelta(days=days)
    removed = 0
    if folder.is_dir():
        for day in sorted(os.listdir(folder)):
            if not _DAY.match(day):
                continue
            day_dir = folder / day
            for name in os.listdir(day_dir):
                parsed = _parse_name(day, name)
                if parsed and parsed[0] < cutoff:
                    try:
                        (day_dir / name).unlink()
                        removed += 1
                    except OSError:
                        pass
            try:
                if not os.listdir(day_dir):
                    day_dir.rmdir()
            except OSError:
                pass
    return {"removed": removed, "retention_days": days, "cutoff": iso(cutoff)}


def maybe_prune(ws: Any, now: _dt.datetime | None = None) -> bool:
    """Prune at most once a UTC day (a marker file remembers the last day). True if it ran."""
    now = now or utc_now()
    marker = capture_dir(ws) / PRUNE_MARKER
    stamp = now.strftime("%Y%m%d")
    try:
        if marker.is_file() and read_text(marker).strip() == stamp:
            return False
    except OSError:
        pass
    prune(ws, now)
    marker.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(marker, (stamp + "\n").encode("ascii"))
    return True


def count_older_than_retention(ws: Any, now: _dt.datetime | None = None) -> int:
    now = now or utc_now()
    cutoff = now - _dt.timedelta(days=getattr(ws, "retention_days", 14))
    return sum(1 for ref in iter_captures(ws, until=cutoff))


# ---------------------------------------------------------------------------
# Import


def _content_matches(tool: str, tool_input: dict[str, Any], response: Any) -> tuple[bool, str]:
    if tool in ("get_workflow_details", "get_workflow_version") and tool_input.get("workflowId"):
        if tool == "get_workflow_details":
            workflow = response.get("workflow") if isinstance(response, dict) else None
            found = workflow.get("id") if isinstance(workflow, dict) else None
        else:
            found = response.get("workflowId") if isinstance(response, dict) else None
        if str(found) != str(tool_input["workflowId"]):
            return False, f"the file holds workflow {found!r}, not {tool_input['workflowId']!r}"
        if tool == "get_workflow_version" and tool_input.get("versionId") and isinstance(response, dict):
            if str(response.get("versionId")) != str(tool_input["versionId"]):
                return False, f"the file holds version {response.get('versionId')!r}, not {tool_input['versionId']!r}"
    if tool == "get_workflow_execution" and tool_input.get("executionId"):
        execution = response.get("execution") if isinstance(response, dict) else None
        found = execution.get("id") if isinstance(execution, dict) else None
        if str(found) != str(tool_input["executionId"]):
            return False, f"the file holds execution {found!r}, not {tool_input['executionId']!r}"
    return True, ""


def import_capture(ws: Any, tool: str, tool_input: Any, file: Path, instance: str | None = None,
                   now: _dt.datetime | None = None) -> dict[str, Any]:
    """``captures import``: build a capture from a saved tool result; ``imported: true``."""
    prefix, short = split_tool_name(tool)
    tool = short
    if tool not in RECORDED_TOOLS:
        raise UsageError(f"{tool!r} is not a recorded connector tool.", fix="Use one of: " + ", ".join(RECORDED_TOOLS))
    if isinstance(tool_input, str):
        try:
            tool_input = json.loads(tool_input)
        except json.JSONDecodeError as exc:
            raise UsageError(f"--input is not valid JSON ({exc.msg}).") from exc
    if not isinstance(tool_input, dict):
        raise UsageError("--input must be a JSON object (the tool's input).")
    path = Path(file)
    if not path.is_file():
        raise UsageError(f"File not found: {posix(path)}.")
    raw = read_text(path)
    parsed, ok = parse_response(raw)
    if parsed is None:
        raise Refused("The file does not hold a JSON tool result in any accepted shape.",
                      fix="Pass the file Claude Code saved for that tool result.")
    matches, why = _content_matches(tool, tool_input, parsed)
    if not matches:
        raise Refused(f"The file does not match the claimed input: {why}.",
                      fix="Check --input; import the file that belongs to that call.")
    instances = ws.instances() if hasattr(ws, "instances") else {}
    if instance is None:
        if prefix and hasattr(ws, "instance_for_prefix"):
            instance = ws.instance_for_prefix(prefix)
        elif len(instances) == 1:
            instance = next(iter(instances))
        elif instances:
            raise UsageError("Several n8n instances are bound; say which one with --instance.",
                             instances=sorted(instances))
    elif instances and instance not in instances:
        raise UsageError(f"No instance {instance!r} is bound.", instances=sorted(instances))
    entry = instances.get(instance) if instance else None
    capture = build_capture(tool, tool_input, parsed, at=now, imported=True, instance=instance,
                            connector_prefix=prefix or (entry or {}).get("connector_prefix"))
    capture["ok"] = bool(ok)
    written = write_capture(ws, capture, now)
    return {"ok": True, "capture": posix(written.relative_to(ws.root)) if hasattr(ws, "root") else posix(written),
            "tool": tool, "imported": True, "response_ok": bool(ok)}


# ---------------------------------------------------------------------------
# Commands


def register(sub: Any, common: Any) -> None:
    from .runtime import group, leaf

    g = group(sub, "captures", "Connector responses saved by the recorder.", common)
    p = leaf(g, "list", "List captures, newest first.", common)
    p.add_argument("--tool")
    p.add_argument("--key")
    p.add_argument("--limit", type=int, default=100)
    p.set_defaults(handler=_h_list)
    p = leaf(g, "import", "Build a capture from a tool result Claude Code saved to a file.", common)
    p.add_argument("--tool", required=True)
    p.add_argument("--input", required=True, help="the tool input as JSON")
    p.add_argument("--file", required=True)
    p.add_argument("--instance")
    p.set_defaults(handler=_h_import)
    p = leaf(g, "prune", "Delete captures older than captures.retention_days.", common)
    p.set_defaults(handler=_h_prune)


def _h_list(ctx: Any) -> tuple[Any, int, str]:
    ws = ctx.workspace
    tool = split_tool_name(ctx.args.tool)[1] if ctx.args.tool else None
    limit = max(1, ctx.args.limit)
    items = []
    total = 0
    for ref in iter_captures(ws, tool=tool, key=ctx.args.key):
        total += 1
        if len(items) < limit:
            items.append(ref.summary())
    return {"captures": items, "shown": len(items), "total": total}, 0, ""


def _h_import(ctx: Any) -> tuple[Any, int, str]:
    result = import_capture(ctx.workspace, ctx.args.tool, ctx.args.input, Path(ctx.args.file), ctx.args.instance)
    return result, 0, f"Imported {result['capture']}."


def _h_prune(ctx: Any) -> tuple[Any, int, str]:
    result = prune(ctx.workspace)
    return result, 0, f"Removed {result['removed']} capture(s) older than {result['retention_days']} days."
