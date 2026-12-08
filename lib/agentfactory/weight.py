"""Weight of a job (SPEC section 6.3), thresholds from ``flows.json`` -> ``weights``.

* ``full`` if risk is red, or more than ``nodes_over`` (25) changed nodes, or the
  flow's ``min_weight`` is full.
* ``fast`` if risk is green, at most ``max_nodes`` (5) changed nodes and
  ``max_files`` (3) changed files, and the flow's ``min_weight`` is fast.
* ``standard`` otherwise. Never below the flow's ``min_weight``.

An unknown count (None) does not block ``fast``; an unknown risk does.

API: :func:`compute`, :func:`heavier`, :func:`rank`.
"""

from __future__ import annotations

from typing import Any

from .errors import UsageError

RISKS = ("green", "yellow", "red")


def rank(flows: Any, weight: str) -> int:
    order = flows.weight_order()
    return order.index(weight) if weight in order else -1


def heavier(flows: Any, a: str, b: str) -> str:
    return a if rank(flows, a) >= rank(flows, b) else b


def compute(flows: Any, work_type: str, risk: str | None = None, nodes: int | None = None,
            files: int | None = None) -> dict[str, Any]:
    """``{"weight", "reasons", "plan", "min_weight"}``."""
    if risk in ("unknown", ""):
        risk = None
    if risk is not None and risk not in RISKS:
        raise UsageError(f"Unknown risk {risk!r}.", fix="Use green, yellow or red.")
    for label, value in (("nodes", nodes), ("files", files)):
        if value is not None and value < 0:
            raise UsageError(f"--{label} must be zero or more.")
    flows.flow(work_type)
    thresholds = flows.thresholds()
    fast_t = thresholds.get("fast") or {}
    full_t = thresholds.get("full") or {}
    nodes_over = int(full_t.get("nodes_over", 25))
    max_nodes = int(fast_t.get("max_nodes", 5))
    max_files = int(fast_t.get("max_files", 3))
    minimum = flows.min_weight(work_type)
    reasons: list[str] = []
    if risk == full_t.get("min_risk", "red"):
        weight = "full"
        reasons.append("risk is red")
    elif nodes is not None and nodes > nodes_over:
        weight = "full"
        reasons.append(f"{nodes} changed nodes (more than {nodes_over})")
    elif minimum == "full":
        weight = "full"
        reasons.append("the flow's minimum weight is full")
    elif (risk == fast_t.get("max_risk", "green") and (nodes is None or nodes <= max_nodes)
          and (files is None or files <= max_files) and minimum == "fast"):
        weight = "fast"
        reasons.append(f"risk is green, at most {max_nodes} nodes and {max_files} files, and the flow allows fast")
    else:
        weight = "standard"
        if risk is None:
            reasons.append("risk is not known yet")
        elif risk == "yellow":
            reasons.append("risk is yellow")
        elif minimum != "fast":
            reasons.append(f"the flow's minimum weight is {minimum}")
        else:
            reasons.append("the change is larger than the fast thresholds")
    weight = heavier(flows, weight, minimum)
    available = flows.weights_for(work_type)
    if weight not in available:
        heavier_ones = [w for w in available if rank(flows, w) >= rank(flows, weight)]
        weight = heavier_ones[0] if heavier_ones else available[-1]
    return {"weight": weight, "reasons": reasons, "min_weight": minimum, "plan": flows.plan(work_type, weight)}


def register(sub: Any, common: Any) -> None:
    from .runtime import leaf

    p = leaf(sub, "weight", "Compute the weight of a job.", common)
    p.add_argument("--type", dest="work_type", required=True)
    p.add_argument("--risk", choices=["green", "yellow", "red", "unknown"])
    p.add_argument("--nodes", type=int)
    p.add_argument("--files", type=int)
    p.set_defaults(handler=_h_weight)


def _h_weight(ctx: Any) -> tuple[Any, int, str]:
    a = ctx.args
    result = compute(ctx.flows, a.work_type, a.risk, a.nodes, a.files)
    return result, 0, f"Weight: {result['weight']}."
