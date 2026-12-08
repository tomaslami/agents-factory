"""``agentfactory hook record``: the recorder hook (SPEC sections 14 and 14.1).

Reads the PostToolUse payload on stdin and writes one capture per call. Rules:

* It **always exits 0** and prints nothing: a failure to record must never
  disturb the call.
* When there is no workspace above the payload's ``cwd`` it exits at once,
  before reading anything else.
* When the workspace has bound connectors, a tool whose prefix is not one of
  them is ignored. Tools outside the recorded list are ignored.
* A failed tool call is recorded with ``ok: false``.
* Captures past retention are deleted at most once a day.

Imported by the fast path in ``cli.py``: no argparse, nothing heavy.

API: :func:`record(payload_text, now=None) -> int`, :func:`main() -> int`.
"""

from __future__ import annotations

import datetime as _dt
import json
import sys
from typing import Any


def record(payload_text: str, now: _dt.datetime | None = None) -> int:
    """Handle one hook payload. Returns the exit code (always 0)."""
    try:
        _record(payload_text, now)
    except Exception:  # noqa: BLE001 - the recorder must never disturb the call
        pass
    return 0


def _record(payload_text: str, now: _dt.datetime | None) -> None:
    payload = json.loads(payload_text) if payload_text and payload_text.strip() else None
    if not isinstance(payload, dict):
        return
    from .workspace import find_root

    root = find_root(payload.get("cwd"))
    if root is None:
        return
    from . import captures
    from .workspace import Workspace

    prefix, tool = captures.split_tool_name(str(payload.get("tool_name") or ""))
    if tool not in captures.RECORDED_TOOLS:
        return
    ws = Workspace(root)
    bound = ws.bound_prefixes()
    if bound and prefix not in bound:
        return
    instance = ws.instance_for_prefix(prefix) if prefix else None
    from .util import utc_now

    moment = now or utc_now()
    capture = captures.build_capture(
        tool, payload.get("tool_input"), payload.get("tool_response"), at=moment,
        connector_prefix=prefix, instance=instance, imported=False,
        session_id=_str(payload.get("session_id")), agent_type=_str(payload.get("agent_type")),
        tool_use_id=_str(payload.get("tool_use_id")),
    )
    captures.write_capture(ws, capture, moment)
    try:
        captures.maybe_prune(ws, moment)
    except Exception:  # noqa: BLE001
        pass


def _str(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def main() -> int:
    try:
        data = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return 0
    return record(data)
