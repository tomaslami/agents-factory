"""A client's ``project.json`` and ``risk-map.json`` (SPEC sections 5.3 and 5.4).

API: :func:`load_project`, :func:`validate_project`, :func:`load_risk_map`,
:func:`validate_risk_map`, :func:`setting` (read a project value with its default).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from .errors import AFError
from .util import read_json

PROJECT_FILE = "project.json"
RISK_MAP_FILE = "risk-map.json"
RISKS = ("green", "yellow", "red")
SIZES = ("small", "medium", "large")
STAGES = ("idea", "mvp", "early-revenue", "growth", "mature")

DEFAULTS: dict[str, Any] = {
    "schema_version": 1,
    "language": "es",
    "size": "small",
    "stage": "growth",
    "n8n": {"instance": None, "project_id": None, "folder_id": None, "error_workflow_id": None},
    "publish": {"auto_publish_risks": [], "approvers": []},
    "exam": {"runs_per_scenario": 3, "max_tokens_per_run": 2000000, "max_executions_per_run": 200,
             "max_exploratory_executions": 30},
    "execution": {"max_attempts": 3},
    "review_after_days": {"business": 180, "audience": 180, "operations": 120, "systems": 90, "voice": 180,
                          "status": 60},
}


def load_project(client_dir: Path) -> dict[str, Any]:
    """Read ``project.json``; missing nested values are filled from :data:`DEFAULTS`."""
    path = Path(client_dir) / PROJECT_FILE
    try:
        data = read_json(path)
    except FileNotFoundError as exc:
        raise AFError(f"{PROJECT_FILE} not found in {Path(client_dir).name}.",
                      fix="Run `agentfactory client init`.") from exc
    except json.JSONDecodeError as exc:
        raise AFError(f"{PROJECT_FILE} of {Path(client_dir).name} is not valid JSON ({exc.msg}, line {exc.lineno}).") from exc
    if not isinstance(data, dict):
        raise AFError(f"{PROJECT_FILE} must be a JSON object.")
    merged = copy.deepcopy(DEFAULTS)
    for key, value in data.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key].update(value)
        else:
            merged[key] = value
    return merged


def setting(project: dict[str, Any], section: str, key: str) -> Any:
    value = (project.get(section) or {}).get(key)
    return DEFAULTS.get(section, {}).get(key) if value is None else value


def _positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def validate_project(project: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    if project.get("size") not in SIZES:
        problems.append(f"size must be one of {', '.join(SIZES)}")
    if project.get("stage") not in STAGES:
        problems.append(f"stage must be one of {', '.join(STAGES)}")
    for risk in (project.get("publish") or {}).get("auto_publish_risks") or []:
        if risk not in RISKS:
            problems.append(f"publish.auto_publish_risks: unknown risk {risk!r}")
    for key in ("runs_per_scenario", "max_tokens_per_run", "max_executions_per_run", "max_exploratory_executions"):
        if not _positive_int((project.get("exam") or {}).get(key)):
            problems.append(f"exam.{key} must be a positive integer")
    if not _positive_int((project.get("execution") or {}).get("max_attempts")):
        problems.append("execution.max_attempts must be a positive integer")
    for key, value in (project.get("review_after_days") or {}).items():
        if not _positive_int(value):
            problems.append(f"review_after_days.{key} must be a positive integer")
    return problems


def load_risk_map(client_dir: Path) -> dict[str, Any]:
    """Read ``risk-map.json`` (an empty map when the file is absent)."""
    path = Path(client_dir) / RISK_MAP_FILE
    if not path.is_file():
        return {"schema_version": 1, "rules": []}
    try:
        data = read_json(path)
    except json.JSONDecodeError as exc:
        raise AFError(f"{RISK_MAP_FILE} is not valid JSON ({exc.msg}, line {exc.lineno}).") from exc
    problems = validate_risk_map(data)
    if problems:
        raise AFError(f"{RISK_MAP_FILE} is invalid: " + "; ".join(problems))
    return data


def validate_risk_map(data: Any) -> list[str]:
    if not isinstance(data, dict):
        return ["the risk map must be a JSON object"]
    rules = data.get("rules", [])
    if not isinstance(rules, list):
        return ["rules must be a list"]
    problems = []
    for index, rule in enumerate(rules):
        if not isinstance(rule, dict):
            problems.append(f"rules[{index}] must be an object")
            continue
        if rule.get("risk") not in RISKS:
            problems.append(f"rules[{index}].risk must be green, yellow or red")
        nodes = rule.get("nodes")
        if not isinstance(nodes, list) or not nodes or not all(isinstance(n, str) and n for n in nodes):
            problems.append(f"rules[{index}].nodes must be a non-empty list of node-name globs")
        if not isinstance(rule.get("reason", ""), str):
            problems.append(f"rules[{index}].reason must be a string")
    return problems
