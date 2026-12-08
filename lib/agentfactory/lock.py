"""Lock files: exclusive-create files holding PID and start time (SPEC sections 8.2 and 8.6).

Two staleness rules, chosen per lock:

* ``stale_pid=True`` (gate lock, job locks): a lock whose PID is dead, or whose
  PID now belongs to a process started after the lock was taken, is stale.
* ``max_age=<seconds>`` (exam lock, 60 minutes): a lock older than that is
  stale. The exam lock outlives the process that took it (``exam begin`` takes
  it, ``exam end`` releases it), so its PID says nothing; only its age counts.

A stale lock is taken over. Takeover is guarded by a second exclusive file so
two waiters cannot both remove the same stale lock.

API: :class:`FileLock` (context manager), :func:`read_lock`, :func:`remove_lock`,
:func:`lock_is_stale`.
"""

from __future__ import annotations

import json
import os
import socket
import time
import uuid
from pathlib import Path
from typing import Any

from .errors import Refused
from .proc import pid_alive, process_start_time
from .util import utc_now_iso

CORRUPT_GRACE_SECONDS = 30.0
GUARD_STALE_SECONDS = 30.0
GATE_LOCK = "gate.lock"
EXAM_LOCK = "exam.lock"
EXAM_LOCK_MAX_AGE = 60 * 60


class LockHeld(Refused):
    """The lock is held by someone else and is not stale."""


def read_lock(path: Path) -> tuple[dict[str, Any] | None, bytes | None, float | None]:
    """``(holder, raw bytes, mtime)``; all None when the file does not exist."""
    try:
        raw = Path(path).read_bytes()
        mtime = Path(path).stat().st_mtime
    except (FileNotFoundError, PermissionError, NotADirectoryError):
        return None, None, None
    try:
        data = json.loads(raw.decode("utf-8"))
        return (data if isinstance(data, dict) else None), raw, mtime
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None, raw, mtime


def lock_is_stale(holder: dict[str, Any] | None, mtime: float | None, stale_pid: bool = True,
                  max_age: float | None = None, now: float | None = None) -> bool:
    """Apply the staleness rules to a lock's content."""
    if mtime is None:
        return False
    now = time.time() if now is None else now
    if holder is None:
        return (now - mtime) > CORRUPT_GRACE_SECONDS
    if max_age is not None:
        started = holder.get("started_epoch")
        age_from = started if isinstance(started, (int, float)) else mtime
        if now - age_from > max_age:
            return True
    if stale_pid:
        pid = holder.get("pid")
        if not isinstance(pid, int) or not pid_alive(pid):
            return True
        started = holder.get("started_epoch")
        created = process_start_time(pid)
        if isinstance(started, (int, float)) and created is not None and created > started + 2:
            return True
    return False


def remove_lock(path: Path, token: str | None = None) -> bool:
    """Delete a lock file (only when its token matches, if one is given). True if removed."""
    holder, _, _ = read_lock(path)
    if holder is None and not Path(path).exists():
        return False
    if token is not None and (holder or {}).get("token") != token:
        return False
    deadline = time.monotonic() + 2.0
    while True:
        try:
            Path(path).unlink()
            return True
        except FileNotFoundError:
            return False
        except PermissionError:
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.01)
        except OSError:
            return False


class FileLock:
    """An exclusive lock file. Use as a context manager, or call acquire/release."""

    def __init__(self, path: Path, label: str = "lock", wait_seconds: float = 0.0,
                 stale_pid: bool = True, max_age: float | None = None,
                 info: dict[str, Any] | None = None, poll_seconds: float = 0.1) -> None:
        self.path = Path(path)
        self.label = label
        self.wait_seconds = max(0.0, float(wait_seconds))
        self.stale_pid = stale_pid
        self.max_age = max_age
        self.info = dict(info or {})
        self.poll_seconds = poll_seconds
        self.token = uuid.uuid4().hex
        self.held = False
        self.took_over: dict[str, Any] | None = None

    def acquire(self) -> "FileLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + self.wait_seconds
        while True:
            if self._try_create():
                self.held = True
                return self
            holder, raw, mtime = read_lock(self.path)
            if lock_is_stale(holder, mtime, self.stale_pid, self.max_age):
                self._take_over(raw)
                continue
            if time.monotonic() >= deadline:
                who = holder or {}
                raise LockHeld(
                    f"The {self.label} is held (PID {who.get('pid', 'unknown')}, since {who.get('started_at', 'unknown')}).",
                    fix=f"Wait for it to finish and retry. If nothing is running, delete {self.path.as_posix()}.",
                    lock=self.path.as_posix(), holder=holder,
                )
            time.sleep(self.poll_seconds)

    def release(self) -> None:
        if self.held:
            self.held = False
            remove_lock(self.path, self.token)

    def __enter__(self) -> "FileLock":
        return self.acquire()

    def __exit__(self, *exc: Any) -> None:
        self.release()

    def _content(self) -> bytes:
        body = {"pid": os.getpid(), "token": self.token, "started_at": utc_now_iso(),
                "started_epoch": time.time(), "host": socket.gethostname(), **self.info}
        return json.dumps(body).encode("utf-8")

    def _try_create(self) -> bool:
        try:
            fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except (FileExistsError, PermissionError):
            return False
        try:
            os.write(fd, self._content())
        finally:
            os.close(fd)
        return True

    def _take_over(self, seen_raw: bytes | None) -> None:
        guard = self.path.with_name(self.path.name + ".takeover")
        try:
            fd = os.open(str(guard), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except (FileExistsError, PermissionError):
            try:
                if time.time() - guard.stat().st_mtime > GUARD_STALE_SECONDS:
                    guard.unlink()
            except OSError:
                pass
            time.sleep(self.poll_seconds)
            return
        try:
            os.write(fd, str(os.getpid()).encode("ascii"))
            os.close(fd)
            holder, raw, mtime = read_lock(self.path)
            if raw is not None and raw == seen_raw and lock_is_stale(holder, mtime, self.stale_pid, self.max_age):
                try:
                    self.path.unlink()
                    self.took_over = holder or {"corrupt": True}
                except OSError:
                    pass
        finally:
            try:
                guard.unlink()
            except OSError:
                pass
