"""What a command handler receives, and helpers to declare commands.

A command module exposes ``register(sub, common)``. It declares its parsers with
:func:`group` and :func:`leaf` and sets ``handler=<function>`` on each leaf. A
handler takes a :class:`Ctx` and returns ``(payload, exit_code, message)``:
``payload`` is the JSON document printed on stdout, ``message`` the human line
printed on stderr.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

Result = tuple[Any, int, str]
Handler = Callable[["Ctx"], Result]


def group(sub: Any, name: str, help_text: str, common: Any) -> Any:
    """Declare ``agentfactory <name> <action>``; returns the subparsers of the group."""
    parser = sub.add_parser(name, parents=[common], help=help_text, description=help_text)
    actions = parser.add_subparsers(dest="action", metavar="<action>")
    actions.required = True
    return actions


def leaf(sub: Any, name: str, help_text: str, common: Any) -> Any:
    """Declare one runnable command (top-level or inside a group)."""
    return sub.add_parser(name, parents=[common], help=help_text, description=help_text)


class Ctx:
    """Lazy access to the workspace, client and flow registry for one invocation."""

    def __init__(self, args: Any, plugin_root: Path, cwd: Path | None = None) -> None:
        self.args = args
        self.plugin_root = Path(plugin_root)
        self.cwd = Path(cwd or Path.cwd())
        self.templates_override: Path | None = None
        self._workspace = None
        self._client = None
        self._flows = None

    @property
    def workspace(self):  # -> workspace.Workspace
        if self._workspace is None:
            from .workspace import open_workspace

            self._workspace = open_workspace(getattr(self.args, "workspace", None), self.cwd)
        return self._workspace

    @property
    def client(self):  # -> workspace.Client
        if self._client is None:
            from .workspace import resolve_client

            self._client = resolve_client(self.workspace, getattr(self.args, "client", None), self.cwd)
        return self._client

    @property
    def flows(self):  # -> flows.Flows
        if self._flows is None:
            from .flows import load

            self._flows = load(self.plugin_root)
        return self._flows

    @property
    def templates_root(self) -> Path:
        from .workspace import templates_root

        return templates_root(self.plugin_root, self.templates_override)
