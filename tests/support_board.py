"""Helpers for the board tests: read board files, snapshot a board, a stub plugin with a page."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import support  # noqa: F401  (puts lib/ on sys.path)

from agentfactory import board

STUB_PAGE = "<!DOCTYPE html><title>stub</title>\n"


def board_dir(ws_root: Path) -> Path:
    return Path(ws_root) / ".agentfactory" / "board"


def load(path: Path) -> list[Any]:
    """The arguments of one board file (asserts it is a well-formed call)."""
    text = Path(path).read_text(encoding="ascii").strip()
    name = text[:text.index("(")]
    args = board.read_call(path, name)
    assert args is not None, f"{path} is not a board call"
    return args


def payload(path: Path) -> dict[str, Any]:
    return load(path)[-1]


def token(ws_root: Path) -> str | None:
    args = board.read_call(board_dir(ws_root) / "version.js", "__af_version")
    return args[0] if args else None


def files(ws_root: Path) -> list[str]:
    root = board_dir(ws_root)
    if not root.is_dir():
        return []
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and p.suffix == ".js")


def snapshot(ws_root: Path) -> dict[str, Any]:
    """Every data file but ``version.js``, decoded, with ``generated_at`` removed."""
    root = board_dir(ws_root)
    out: dict[str, Any] = {}
    for rel in files(ws_root):
        if rel == "version.js":
            continue
        args = load(root / rel)
        for arg in args:
            if isinstance(arg, dict):
                arg.pop("generated_at", None)
        out[rel] = args
    return out


def all_text(ws_root: Path) -> str:
    """Every board file's raw text, plus the decoded JSON (so escaped characters are searched too)."""
    root = board_dir(ws_root)
    parts = []
    for rel in files(ws_root):
        raw = (root / rel).read_text(encoding="ascii")
        parts.append(raw)
        parts.append(json.dumps(load(root / rel), ensure_ascii=False))
    return "\n".join(parts)


def stub_plugin(base: Path, page: bool = True) -> Path:
    """A plugin root with only ``dashboard/index.html`` (flows fall back; templates come from the env var)."""
    root = Path(base) / "plugin"
    (root / "dashboard").mkdir(parents=True, exist_ok=True)
    if page:
        (root / "dashboard" / "index.html").write_text(STUB_PAGE, encoding="utf-8")
    return root
