"""A small graph over one export (SPEC sections 7.3 and 8.4). No command.

Nodes are keyed by name. Connections are kept exactly as n8n stores them: by
source node name, then by connection type (``main``, ``ai_tool``, ``ai_memory``,
``ai_languageModel``, ...), then by output index, each output a list of targets
``{"node", "type", "index"}``. For ``ai_*`` connections n8n stores the sub-node
(tool, model, memory) as the source and the agent node as the target.

API: :meth:`Graph.from_export`, :meth:`Graph.node`, :meth:`Graph.names`,
:meth:`Graph.incoming`, :meth:`Graph.outgoing`, :meth:`Graph.edges`,
:meth:`Graph.main_output_count`, :meth:`Graph.entries`, :meth:`Graph.reachable`,
:meth:`Graph.dominates`, :meth:`Graph.attached`, :meth:`Graph.is_sticky`,
:meth:`Graph.is_disabled`, :meth:`Graph.is_trigger_like`.
"""

from __future__ import annotations

from collections import deque
from typing import Any, Iterable

STICKY_TYPE = "n8n-nodes-base.stickyNote"


class Graph:
    def __init__(self, nodes: list[dict[str, Any]], connections: dict[str, Any]) -> None:
        self._nodes: dict[str, dict[str, Any]] = {}
        self._order: list[str] = []
        for node in nodes or []:
            if isinstance(node, dict) and isinstance(node.get("name"), str) and node["name"] not in self._nodes:
                self._nodes[node["name"]] = node
                self._order.append(node["name"])
        # (source, kind) -> list of outputs, each a list of (target, target_input_index)
        self._out: dict[tuple[str, str], list[list[tuple[str, int]]]] = {}
        # (target, kind) -> list of (source, output_index)
        self._in: dict[tuple[str, str], list[tuple[str, int]]] = {}
        for source, by_kind in (connections or {}).items():
            if not isinstance(by_kind, dict):
                continue
            for kind, outputs in by_kind.items():
                if not isinstance(outputs, list):
                    continue
                parsed: list[list[tuple[str, int]]] = []
                for index, targets in enumerate(outputs):
                    row: list[tuple[str, int]] = []
                    for target in targets or []:
                        if not isinstance(target, dict) or not isinstance(target.get("node"), str):
                            continue
                        tin = target.get("index") if isinstance(target.get("index"), int) else 0
                        row.append((target["node"], tin))
                        self._in.setdefault((target["node"], kind), []).append((source, index))
                    parsed.append(row)
                self._out[(source, kind)] = parsed

    @classmethod
    def from_export(cls, export: dict[str, Any]) -> "Graph":
        export = export or {}
        nodes = export.get("nodes") if isinstance(export.get("nodes"), list) else []
        connections = export.get("connections") if isinstance(export.get("connections"), dict) else {}
        return cls(nodes, connections)

    # -- nodes ---------------------------------------------------------------

    def node(self, name: str) -> dict[str, Any] | None:
        return self._nodes.get(name)

    def names(self) -> list[str]:
        return list(self._order)

    def nodes(self) -> list[dict[str, Any]]:
        return [self._nodes[n] for n in self._order]

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and name in self._nodes

    def type_of(self, name: str) -> str:
        node = self._nodes.get(name) or {}
        return node.get("type") if isinstance(node.get("type"), str) else ""

    def is_sticky(self, name: str) -> bool:
        return self.type_of(name) == STICKY_TYPE

    def is_disabled(self, name: str) -> bool:
        return bool((self._nodes.get(name) or {}).get("disabled") is True)

    def is_trigger_like(self, name: str) -> bool:
        """A node type that starts runs: a trigger, a webhook, or a node carrying a ``webhookId``."""
        lowered = self.type_of(name).lower()
        node = self._nodes.get(name) or {}
        return "trigger" in lowered or "webhook" in lowered or bool(node.get("webhookId"))

    # -- connections ---------------------------------------------------------

    def outgoing(self, name: str, kind: str = "main", output: int | None = None) -> list[str]:
        """Target node names of ``name`` for ``kind`` (one output index, or all), in order, without repeats."""
        outputs = self._out.get((name, kind), [])
        rows = outputs if output is None else (outputs[output:output + 1] if 0 <= output < len(outputs) else [])
        seen: list[str] = []
        for row in rows:
            for target, _ in row:
                if target not in seen:
                    seen.append(target)
        return seen

    def incoming(self, name: str, kind: str = "main") -> list[str]:
        """Source node names connected into ``name`` through ``kind``, in order, without repeats."""
        seen: list[str] = []
        for source, _ in self._in.get((name, kind), []):
            if source not in seen:
                seen.append(source)
        return seen

    def edges(self, kind: str = "main") -> list[tuple[str, int, str, int]]:
        """Every connection of ``kind`` as ``(source, output_index, target, target_input_index)``."""
        out: list[tuple[str, int, str, int]] = []
        for (source, k), outputs in self._out.items():
            if k != kind:
                continue
            for index, row in enumerate(outputs):
                for target, tin in row:
                    out.append((source, index, target, tin))
        return out

    def main_outputs(self, name: str) -> list[list[str]]:
        """The ``main`` outputs of a node as stored: one list of target names per output index."""
        return [[t for t, _ in row] for row in self._out.get((name, "main"), [])]

    def main_output_count(self, name: str) -> int:
        """How many ``main`` outputs the connections of ``name`` hold (trailing empty outputs included)."""
        return len(self._out.get((name, "main"), []))

    def attached(self, agent_node: str, kind: str) -> list[str]:
        """Sub-nodes connected to ``agent_node`` through ``kind`` (``ai_tool``, ``ai_memory``, ...)."""
        return self.incoming(agent_node, kind)

    # -- reachability --------------------------------------------------------

    def entries(self, exclude: Iterable[str] = ()) -> list[str]:
        """Nodes that can start a run: no incoming ``main`` connection, not a sticky note, not disabled,
        and either trigger-like or with outgoing ``main`` connections. Sub-nodes (tools, models, memory)
        have only ``ai_*`` connections and are never entries."""
        skip = set(exclude)
        out = []
        for name in self._order:
            if name in skip or self.is_sticky(name) or self.is_disabled(name):
                continue
            if self.incoming(name, "main"):
                continue
            if self.is_trigger_like(name) or self.outgoing(name, "main"):
                out.append(name)
        return out

    def reachable(self, start: str, blocked: Iterable[str] = (),
                  allowed_outputs: dict[str, int] | None = None) -> set[str]:
        """Nodes reachable from ``start`` following ``main`` connections (``start`` included).

        A node in ``blocked`` is never entered (a blocked ``start`` reaches nothing).
        ``allowed_outputs`` maps a node name to the only output index that may be
        followed out of it.
        """
        blocked_set = set(blocked)
        if start not in self._nodes or start in blocked_set:
            return set()
        allowed = allowed_outputs or {}
        seen = {start}
        queue = deque([start])
        while queue:
            current = queue.popleft()
            outputs = self._out.get((current, "main"), [])
            for index, row in enumerate(outputs):
                if current in allowed and index != allowed[current]:
                    continue
                for target, _ in row:
                    if target in seen or target in blocked_set:
                        continue
                    seen.add(target)
                    queue.append(target)
        return seen

    def dominates(self, x: str, y: str, entry: str) -> bool:
        """True when, with ``x`` removed, ``y`` is not reachable from ``entry`` (SPEC 8.4)."""
        return y not in self.reachable(entry, blocked=(x,))
