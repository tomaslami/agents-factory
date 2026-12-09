"""Shared helpers: UTC time, atomic writes, JSON I/O, hashes, slugs, paths.

Kept free of heavy imports: the hook fast path imports this module.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import time
import unicodedata
import uuid
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Time


def utc_now() -> _dt.datetime:
    """Current UTC time (aware), with microseconds."""
    return _dt.datetime.now(_dt.timezone.utc)


def iso(moment: _dt.datetime) -> str:
    """``YYYY-MM-DDTHH:MM:SS.mmmZ`` in UTC, always with milliseconds (SPEC section 3).

    Captures are named to the millisecond, and a boundary such as ``gate.at`` is
    compared with them, so every time the engine writes keeps the same precision.
    """
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_dt.timezone.utc)
    moment = moment.astimezone(_dt.timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S") + f".{moment.microsecond // 1000:03d}Z"


def utc_now_iso() -> str:
    return iso(utc_now())


def parse_iso(text: Any) -> _dt.datetime | None:
    """Parse an ISO-8601 timestamp (``Z`` or offset, optional fraction). None if invalid."""
    if isinstance(text, _dt.datetime):
        return text if text.tzinfo else text.replace(tzinfo=_dt.timezone.utc)
    if not isinstance(text, str) or not text.strip():
        return None
    value = text.strip()
    if value.endswith("Z") or value.endswith("z"):
        value = value[:-1] + "+00:00"
    try:
        moment = _dt.datetime.fromisoformat(value)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_dt.timezone.utc)
    return moment


def today() -> _dt.date:
    """Today's local date (used for ``last_reviewed`` and staleness)."""
    return _dt.date.today()


def parse_date(value: Any) -> _dt.date | None:
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    if isinstance(value, str):
        try:
            return _dt.date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


# ---------------------------------------------------------------------------
# Files


def read_text(path: Path) -> str:
    """Read UTF-8 text (BOM dropped, invalid bytes replaced, newlines normalized to LF)."""
    with open(path, "r", encoding="utf-8-sig", errors="replace", newline=None) as handle:
        return handle.read()


def read_json(path: Path) -> Any:
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write to a temp file next to ``path``, then replace ``path`` (retried briefly on Windows)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    with open(tmp, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    attempts = 40
    for attempt in range(attempts):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == attempts - 1:
                try:
                    tmp.unlink()
                except OSError:
                    pass
                raise
            time.sleep(0.02 * (attempt + 1))


def atomic_write_text(path: Path, text: str) -> None:
    """Atomic UTF-8 write with LF line endings."""
    atomic_write_bytes(path, text.replace("\r\n", "\n").encode("utf-8"))


def dumps(obj: Any) -> str:
    """Pretty JSON for files people may read (2-space indent, trailing newline)."""
    return json.dumps(obj, indent=2, ensure_ascii=False, default=_json_default) + "\n"


def _json_default(value: Any) -> Any:
    if isinstance(value, (_dt.date, _dt.datetime)):
        return value.isoformat()
    if isinstance(value, Path):
        return posix(value)
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    raise TypeError(f"not JSON serializable: {type(value).__name__}")


def atomic_write_json(path: Path, obj: Any) -> None:
    atomic_write_text(path, dumps(obj))


def append_jsonl(path: Path, obj: Any) -> None:
    """Append one compact JSON line. One ``write`` call per line, LF only."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=_json_default) + "\n"
    with open(path, "ab") as handle:
        handle.write(line.encode("utf-8"))


def read_jsonl(path: Path) -> list[Any]:
    """Read a JSON-lines file; blank and invalid lines are skipped."""
    out: list[Any] = []
    try:
        text = read_text(path)
    except FileNotFoundError:
        return out
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def is_nonempty_file(path: Path) -> bool:
    """True when ``path`` is a file with at least one non-whitespace character."""
    try:
        return Path(path).is_file() and bool(read_text(path).strip())
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Hashes (SPEC section 3)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalize_newlines(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def file_hash(path: Path) -> str:
    """SHA-256 of a file's bytes after normalizing line endings to LF."""
    with open(path, "rb") as handle:
        return sha256_bytes(normalize_newlines(handle.read()))


def canonical_json(value: Any) -> str:
    """Canonical JSON: sorted keys, no insignificant whitespace (UTF-8 when encoded)."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=_json_default)


def content_hash(value: Any) -> str:
    """SHA-256 of the canonical JSON of ``value``."""
    return sha256_bytes(canonical_json(value).encode("utf-8"))


# ---------------------------------------------------------------------------
# Strings and paths

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


#: Connecting words (Spanish and English) a cut must not leave hanging at the end of a slug.
CONNECTORS = frozenset({
    "a", "al", "con", "de", "del", "el", "en", "la", "las", "lo", "los", "o", "para", "por", "sin", "su", "sus",
    "u", "un", "una", "unas", "unos", "y", "and", "at", "for", "in", "of", "on", "or", "the", "to", "with"})


def slugify(text: str, max_length: int = 40, fallback: str = "item") -> str:
    """ASCII, lowercase, dash-separated slug. Never empty.

    A slug that is cut at ``max_length`` is cut at a word boundary and does not end in a connecting word
    ("de", "la", "the"…): ``revisar-las-pruebas-de-regresion``, not ``revisar-las-pruebas-de-regresion-del``.
    """
    normalized = unicodedata.normalize("NFKD", text or "")
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")
    if len(slug) > max_length:
        cut = slug[:max_length]
        if "-" in cut and slug[max_length] != "-":
            cut = cut.rsplit("-", 1)[0]
        words = cut.strip("-").split("-")
        while len(words) > 1 and words[-1] in CONNECTORS:
            words.pop()
        slug = "-".join(words)
    return slug or fallback


def posix(path: Any) -> str:
    """A path as a string with forward slashes."""
    return str(path).replace("\\", "/")


def rel(path: Path, base: Path) -> str:
    """``path`` relative to ``base`` with forward slashes (absolute if outside)."""
    try:
        return posix(Path(path).resolve().relative_to(Path(base).resolve()))
    except ValueError:
        return posix(path)


def is_within(path: Path, base: Path) -> bool:
    try:
        Path(path).resolve().relative_to(Path(base).resolve())
        return True
    except ValueError:
        return False


def walk_files(root: Path, skip_dirs: tuple[str, ...] = ()) -> list[Path]:
    """Every file under ``root`` (sorted), skipping directories whose relative posix path is in ``skip_dirs``."""
    root = Path(root)
    out: list[Path] = []
    if not root.is_dir():
        return out
    for current, dirs, files in os.walk(root):
        here = Path(current)
        relative = posix(here.relative_to(root)) if here != root else ""
        keep = []
        for name in sorted(dirs):
            child = f"{relative}/{name}" if relative else name
            if child in skip_dirs or name == "__pycache__":
                continue
            keep.append(name)
        dirs[:] = keep
        for name in sorted(files):
            out.append(here / name)
    return sorted(out, key=lambda p: posix(p.relative_to(root)))
