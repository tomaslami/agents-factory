"""The flow registry ``flows/flows.json`` (SPEC sections 6 and 15).

API: :func:`load` -> :class:`Flows`; :func:`validate` -> list of problems.
Main :class:`Flows` methods: ``types``, ``flow(t)``, ``plan(t, weight)``,
``weights_for(t)``, ``min_weight(t)``, ``roles(t, stage)``, ``requires(t, cf)``,
``artifact(stage)``, ``changes_n8n(t)``, ``is_audit(t)``, ``is_bootstrap(t)``,
``human_approval(t)``, ``gate_mode(t)``, ``gate_rules(t)``, ``lenses``,
``lens_role(lens)``, ``role_agents()``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .errors import AFError, UsageError
from .util import posix, read_json

FLOWS_FILE = Path("flows") / "flows.json"
WEIGHTS = ("fast", "standard", "full")
PREFLIGHT_KEYS = ("business", "audience", "operations", "systems", "voice", "status", "rules", "decisions",
                  "n8n", "agent", "scenarios", "test-door", "credentials", "channel", "backup")


class Flows:
    def __init__(self, data: dict[str, Any], path: Path | None = None) -> None:
        self.data = data
        self.path = path

    @property
    def flows(self) -> dict[str, dict[str, Any]]:
        value = self.data.get("flows")
        return value if isinstance(value, dict) else {}

    @property
    def types(self) -> list[str]:
        return list(self.flows)

    @property
    def stages(self) -> list[str]:
        return list(self.data.get("stages") or [])

    def flow(self, work_type: str) -> dict[str, Any]:
        if work_type not in self.flows:
            raise UsageError(f"Unknown work type {work_type!r}.", fix="Use one of: " + ", ".join(self.types) + ".")
        return self.flows[work_type]

    def weight_order(self) -> list[str]:
        order = (self.data.get("weights") or {}).get("order")
        return list(order) if isinstance(order, list) and order else list(WEIGHTS)

    def min_weight(self, work_type: str) -> str:
        return str(self.flow(work_type).get("min_weight") or "standard")

    def weights_for(self, work_type: str) -> list[str]:
        plans = self.flow(work_type).get("plans") or {}
        return [w for w in self.weight_order() if w in plans]

    def plan(self, work_type: str, weight: str) -> list[str]:
        plans = self.flow(work_type).get("plans") or {}
        if weight not in plans:
            raise UsageError(f"Flow {work_type} has no plan for weight {weight!r}.",
                             fix="Use one of: " + ", ".join(self.weights_for(work_type)) + ".")
        return list(plans[weight])

    def roles(self, work_type: str, stage: str) -> list[str]:
        overrides = self.flow(work_type).get("roles") or {}
        if stage in overrides:
            return list(overrides[stage])
        return list((self.data.get("default_roles") or {}).get(stage, []))

    def requires(self, work_type: str, customer_facing: bool = False) -> list[str]:
        flow = self.flow(work_type)
        keys = list(flow.get("requires") or [])
        if customer_facing:
            keys += [k for k in flow.get("requires_if_customer_facing") or [] if k not in keys]
        return keys

    def artifact(self, stage: str) -> str | None:
        return (self.data.get("stage_artifacts") or {}).get(stage)

    def changes_n8n(self, work_type: str) -> bool:
        return bool(self.flow(work_type).get("changes_n8n"))

    def is_audit(self, work_type: str) -> bool:
        return bool(self.flow(work_type).get("audit"))

    def is_bootstrap(self, work_type: str) -> bool:
        return bool(self.flow(work_type).get("bootstrap"))

    def human_approval(self, work_type: str) -> str:
        return str(self.flow(work_type).get("human_approval") or "always")

    def gate_mode(self, work_type: str) -> str:
        return str((self.flow(work_type).get("gate") or {}).get("mode") or "none")

    def gate_rules(self, work_type: str) -> list[str]:
        return list((self.flow(work_type).get("gate") or {}).get("rules") or [])

    @property
    def reviews(self) -> dict[str, Any]:
        value = self.data.get("reviews")
        return value if isinstance(value, dict) else {}

    @property
    def lenses(self) -> dict[str, str]:
        value = self.reviews.get("lenses")
        return value if isinstance(value, dict) else {}

    def lens_role(self, lens: str) -> str | None:
        return self.lenses.get(lens)

    def thresholds(self) -> dict[str, Any]:
        value = self.data.get("weights")
        return value if isinstance(value, dict) else {}

    def role_agents(self) -> list[str]:
        """Every role agent the registry refers to (default roles, overrides, lenses)."""
        names: list[str] = []
        for roles in (self.data.get("default_roles") or {}).values():
            names += list(roles)
        for flow in self.flows.values():
            for roles in (flow.get("roles") or {}).values():
                names += list(roles)
        names += list(self.lenses.values())
        return sorted(set(names))


def load(plugin_root: Path) -> Flows:
    path = Path(plugin_root) / FLOWS_FILE
    try:
        data = read_json(path)
    except FileNotFoundError as exc:
        raise AFError(f"{posix(path)} not found.", fix="Reinstall the plugin.") from exc
    except json.JSONDecodeError as exc:
        raise AFError(f"flows.json is not valid JSON ({exc.msg}, line {exc.lineno}).") from exc
    if not isinstance(data, dict):
        raise AFError("flows.json must be a JSON object.")
    return Flows(data, path)


def validate(flows: Flows) -> list[str]:
    """Structural problems of the registry (empty list when valid)."""
    data = flows.data
    problems: list[str] = []
    stages = set(flows.stages)
    if not stages:
        problems.append("stages is empty")
    modes = set(data.get("gate_modes") or [])
    rules = set(data.get("gate_rules") or [])
    approvals = set(data.get("human_approval_values") or ["always", "policy", "none"])
    lenses = set(flows.lenses)
    order = flows.weight_order()
    for stage in (data.get("stage_artifacts") or {}):
        if stage not in stages:
            problems.append(f"stage_artifacts names unknown stage {stage}")
    for stage in stages:
        if stage not in (data.get("stage_artifacts") or {}):
            problems.append(f"stage {stage} has no artifact in stage_artifacts")
    for key in ("always", "if_prompt_changed", "if_risk_red", "if_customer_facing"):
        for lens in flows.reviews.get(key) or []:
            if lens not in lenses:
                problems.append(f"reviews.{key} names unknown lens {lens}")
    if not flows.flows:
        problems.append("flows is empty")
    for name, flow in flows.flows.items():
        where = f"flow {name}"
        min_weight = flow.get("min_weight")
        if min_weight not in order:
            problems.append(f"{where}: min_weight {min_weight!r} is not a weight")
            continue
        plans = flow.get("plans") or {}
        for weight in order[order.index(min_weight):]:
            if weight not in plans:
                problems.append(f"{where}: no plan for weight {weight}")
        for weight, plan in plans.items():
            if weight not in order:
                problems.append(f"{where}: plan for unknown weight {weight}")
            if not isinstance(plan, list) or not plan:
                problems.append(f"{where}: plan {weight} is empty")
                continue
            for stage in plan:
                if stage not in stages:
                    problems.append(f"{where}: plan {weight} names unknown stage {stage}")
            if len(set(plan)) != len(plan):
                problems.append(f"{where}: plan {weight} repeats a stage")
        gate = flow.get("gate") or {}
        if gate.get("mode") not in modes:
            problems.append(f"{where}: gate mode {gate.get('mode')!r} is unknown")
        for rule in gate.get("rules") or []:
            if rule not in rules:
                problems.append(f"{where}: gate rule {rule} is unknown")
        if flow.get("human_approval") not in approvals:
            problems.append(f"{where}: human_approval {flow.get('human_approval')!r} is unknown")
        for key in list(flow.get("requires") or []) + list(flow.get("requires_if_customer_facing") or []):
            if key not in PREFLIGHT_KEYS:
                problems.append(f"{where}: requires unknown preflight key {key}")
        for stage in flow.get("roles") or {}:
            if stage not in stages:
                problems.append(f"{where}: roles names unknown stage {stage}")
        for lens in flow.get("extra_reviews") or []:
            if lens not in lenses:
                problems.append(f"{where}: extra_reviews names unknown lens {lens}")
        for key in ("changes_n8n", "audit"):
            if not isinstance(flow.get(key), bool):
                problems.append(f"{where}: {key} must be true or false")
    return problems
