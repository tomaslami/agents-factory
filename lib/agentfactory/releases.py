"""Releases and snapshots of an agent (SPEC sections 5.7, 7.3 and 9.5).

``agents/<agent>/releases.jsonl`` holds one JSON object per line, one line per
release::

    {"n": 1, "at": "...", "job": "...", "kind": "release",
     "workflows": {"main": {"id": "...", "version_id": "...", "sha256": "...", "settings_sha256": "..."}},
     "snapshot": "snapshots/r001", "gate": {...}, "approval": {...}}

``kind`` is ``release``, ``held``, ``record``, ``adopted`` or ``rollback`` (a
rollback also carries ``returns_to``). The snapshot of release ``n`` lives in
``agents/<agent>/snapshots/r<NNN>/``: one export per non-utility workflow as
``<key>.json`` (the export format of SPEC 7.3) and a copy of ``agent.json``.

The **baseline** of a workflow is its snapshot in the agent's last release of
any kind; an agent with no release has an empty baseline.

No command of its own. Reading API: :func:`read`, :func:`last`, :func:`get`,
:func:`next_number`, :func:`snapshot_dir`, :func:`load_snapshot`,
:func:`snapshot_agent`, :func:`baseline_exports`. Writing API (used when a
delivery is recorded): :func:`write_snapshot`, :func:`append_release`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable

from .errors import AFError, UsageError
from .util import atomic_write_bytes, atomic_write_json, posix, read_json, read_jsonl, utc_now_iso

RELEASES_FILE = "releases.jsonl"
SNAPSHOTS_DIR = "snapshots"
AGENT_SNAPSHOT = "agent.json"
KINDS = ("release", "held", "record", "adopted", "rollback")
_KEY = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def releases_path(agent_dir: Path) -> Path:
    return Path(agent_dir) / RELEASES_FILE


def read(agent_dir: Path) -> list[dict[str, Any]]:
    """Every release of the agent, in file order (blank and invalid lines skipped)."""
    return [r for r in read_jsonl(releases_path(agent_dir)) if isinstance(r, dict)]


def _number(release: dict[str, Any]) -> int | None:
    value = release.get("n")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def last(agent_dir: Path, kinds: Iterable[str] | None = None) -> dict[str, Any] | None:
    """The last release (optionally only of the given kinds), or None."""
    wanted = set(kinds) if kinds is not None else None
    for release in reversed(read(agent_dir)):
        if wanted is None or release.get("kind") in wanted:
            return release
    return None


def get(agent_dir: Path, n: int) -> dict[str, Any] | None:
    """Release number ``n``, or None."""
    for release in read(agent_dir):
        if _number(release) == n:
            return release
    return None


def next_number(agent_dir: Path) -> int:
    """The number the next release gets: one more than the highest so far (1 for the first)."""
    numbers = [n for n in (_number(r) for r in read(agent_dir)) if n is not None]
    return max(numbers, default=0) + 1


def snapshot_dir(agent_dir: Path, n: int) -> Path:
    """``agents/<agent>/snapshots/r<NNN>`` (three digits at least)."""
    return Path(agent_dir) / SNAPSHOTS_DIR / f"r{int(n):03d}"


def _release_folder(agent_dir: Path, release: dict[str, Any] | int) -> Path | None:
    """The snapshot folder of a release (its ``snapshot`` field, else ``r<n>``), kept inside the agent folder."""
    agent_dir = Path(agent_dir)
    if isinstance(release, int) and not isinstance(release, bool):
        found = get(agent_dir, release)
        release = found if found is not None else {"n": release}
    if not isinstance(release, dict):
        return None
    relative = release.get("snapshot")
    if isinstance(relative, str) and relative.strip():
        folder = agent_dir / relative.strip()
    elif _number(release) is not None:
        folder = snapshot_dir(agent_dir, release["n"])
    else:
        return None
    try:
        folder.resolve().relative_to(agent_dir.resolve())
    except ValueError:
        return None
    return folder


def _read_object(path: Path) -> dict[str, Any] | None:
    try:
        data = read_json(path)
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def load_snapshot(agent_dir: Path, release: dict[str, Any] | int, key: str) -> dict[str, Any] | None:
    """The export stored for workflow ``key`` in a release's snapshot, or None."""
    folder = _release_folder(agent_dir, release)
    if folder is None or not isinstance(key, str) or not _KEY.match(key):
        return None
    return _read_object(folder / f"{key}.json")


def snapshot_agent(agent_dir: Path, release: dict[str, Any] | int) -> dict[str, Any] | None:
    """The copy of ``agent.json`` stored in a release's snapshot, or None."""
    folder = _release_folder(agent_dir, release)
    return _read_object(folder / AGENT_SNAPSHOT) if folder is not None else None


def snapshot_exports(agent_dir: Path, release: dict[str, Any] | int) -> dict[str, dict[str, Any]]:
    """Every export stored in a release's snapshot, by workflow key."""
    folder = _release_folder(agent_dir, release)
    out: dict[str, dict[str, Any]] = {}
    if folder is None or not folder.is_dir():
        return out
    for path in sorted(folder.glob("*.json")):
        if path.name == AGENT_SNAPSHOT or not _KEY.match(path.stem):
            continue
        data = _read_object(path)
        if data is not None:
            out[path.stem] = data
    return out


def baseline_exports(agent_dir: Path) -> dict[str, dict[str, Any]]:
    """The baseline: the snapshot of the agent's last release of any kind; ``{}`` when there is none."""
    release = last(agent_dir, KINDS)
    if release is None:
        return {}
    return snapshot_exports(agent_dir, release)


# ---------------------------------------------------------------------------
# Writing (delivery)


def write_snapshot(agent_dir: Path, n: int, exports: dict[str, dict[str, Any]], agent_json: dict[str, Any]) -> str:
    """Write ``snapshots/r<NNN>/<key>.json`` for each export and ``agent.json``; returns ``snapshots/r<NNN>``.

    Refused when release ``n`` is already recorded in ``releases.jsonl``: a
    snapshot of a recorded release never changes. Rewriting the folder of a
    release that was never appended (an interrupted delivery) is allowed.
    """
    if not isinstance(n, int) or isinstance(n, bool) or n < 1:
        raise UsageError(f"A release number is a positive whole number, not {n!r}.")
    if get(agent_dir, n) is not None:
        raise AFError(f"Release {n} is already recorded; its snapshot cannot change.",
                      fix="Use releases.next_number() for a new release.")
    if not isinstance(agent_json, dict):
        raise UsageError("The agent.json copy of a snapshot must be an object.")
    for key, export in exports.items():
        if not isinstance(key, str) or not _KEY.match(key):
            raise UsageError(f"Invalid workflow key {key!r} for a snapshot file.")
        if not isinstance(export, dict):
            raise UsageError(f"The export of {key} must be an object.")
    folder = snapshot_dir(agent_dir, n)
    folder.mkdir(parents=True, exist_ok=True)
    for key, export in sorted(exports.items()):
        atomic_write_json(folder / f"{key}.json", export)
    atomic_write_json(folder / AGENT_SNAPSHOT, agent_json)
    return posix(folder.relative_to(Path(agent_dir)))


def append_release(agent_dir: Path, record: dict[str, Any]) -> dict[str, Any]:
    """Append one release line atomically (the whole file is rewritten through a temp file).

    Fills ``n`` (the next number) and ``at`` (now, UTC) when missing, and
    ``snapshot`` when the folder ``snapshots/r<NNN>`` exists. Returns the record
    as written. Refused when ``n`` is already used or ``kind`` is unknown.
    """
    if not isinstance(record, dict):
        raise UsageError("A release record must be an object.")
    out = dict(record)
    if out.get("kind") not in KINDS:
        raise UsageError(f"Unknown release kind {out.get('kind')!r}.", fix="Use one of: " + ", ".join(KINDS) + ".")
    if out.get("n") is None:
        out["n"] = next_number(agent_dir)
    if _number(out) is None or out["n"] < 1:
        raise UsageError(f"A release number is a positive whole number, not {out.get('n')!r}.")
    if get(agent_dir, out["n"]) is not None:
        raise AFError(f"Release {out['n']} is already recorded.", fix="Leave n out to get the next number.")
    if not out.get("at"):
        out["at"] = utc_now_iso()
    if not out.get("snapshot") and snapshot_dir(agent_dir, out["n"]).is_dir():
        out["snapshot"] = posix(snapshot_dir(agent_dir, out["n"]).relative_to(Path(agent_dir)))
    path = releases_path(agent_dir)
    try:
        existing = path.read_bytes()
    except FileNotFoundError:
        existing = b""
    existing = existing.replace(b"\r\n", b"\n")
    if existing and not existing.endswith(b"\n"):
        existing += b"\n"
    line = json.dumps(out, ensure_ascii=False, separators=(",", ":"), default=str) + "\n"
    atomic_write_bytes(path, existing + line.encode("utf-8"))
    return out
