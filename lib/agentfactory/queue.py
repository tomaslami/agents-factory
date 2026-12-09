"""The client's request queue ``queue.md`` (SPEC section 3).

One request per line: ``- [ ] [bugfix] The agent quotes prices it should not``.
The ``[type]`` tag is optional; ``- [x]`` means taken. Lines that are not
checklist items (the header and its prose) are kept as they are.

API: :func:`parse`, :func:`add`, :func:`list_items`, :func:`next_item`.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .errors import Refused, UsageError
from .markdown import strip_comments
from .util import atomic_write_text, read_text

ITEM = re.compile(r"^(\s*[-*]\s+\[)([ xX])(\]\s+)(?:\[([a-z0-9-]+)\]\s+)?(.*?)\s*$")
HEADER = "# Queue\n\n"


def parse(text: str, types: list[str] | None = None) -> list[dict[str, Any]]:
    items = []
    cleaned = strip_comments(text).split("\n")
    for number, line in enumerate(cleaned, start=1):
        match = ITEM.match(line)
        if not match or not match.group(5):
            continue
        tag = match.group(4)
        text_part = match.group(5)
        if tag and types is not None and tag not in types:
            text_part = f"[{tag}] {text_part}"
            tag = None
        items.append({"line": number, "taken": match.group(2) in "xX", "type": tag, "text": text_part})
    return items


def _read(path: Path) -> str:
    return read_text(path) if path.is_file() else HEADER


def add(path: Path, text: str, work_type: str | None, types: list[str]) -> dict[str, Any]:
    text = " ".join((text or "").split())
    if not text:
        raise UsageError("The request text is empty.")
    if work_type and work_type not in types:
        raise UsageError(f"Unknown work type {work_type!r}.", fix="Use one of: " + ", ".join(types) + ".")
    content = _read(path)
    if not content.endswith("\n"):
        content += "\n"
    line = f"- [ ] [{work_type}] {text}" if work_type else f"- [ ] {text}"
    atomic_write_text(path, content + line + "\n")
    return {"ok": True, "item": {"taken": False, "type": work_type, "text": text}}


def list_items(path: Path, types: list[str]) -> dict[str, Any]:
    items = parse(_read(path), types)
    return {"open": [i for i in items if not i["taken"]], "taken": [i for i in items if i["taken"]]}


def next_item(path: Path, types: list[str], take: bool = True, line: int | None = None) -> dict[str, Any]:
    """The first open request (or the open one at ``line``, as ``queue list`` shows it); marked taken unless
    ``take`` is false. The owner chooses the order, so ``line`` picks any open request."""
    content = _read(path)
    items = [i for i in parse(content, types) if not i["taken"]]
    if not items:
        raise Refused("The queue has no open request.")
    if line is not None:
        chosen = [i for i in items if i["line"] == line]
        if not chosen:
            raise Refused(f"There is no open request at line {line} of the queue.",
                          fix="Read `agentfactory queue list`: each open request shows its line.")
        items = chosen
    item = items[0]
    if take:
        lines = content.split("\n")
        index = item["line"] - 1
        lines[index] = ITEM.sub(lambda m: m.group(1) + "x" + m.group(3) + (f"[{m.group(4)}] " if m.group(4) else "") + m.group(5),
                                lines[index], count=1)
        atomic_write_text(path, "\n".join(lines))
        item = {**item, "taken": True}
    return {"item": item, "taken": take}


def register(sub: Any, common: Any) -> None:
    from .runtime import group, leaf

    g = group(sub, "queue", "The client's request queue (queue.md).", common)
    p = leaf(g, "add", "Add a request.", common)
    p.add_argument("text")
    p.add_argument("--type", dest="work_type")
    p.set_defaults(handler=lambda c: (add(c.client.queue_path, c.args.text, c.args.work_type, c.flows.types), 0,
                                      "Request added to the queue."))
    p = leaf(g, "list", "List requests.", common)
    p.set_defaults(handler=lambda c: (list_items(c.client.queue_path, c.flows.types), 0, ""))
    p = leaf(g, "next", "Take the next open request (mark it taken).", common)
    p.add_argument("--peek", action="store_true", help="only look; do not mark it taken")
    p.add_argument("--line", type=int, help="take the open request at this line of `queue list`, not the first")
    p.set_defaults(handler=_h_next)


def _h_next(ctx: Any) -> tuple[Any, int, str]:
    result = next_item(ctx.client.queue_path, ctx.flows.types, take=not ctx.args.peek, line=ctx.args.line)
    return result, 0, f"Next request: {result['item']['text']}"
