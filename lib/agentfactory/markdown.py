"""Markdown helpers: comments, ``##`` sections, placeholders, list and checklist items.

HTML comments (``<!-- ... -->``, single- or multi-line) are guidance, never
content: every helper here that judges content strips them first.
"""

from __future__ import annotations

import re

PLACEHOLDER = "_TODO_"

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_CHECK = re.compile(r"^\s*[-*+]\s+\[([ xX])\]\s*(.*)$")


def strip_comments(text: str) -> str:
    """Remove HTML comments, keeping line numbers (newlines inside a comment are kept)."""
    return _COMMENT.sub(lambda m: "\n" * m.group(0).count("\n"), text.replace("\r\n", "\n"))


def section_spans(body: str) -> list[tuple[str, int, list[str]]]:
    """Level-2 sections as ``(heading, first_line_index, lines)``, comments stripped.

    ``first_line_index`` is the 0-based index (in ``body``) of the first line under
    the heading. A section runs until the next level-1 or level-2 heading; deeper
    headings belong to it. Headings inside fenced code are ignored.
    """
    out: list[tuple[str, int, list[str]]] = []
    current: tuple[str, int, list[str]] | None = None
    in_fence = False
    for index, line in enumerate(strip_comments(body).split("\n")):
        if _FENCE.match(line):
            in_fence = not in_fence
        match = None if in_fence else _HEADING.match(line)
        if match and len(match.group(1)) <= 2:
            if current is not None:
                out.append(current)
            current = (match.group(2).strip(), index + 1, []) if len(match.group(1)) == 2 else None
            continue
        if current is not None:
            current[2].append(line)
    if current is not None:
        out.append(current)
    return out


def sections(body: str) -> dict[str, str]:
    """Map each ``##`` heading to its text (comments stripped). Repeated headings are joined."""
    result: dict[str, str] = {}
    for heading, _, lines in section_spans(body):
        text = "\n".join(lines)
        result[heading] = (result[heading] + "\n" + text) if heading in result else text
    return result


def headings(body: str) -> list[str]:
    return [heading for heading, _, _ in section_spans(body)]


def meaningful(text: str) -> bool:
    """True when ``text`` has content other than comments, ``_TODO_``, headings and blanks."""
    stripped = strip_comments(text).replace(PLACEHOLDER, "")
    for line in stripped.split("\n"):
        candidate = line.strip()
        if candidate and not _HEADING.match(candidate):
            return True
    return False


def first_paragraph(text: str) -> str:
    """The first paragraph of real content as one line, or ``""``."""
    stripped = strip_comments(text).replace(PLACEHOLDER, "")
    lines: list[str] = []
    for line in stripped.split("\n"):
        candidate = line.strip()
        if not candidate or _HEADING.match(candidate):
            if lines:
                break
            continue
        lines.append(candidate)
    return " ".join(lines)


def checklist(text: str) -> list[dict[str, object]]:
    """Checklist items ``- [ ]`` / ``- [x]`` (comments stripped) as ``{line, checked, text}``."""
    items: list[dict[str, object]] = []
    for number, line in enumerate(strip_comments(text).split("\n"), start=1):
        match = _CHECK.match(line)
        if match:
            items.append({"line": number, "checked": match.group(1) in "xX", "text": match.group(2).strip()})
    return items


def unchecked_count(text: str) -> int:
    return sum(1 for item in checklist(text) if not item["checked"])
