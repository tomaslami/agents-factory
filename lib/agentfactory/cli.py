"""Command-line dispatcher (SPEC sections 3 and 9.2).

Every command prints exactly one JSON document on stdout and human messages on
stderr. Exit codes: 0 success / yes, 2 a legitimate "no", 1 usage or internal error.

Command groups live in their own modules, listed in :data:`COMMANDS`. Each
module exposes ``register(sub, common)``. Modules are imported lazily; a module
that does not exist yet (later waves) still gets a placeholder command that
answers exit 1 "not available in this build", so adding a module never needs an
edit here.

The two hook commands take a fast path: ``agentfactory hook record|guard``
imports neither argparse nor any command module. A hook module exposes
``main() -> int`` and reads the payload on stdin.
"""

from __future__ import annotations

import importlib
import json
import sys
import traceback
from pathlib import Path
from typing import Any

#: (command, module) for every command of SPEC 9.2, in help order.
COMMANDS: list[tuple[str, str]] = [
    ("workspace", "workspace"),
    ("client", "workspace"),
    ("agent", "agents"),
    ("n8n", "n8n"),
    ("preflight", "preflight"),
    ("context", "context"),
    ("rules", "rules"),
    ("scenarios", "scenarios"),
    ("captures", "captures"),
    ("export", "export"),
    ("diff", "diff"),
    ("lint", "lint"),
    ("risk", "risk"),
    ("prompts", "prompts"),
    ("weight", "weight"),
    ("job", "jobs"),
    ("exam", "exam"),
    ("gate", "gate"),
    ("deliver", "deliver"),
    ("debt", "debt"),
    ("rollback", "rollback"),
    ("scan", "scan"),
    ("checkpoint", "checkpoint"),
    ("queue", "queue"),
    ("dashboard", "board"),
    ("board", "board"),
    ("doctor", "doctor"),
]

#: Module names reserved for later waves (no command of their own, or added later).
RESERVED = ("export", "diff", "risk", "lint", "prompts", "debt", "releases", "evidence", "exam", "gate",
            "deliver", "rollback", "hook_guard")

HOOK_MODULES = {"record": "hook_record", "guard": "hook_guard"}


# ---------------------------------------------------------------------------
# Hook fast path


def _hook(action: str) -> int:
    module_name = HOOK_MODULES.get(action)
    if module_name is None:
        sys.stderr.write("agentfactory: usage: agentfactory hook record|guard\n")
        return 1 if action != "record" else 0
    try:
        module = importlib.import_module(f"agentfactory.{module_name}")
    except ModuleNotFoundError as exc:
        if exc.name != f"agentfactory.{module_name}":
            raise
        return _hook_missing(action)
    return int(module.main())


def _hook_missing(action: str) -> int:
    """A hook whose module is not in this build: the recorder is silent, the guard fails closed in a workspace."""
    if action == "record":
        return 0
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace") or "null")
    except Exception:  # noqa: BLE001
        payload = None
    from .workspace import find_root

    cwd = payload.get("cwd") if isinstance(payload, dict) else None
    if find_root(cwd) is None:
        return 0
    sys.stderr.write("Agents Factory: the guard hook is not available in this build of the plugin, so this "
                     "connector call is blocked inside a workspace. Run `agentfactory doctor` and install a "
                     "complete build.\n")
    return 2


# ---------------------------------------------------------------------------
# Parser


def _parser_class() -> Any:
    import argparse

    from .errors import UsageError

    class Parser(argparse.ArgumentParser):
        """argparse that raises instead of exiting, and keeps stdout for JSON."""

        def error(self, message: str) -> None:  # type: ignore[override]
            where = self.prog.split(" ", 1)[1] + ": " if " " in self.prog else ""
            raise UsageError(f"{where}{message}", fix=f"Run `{self.prog} --help` for usage.")

        def print_help(self, file: Any = None) -> None:
            super().print_help(file or sys.stderr)

        def exit(self, status: int = 0, message: str | None = None) -> None:  # type: ignore[override]
            if message:
                sys.stderr.write(message)
            raise HelpShown()

    return Parser


class HelpShown(Exception):
    pass


def _unavailable(command: str, module: str, error: str | None) -> Any:
    from .errors import AFError

    def handler(ctx: Any) -> Any:
        if error:
            raise AFError(f"`{command}` failed to load: {error}", fix="Run `agentfactory doctor`.", command=command)
        raise AFError(f"`{command}` is not available in this build (lib/agentfactory/{module}.py is missing).",
                      fix="Install a complete build of the plugin; run `agentfactory doctor` to see what is missing.",
                      command=command, available=False)

    return handler


def build_parser() -> Any:
    import argparse

    Parser = _parser_class()
    common = Parser(add_help=False)
    common.add_argument("--workspace", default=argparse.SUPPRESS, help="workspace folder (default: nearest ancestor with agentfactory.json)")
    common.add_argument("--client", default=argparse.SUPPRESS, help="client slug")
    parser = Parser(prog="agentfactory", description="Agents Factory engine. Prints one JSON document on stdout.")
    parser.add_argument("--workspace", default=None, help="workspace folder")
    parser.add_argument("--client", default=None, help="client slug")
    sub = parser.add_subparsers(dest="command", metavar="<command>", parser_class=Parser)
    sub.required = True
    hook = sub.add_parser("hook", help="Hook entry points (read the payload on stdin).")
    hook.add_argument("action", choices=sorted(HOOK_MODULES))
    loaded: dict[str, Any] = {}
    for command, module_name in COMMANDS:
        if module_name in loaded:
            continue
        error = None
        try:
            module = importlib.import_module(f"agentfactory.{module_name}")
            module.register(sub, common)
            loaded[module_name] = module
            continue
        except ModuleNotFoundError as exc:
            if exc.name != f"agentfactory.{module_name}":
                error = f"{type(exc).__name__}: {exc}"
        except Exception as exc:  # noqa: BLE001 - a broken module must not break every command
            error = f"{type(exc).__name__}: {exc}"
        loaded[module_name] = None
        for other, mod in COMMANDS:
            if mod == module_name:
                placeholder = sub.add_parser(other, help=f"(not available in this build: {mod}.py)")
                placeholder.add_argument("rest", nargs=argparse.REMAINDER)
                placeholder.set_defaults(handler=_unavailable(other, mod, error))
    return parser


# ---------------------------------------------------------------------------
# Entry point


def _configure_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass


def _emit(payload: Any) -> None:
    sys.stdout.write(json.dumps(payload, indent=2, ensure_ascii=True, default=str) + "\n")
    sys.stdout.flush()


def main(argv: list[str] | None = None, plugin_root: Path | None = None, cwd: Path | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["hook"]:
        if len(argv) == 2:
            return _hook(argv[1])
        sys.stderr.write("agentfactory: usage: agentfactory hook record|guard\n")
        return 1
    _configure_streams()
    from .errors import AFError
    from .runtime import Ctx

    plugin_root = Path(plugin_root) if plugin_root else Path(__file__).resolve().parents[2]
    message = ""
    ctx = None
    try:
        args = build_parser().parse_args(argv)
        if args.command == "hook":
            return _hook(args.action)
        ctx = Ctx(args, plugin_root, cwd)
        payload, code, message = args.handler(ctx)
    except HelpShown:
        payload, code = {"ok": True, "help": "printed on stderr"}, 0
    except AFError as exc:
        payload, code = exc.payload(), exc.exit_code
        message = exc.message + (f" Fix: {exc.fix}" if exc.fix else "")
    except KeyboardInterrupt:
        payload, code, message = {"ok": False, "error": "interrupted"}, 1, "Interrupted."
    except Exception as exc:  # noqa: BLE001 - internal error: JSON on stdout, traceback on stderr
        traceback.print_exc(file=sys.stderr)
        payload, code = {"ok": False, "error": f"internal error: {type(exc).__name__}: {exc}"}, 1
    _emit(payload)
    if message:
        sys.stderr.write(f"agentfactory: {message}\n")
    if ctx is not None:
        _update_board(ctx, payload, code)
    return code


def _update_board(ctx: Any, payload: Any, code: int) -> None:
    """SPEC 16.7: keep the board current. Best effort: never changes stdout or the exit code."""
    try:
        from . import board
    except Exception as exc:  # noqa: BLE001 - a broken board module must not break any command
        sys.stderr.write(f"agentfactory: board not updated: {type(exc).__name__}: {exc}\n")
        return
    board.after_command(ctx, payload, code)
