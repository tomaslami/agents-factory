"""Exceptions that map to CLI exit codes (SPEC section 3).

* ``AFError`` and ``UsageError`` -> exit 1 (usage or internal error).
* ``Refused`` -> exit 2 (a legitimate "no": a refused transition, a failed check).

Every error carries a plain message and, when possible, a ``fix`` that tells the
caller what to do next. Extra keyword arguments end up in the JSON payload.
"""

from __future__ import annotations

from typing import Any


class AFError(Exception):
    """An error that stops the command. Exit code 1."""

    exit_code = 1

    def __init__(self, message: str, fix: str | None = None, **details: Any) -> None:
        super().__init__(message)
        self.message = message
        self.fix = fix
        self.details = details

    def payload(self) -> dict[str, Any]:
        body: dict[str, Any] = {"ok": False, "error": self.message}
        if self.fix:
            body["fix"] = self.fix
        body.update(self.details)
        return body


class UsageError(AFError):
    """The command line or its arguments are wrong. Exit code 1."""


class Refused(AFError):
    """A legitimate refusal: understood, but not allowed now. Exit code 2."""

    exit_code = 2

    def payload(self) -> dict[str, Any]:
        body: dict[str, Any] = {"ok": False, "refused": True, "reason": self.message}
        if self.fix:
            body["fix"] = self.fix
        body.update(self.details)
        return body
