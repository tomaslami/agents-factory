"""Reader and writer for the restricted frontmatter subset (SPEC section 3).

Supported: flat ``key: value`` pairs; quoted (``"..."`` or ``'...'``) or bare
strings; integers; booleans; dates (``YYYY-MM-DD``); inline lists ``[a, b]``;
``null``, ``~`` or nothing for no value. ``#`` starts a comment line, or a
trailing comment after a bare value when preceded by a space.

Refused with :class:`FrontmatterError`: indentation (nesting), block lists,
inline mappings, nested lists, multi-line values (``|`` / ``>``), duplicate keys.

The block opens with ``---`` on the first line and closes with the next ``---``.

API: :func:`parse`, :func:`parse_block`, :func:`parse_value`, :func:`dump`,
:func:`format_value`, :func:`update`, :func:`read_file`.
"""

from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path
from typing import Any

_KEY_LINE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*)[ \t]*:(.*)$")
_INT = re.compile(r"^[-+]?\d+$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_NULLS = {"", "null", "Null", "NULL", "~"}


class FrontmatterError(ValueError):
    """The frontmatter block is malformed or uses unsupported syntax."""

    def __init__(self, message: str, line: int | None = None) -> None:
        self.line = line
        self.reason = message
        super().__init__(f"line {line}: {message}" if line is not None else message)


def _lines(text: str) -> list[str]:
    return text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _bounds(lines: list[str]) -> int | None:
    """Index of the closing ``---`` line, or None when the text has no frontmatter."""
    if not lines or lines[0].strip() != "---":
        return None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return index
    raise FrontmatterError("frontmatter opened with '---' but never closed", line=1)


def parse(text: str) -> tuple[dict[str, Any] | None, str]:
    """Split ``text`` into ``(meta, body)``. ``meta`` is None when there is no block."""
    lines = _lines(text)
    close = _bounds(lines)
    if close is None:
        return None, "\n".join(lines)
    return parse_block(lines[1:close], first_line=2), "\n".join(lines[close + 1:])


def read_file(path: Path) -> tuple[dict[str, Any] | None, str]:
    """Read a Markdown file and parse it (see :func:`parse`)."""
    from .util import read_text

    return parse(read_text(path))


def body_offset(text: str) -> int:
    """1-based line number of the first body line (1 when there is no frontmatter)."""
    lines = _lines(text)
    close = _bounds(lines)
    return 1 if close is None else close + 2


def parse_block(lines: list[str], first_line: int = 1) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    for offset, raw in enumerate(lines):
        number = first_line + offset
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if raw[0] in " \t":
            raise FrontmatterError("indented lines (nested values) are not supported", line=number)
        if raw.startswith("-"):
            raise FrontmatterError("block lists are not supported; write an inline list like [a, b]", line=number)
        match = _KEY_LINE.match(raw)
        if not match:
            raise FrontmatterError(f"expected 'key: value', got {raw.strip()!r}", line=number)
        key = match.group(1)
        if key in meta:
            raise FrontmatterError(f"duplicate key {key!r}", line=number)
        meta[key] = parse_value(match.group(2), number)
    return meta


# ---------------------------------------------------------------------------
# Values


def _read_quoted(text: str, line: int | None) -> tuple[str, str]:
    """Read the quoted string at the start of ``text``; return (value, rest)."""
    quote = text[0]
    out: list[str] = []
    index = 1
    while index < len(text):
        char = text[index]
        if quote == "'":
            if char == "'":
                if text[index + 1:index + 2] == "'":
                    out.append("'")
                    index += 2
                    continue
                return "".join(out), text[index + 1:]
            out.append(char)
        else:
            if char == "\\" and index + 1 < len(text):
                nxt = text[index + 1]
                out.append({"n": "\n", "t": "\t", '"': '"', "\\": "\\"}.get(nxt, "\\" + nxt))
                index += 2
                continue
            if char == '"':
                return "".join(out), text[index + 1:]
            out.append(char)
        index += 1
    raise FrontmatterError("unterminated quoted string", line=line)


def _scalar(text: str, line: int | None) -> Any:
    if text in _NULLS:
        return None
    lowered = text.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    if _INT.match(text):
        return int(text)
    if _DATE.match(text):
        try:
            return _dt.date.fromisoformat(text)
        except ValueError as exc:
            raise FrontmatterError(f"invalid date {text!r}", line=line) from exc
    return text


def _after_value(rest: str, line: int | None) -> None:
    rest = rest.strip()
    if rest and not rest.startswith("#"):
        raise FrontmatterError(f"unexpected text after value: {rest!r}", line=line)


def _strip_comment(text: str) -> str:
    match = re.search(r"\s#", text)
    return text[:match.start()].rstrip() if match else text


def _list_end(text: str, line: int | None) -> int:
    quote: str | None = None
    index = 1
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\" and quote == '"':
                index += 2
                continue
            if char == quote:
                quote = None
        elif char in "\"'":
            quote = char
        elif char == "[":
            raise FrontmatterError("nested lists are not supported", line=line)
        elif char == "]":
            return index
        index += 1
    raise FrontmatterError("inline list is not closed with ']'", line=line)


def _split_items(inner: str, line: int | None) -> list[str]:
    items: list[str] = []
    current: list[str] = []
    quote: str | None = None
    index = 0
    while index < len(inner):
        char = inner[index]
        if quote:
            current.append(char)
            if char == "\\" and quote == '"' and index + 1 < len(inner):
                current.append(inner[index + 1])
                index += 2
                continue
            if char == quote:
                quote = None
        elif char in "\"'" and not "".join(current).strip():
            quote = char
            current.append(char)
        elif char == ",":
            items.append("".join(current))
            current = []
        elif char in "{}":
            raise FrontmatterError("inline mappings are not supported", line=line)
        else:
            current.append(char)
        index += 1
    if quote:
        raise FrontmatterError("unterminated quoted string in list", line=line)
    items.append("".join(current))
    if items and not items[-1].strip():
        items.pop()
    for item in items:
        if not item.strip():
            raise FrontmatterError("empty item in list", line=line)
    return items


def _item(text: str, line: int | None) -> Any:
    value = text.strip()
    if value[0] in "\"'":
        parsed, rest = _read_quoted(value, line)
        if rest.strip():
            raise FrontmatterError(f"unexpected text after quoted item: {rest.strip()!r}", line=line)
        return parsed
    return _scalar(value, line)


def parse_value(raw: str, line: int | None = None) -> Any:
    """Parse the text after ``key:``."""
    text = raw.strip()
    if text.startswith("#") or text in _NULLS:
        return None
    first = text[0]
    if first in "|>":
        raise FrontmatterError("multi-line values are not supported", line=line)
    if first == "{":
        raise FrontmatterError("nested mappings are not supported", line=line)
    if first in "\"'":
        value, rest = _read_quoted(text, line)
        _after_value(rest, line)
        return value
    if first == "[":
        close = _list_end(text, line)
        _after_value(text[close + 1:], line)
        return [_item(item, line) for item in _split_items(text[1:close], line)]
    return _scalar(_strip_comment(text), line)


# ---------------------------------------------------------------------------
# Writing

_BARE = re.compile(r"^[A-Za-z0-9_./@()+-][^#\[\]{}\"'\n]*$")


def _needs_quotes(value: str, in_list: bool) -> bool:
    if not value or value != value.strip() or not _BARE.match(value):
        return True
    if ": " in value or value.endswith(":") or " #" in value or (in_list and "," in value):
        return True
    try:
        return not isinstance(_scalar(value, None), str)
    except FrontmatterError:
        return True


def format_value(value: Any, in_list: bool = False) -> str:
    """Render one value in the restricted subset."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, _dt.date):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        if in_list:
            raise ValueError("nested lists are not supported")
        return "[" + ", ".join(format_value(item, in_list=True) for item in value) + "]"
    text = str(value)
    if _needs_quotes(text, in_list):
        escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t")
        return f'"{escaped}"'
    return text


def dump(meta: dict[str, Any]) -> str:
    """A complete frontmatter block, both ``---`` lines included."""
    return "\n".join(["---"] + [f"{k}: {format_value(v)}" for k, v in meta.items()] + ["---"]) + "\n"


def update(text: str, updates: dict[str, Any]) -> str:
    """Return ``text`` with the given keys set; other lines are kept byte for byte.

    Existing keys are rewritten in place, new keys appended at the end of the
    block. Raises :class:`FrontmatterError` when there is no (valid) block.
    """
    lines = _lines(text)
    close = _bounds(lines)
    if close is None:
        raise FrontmatterError("the file has no frontmatter block")
    parse_block(lines[1:close], first_line=2)
    pending = dict(updates)
    for index in range(1, close):
        match = _KEY_LINE.match(lines[index])
        if match and match.group(1) in pending:
            key = match.group(1)
            lines[index] = f"{key}: {format_value(pending.pop(key))}"
    lines[close:close] = [f"{k}: {format_value(v)}" for k, v in pending.items()]
    result = "\n".join(lines)
    return result if result.endswith("\n") else result + "\n"
