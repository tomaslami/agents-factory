"""Glob matching on names (risk-map node names, SPEC section 5.4).

``*`` matches any run of characters (node names may contain ``/``), ``?`` one
character, ``[abc]`` / ``[!abc]`` a set. Matching is case-sensitive and covers
the whole name.

API: :func:`match`, :func:`match_any`, :func:`first_match`.
"""

from __future__ import annotations

import functools
import re
from typing import Iterable


@functools.lru_cache(maxsize=512)
def compile_glob(pattern: str) -> re.Pattern[str]:
    out: list[str] = []
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char == "*":
            out.append(".*")
        elif char == "?":
            out.append(".")
        elif char == "[":
            start = index + 1
            if pattern[start:start + 1] in ("!", "^"):
                start += 1
            close = pattern.find("]", start + 1 if pattern[start:start + 1] == "]" else start)
            if close == -1:
                out.append(re.escape(char))
            else:
                body = pattern[index + 1:close]
                negate = body[:1] in ("!", "^")
                if negate:
                    body = body[1:]
                out.append("[" + ("^" if negate else "") + body.replace("\\", "\\\\") + "]")
                index = close
        else:
            out.append(re.escape(char))
        index += 1
    return re.compile("".join(out), re.DOTALL)


def match(name: str, pattern: str) -> bool:
    return compile_glob(pattern).fullmatch(name) is not None


def first_match(name: str, patterns: Iterable[str]) -> str | None:
    for pattern in patterns:
        if match(name, pattern):
            return pattern
    return None


def match_any(name: str, patterns: Iterable[str]) -> bool:
    return first_match(name, patterns) is not None
