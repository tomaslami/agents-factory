"""``doctor``: self-check of the plugin installation (SPEC section 9.2).

Checks: Python version; ``flows.json`` is valid; every flow's stages, role agents
and skills exist; the launchers exist; the hooks file is valid; templates exist;
every command module of the CLI is present; the board's page exists; and, inside a workspace, its backup
and captures older than retention. A check that depends on files of another
package or a later wave degrades to a ``missing`` finding; it never crashes.

Each finding: ``{"check", "status": "ok" | "missing" | "problem" | "warning", "detail"}``.

API: :func:`run`.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

from .util import posix, read_json, read_text

ARCHETYPES = ("customer-chat", "internal-assistant", "ai-automation", "other")
EXTRA_SKILLS = ("request", "context", "status")


def _hooks_problems(path: Path) -> list[str]:
    try:
        data = read_json(path)
    except (OSError, json.JSONDecodeError) as exc:
        return [f"hooks.json cannot be read: {exc}"]
    hooks = data.get("hooks") if isinstance(data, dict) else None
    if not isinstance(hooks, dict):
        return ["hooks.json has no hooks object"]
    problems = []
    for event, command in (("PreToolUse", "hook guard"), ("PostToolUse", "hook record")):
        entries = hooks.get(event)
        if not isinstance(entries, list) or not entries:
            problems.append(f"{event} is missing")
            continue
        commands = [h.get("command", "") for e in entries if isinstance(e, dict) for h in e.get("hooks") or []
                    if isinstance(h, dict)]
        if not any(command in c for c in commands):
            problems.append(f"{event} does not run `{command}`")
        for entry in entries:
            matcher = entry.get("matcher") if isinstance(entry, dict) else None
            if not matcher or matcher in (".*", "*"):
                problems.append(f"{event} has a catch-all or empty matcher")
    for event in hooks:
        if event not in ("PreToolUse", "PostToolUse"):
            problems.append(f"unexpected hook event {event}")
    return problems


def run(plugin_root: Path, workspace: Any = None, templates: Path | None = None) -> dict[str, Any]:
    from . import flows as flowsmod
    from .cli import COMMANDS

    root = Path(plugin_root)
    findings: list[dict[str, Any]] = []

    def add(check: str, status: str, detail: str = "") -> None:
        findings.append({"check": check, "status": status, "detail": detail})

    version = sys.version_info
    add("python", "ok" if version >= (3, 11) else "problem", f"{version.major}.{version.minor}.{version.micro}")
    flows = None
    try:
        flows = flowsmod.load(root)
        problems = flowsmod.validate(flows)
        add("flows.json", "problem" if problems else "ok", "; ".join(problems))
    except Exception as exc:  # noqa: BLE001 - doctor never crashes
        add("flows.json", "problem", str(getattr(exc, "message", exc)))
    if flows is not None:
        stages = sorted(set(flows.stages))
        missing = [s for s in stages if not (root / "stages" / f"{s}.md").is_file()]
        add("stages", "missing" if missing else "ok", ", ".join(f"stages/{s}.md" for s in missing))
        agents = flows.role_agents()
        missing = [a for a in agents if not (root / "agents" / f"{a}.md").is_file()]
        add("role agents", "missing" if missing else "ok", ", ".join(f"agents/{a}.md" for a in missing))
        skills = list(flows.types) + list(EXTRA_SKILLS)
        missing = [s for s in skills if not (root / "skills" / s / "SKILL.md").is_file()]
        add("skills", "missing" if missing else "ok", ", ".join(f"skills/{s}/SKILL.md" for s in missing))
        missing = [t for t in flows.types if not (root / "flows" / f"{t}.md").is_file()]
        add("flow playbooks", "missing" if missing else "ok", ", ".join(f"flows/{t}.md" for t in missing))
    add("orchestrator", "ok" if (root / "orchestrator" / "PROTOCOL.md").is_file() else "missing",
        "" if (root / "orchestrator" / "PROTOCOL.md").is_file() else "orchestrator/PROTOCOL.md")
    launchers = [root / "cli" / n for n in ("agentfactory.py", "agentfactory", "agentfactory.cmd")]
    missing = [posix(p.relative_to(root)) for p in launchers if not p.is_file()]
    if missing:
        add("launchers", "missing", ", ".join(missing))
    else:
        text = read_text(root / "cli" / "agentfactory")
        ok = text.startswith("#!") and "agentfactory.py" in text and "py -3" in text.replace('"', "")
        add("launchers", "ok" if ok else "problem", "" if ok else "cli/agentfactory does not look like the POSIX launcher")
    hooks = root / "hooks" / "hooks.json"
    if not hooks.is_file():
        add("hooks", "missing", "hooks/hooks.json")
    else:
        problems = _hooks_problems(hooks)
        add("hooks", "problem" if problems else "ok", "; ".join(problems))
    tpl = Path(templates) if templates else root / "templates"
    needed = [tpl / "workspace" / "agentfactory.json", tpl / "client" / "project.json"]
    needed += [tpl / "agent" / a / f for a in ARCHETYPES for f in ("agent.json", "base.json")]
    missing = [posix(p.relative_to(tpl.parent)) if p.is_relative_to(tpl.parent) else posix(p) for p in needed if not p.is_file()]
    add("templates", "missing" if missing else "ok", ", ".join(missing))
    modules = sorted({module for _, module in COMMANDS})
    missing = [m for m in modules if importlib.util.find_spec(f"agentfactory.{m}") is None]
    if importlib.util.find_spec("agentfactory.hook_guard") is None:
        missing.append("hook_guard")
    add("command modules", "missing" if missing else "ok",
        ", ".join(f"lib/agentfactory/{m}.py" for m in missing))
    # The board's page (board.PAGE): `dashboard` refuses without it.
    page = root / "dashboard" / "index.html"
    add("board page", "ok" if page.is_file() else "missing", "" if page.is_file() else "dashboard/index.html")
    if workspace is not None:
        from .captures import count_older_than_retention

        mode = workspace.backup.get("mode", "none")
        add("workspace backup", "warning" if mode in (None, "none") else "ok",
            "no backup configured for this workspace" if mode in (None, "none") else str(mode))
        try:
            old = count_older_than_retention(workspace)
        except Exception as exc:  # noqa: BLE001
            old, detail = 0, f"cannot read captures: {exc}"
            add("captures", "warning", detail)
        else:
            add("captures", "warning" if old else "ok",
                f"{old} capture(s) older than {workspace.retention_days} days; run `agentfactory captures prune`" if old else "")
    missing_list = [f["detail"] or f["check"] for f in findings if f["status"] == "missing"]
    problems_list = [f"{f['check']}: {f['detail']}" for f in findings if f["status"] == "problem"]
    warnings_list = [f"{f['check']}: {f['detail']}" for f in findings if f["status"] == "warning"]
    return {"ok": not missing_list and not problems_list, "plugin_root": posix(root), "checks": findings,
            "missing": missing_list, "problems": problems_list, "warnings": warnings_list}


def register(sub: Any, common: Any) -> None:
    from .runtime import leaf

    p = leaf(sub, "doctor", "Self-check of the plugin installation.", common)
    p.set_defaults(handler=_h_doctor)


def _h_doctor(ctx: Any) -> tuple[Any, int, str]:
    from .workspace import Workspace, find_root

    root = Path(ctx.args.workspace).resolve() if getattr(ctx.args, "workspace", None) else find_root(ctx.cwd)
    ws = Workspace(root) if root and (Path(root) / "agentfactory.json").is_file() else None
    report = run(ctx.plugin_root, ws, ctx.templates_root)
    if report["ok"]:
        return report, 0, "Doctor: everything is in place."
    return report, 2, f"Doctor: {len(report['missing'])} missing, {len(report['problems'])} problem(s)."
