"""Preflight: is the client's context ready for a type of work? (SPEC section 9.1)

Every key of the table is reported. Which keys are required comes from the
flow's ``requires`` (plus ``requires_if_customer_facing`` when the job or its
agent is customer facing). ``ready`` is false when a required item is
``missing`` or ``partial``; ``draft`` and ``stale`` are warnings that generate
questions. Bootstrap flows never block. ``backup`` never blocks.

API: :func:`run` -> report dict; :func:`not_initialized` -> report for a folder
outside any workspace.
"""

from __future__ import annotations

import datetime as _dt
import json
from typing import Any

from . import markdown, frontmatter
from .context import CONTEXT_TYPES, evaluate as evaluate_context
from .errors import UsageError
from .flows import PREFLIGHT_KEYS
from .util import parse_iso, read_json, read_text, today, utc_now

BRIEF_KEYS = ("business", "audience", "operations", "systems", "voice", "status")
NEVER_BLOCKING = ("backup",)


def not_initialized(work_type: str | None = None, agent: str | None = None) -> dict[str, Any]:
    return {"ready": False, "initialized": False, "client": None, "agent": agent, "work_type": work_type,
            "items": [], "blocking": [], "warnings": ["No agentfactory.json above this folder: not a workspace."],
            "harness": {}, "questions": [], "summary": "Not an Agents Factory workspace."}


def _item(key: str, status: str, required: bool, path: str | None = None, problems: list[str] | None = None) -> dict[str, Any]:
    return {"key": key, "required": required, "status": status, "path": path, "problems": problems or []}


def _filled(text: str) -> bool:
    """Every ``##`` section has content (or, without headings, the body has)."""
    found = markdown.sections(text)
    if not found:
        return markdown.meaningful(text)
    return all(markdown.meaningful(body) for body in found.values())


def _agent_items(client: Any, agent_slug: str | None, required: set[str], templates: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    from .agents import base_ids, load_debt, validate_agent
    from .rules import decision_ids
    from .scenarios import base_coverage, list_scenarios

    items: list[dict[str, Any]] = []
    harness: dict[str, Any] = {"agent_status": None, "test_door": False, "scenarios": 0,
                               "base_scenarios_missing": [], "debt": 0}
    keys = ("agent", "scenarios", "test-door", "credentials", "channel")
    if not agent_slug:
        for key in keys:
            reason = "this flow needs --agent" if key in required else "no agent given"
            items.append(_item(key, "missing", key in required, None, [reason]))
        return items, harness
    folder = client.agent_dir(agent_slug)
    rel = f"agents/{agent_slug}"
    agent: dict[str, Any] | None = None
    if not (folder / "agent.json").is_file():
        items.append(_item("agent", "missing", "agent" in required, f"{rel}/agent.json", [f"Agent {agent_slug} does not exist"]))
    else:
        problems: list[str] = []
        try:
            data = read_json(folder / "agent.json")
            agent = data if isinstance(data, dict) else None
            problems += validate_agent(data, agent_slug)
        except (OSError, json.JSONDecodeError) as exc:
            problems.append(f"agent.json is not valid JSON: {exc}")
        if agent is not None and not any(isinstance(w, dict) and w.get("id") for w in agent.get("workflows") or []):
            problems.append("No workflow is bound (agentfactory agent bind)")
        design = folder / "design.md"
        if not design.is_file():
            problems.append("design.md does not exist")
        else:
            try:
                _, body = frontmatter.parse(read_text(design))
            except frontmatter.FrontmatterError:
                body = read_text(design)
            if not _filled(body):
                problems.append("design.md is not filled (a section is empty or _TODO_)")
        items.append(_item("agent", "partial" if problems else "present", "agent" in required, f"{rel}/agent.json", problems))
    scenarios = list_scenarios(folder) if folder.is_dir() else []
    active = [s for s in scenarios if s.get("status") == "active"]
    harness["scenarios"] = len(active)
    items.append(_item("scenarios", "present" if active else "missing", "scenarios" in required, f"{rel}/tests",
                       [] if active else ["No active scenario"]))
    door = (agent or {}).get("test_door")
    harness["test_door"] = bool(door)
    items.append(_item("test-door", "present" if door else "missing", "test-door" in required, f"{rel}/agent.json",
                       [] if door else ["test_door is not declared"]))
    needed = [t for t in (agent or {}).get("credentials_required") or [] if isinstance(t, str)]
    instance = client.instance
    if instance is None:
        cred = _item("credentials", "partial" if needed else "present", "credentials" in required, None,
                     ["The client's n8n instance is not bound"] if needed else [])
    else:
        have = set(instance.get("credential_types") or [])
        lacking = [t for t in needed if t not in have]
        cred = _item("credentials", "partial" if lacking else "present", "credentials" in required, None,
                     [f"Missing credential types in n8n: {', '.join(lacking)}"] if lacking else [])
    items.append(cred)
    golive = folder / "go-live.md"
    problems = []
    if not golive.is_file():
        problems.append("go-live.md does not exist")
    else:
        try:
            meta, body = frontmatter.parse(read_text(golive))
        except frontmatter.FrontmatterError as exc:
            meta, body = None, ""
            problems.append(f"go-live.md has invalid frontmatter: {exc}")
        if (meta or {}).get("status") != "confirmed":
            problems.append("go-live.md is not confirmed")
        open_items = markdown.unchecked_count(body)
        if open_items:
            problems.append(f"go-live.md has {open_items} unchecked item(s)")
    items.append(_item("channel", "partial" if problems else "present", "channel" in required, f"{rel}/go-live.md", problems))
    if agent is not None:
        harness["agent_status"] = agent.get("status")
        base = base_ids(templates, str(agent.get("archetype"))) if templates is not None else None
        if base:
            harness["base_scenarios_missing"] = base_coverage(scenarios, base, decision_ids(client.dir))
    harness["debt"] = len(load_debt(client.dir, agent_slug).get("findings") or [])
    return items, harness


def _question(item: dict[str, Any]) -> str | None:
    key, status = item["key"], item["status"]
    if status == "draft":
        return f"Can the owner confirm {item['path']} (it is still a draft)?"
    if status == "stale":
        return f"Is {item['path']} still accurate? It was last reviewed {item.get('last_reviewed') or 'never'}."
    if status == "partial" and key in CONTEXT_TYPES:
        empty = [p.split("'")[1] for p in item["problems"] if p.startswith("Section '")]
        if empty:
            return f"What should {item['path']} say under: {', '.join(empty)}?"
    return None


def _summary(client: Any, project: dict[str, Any]) -> str:
    name = project.get("name") or client.slug
    parts = [f"{name}: {project.get('size', '?')} business, {project.get('stage', '?')} stage."]
    agents = []
    for slug in client.agent_slugs():
        try:
            data = read_json(client.agent_dir(slug) / "agent.json")
        except (OSError, json.JSONDecodeError):
            data = {}
        from .scenarios import list_scenarios

        active = sum(1 for s in list_scenarios(client.agent_dir(slug)) if s.get("status") == "active")
        agents.append(f"{slug} ({data.get('status', '?')}, {active} active scenarios)")
    parts.append(f"{len(agents)} agent(s)" + (": " + ", ".join(agents) + "." if agents else "."))
    return " ".join(parts)


def run(client: Any, flows: Any, work_type: str | None = None, agent: str | None = None,
        customer_facing: bool = False, templates: Any = None, day: _dt.date | None = None,
        now: _dt.datetime | None = None) -> dict[str, Any]:
    """The preflight report of SPEC 9.1 for one client."""
    from .rules import list_decisions, list_rules

    day = day or today()
    now = now or utc_now()
    project = client.project
    if agent:
        try:
            data = read_json(client.agent_dir(agent) / "agent.json")
            if isinstance(data, dict) and data.get("customer_facing") is True:
                customer_facing = True
        except (OSError, json.JSONDecodeError):
            pass
    required: set[str] = set()
    bootstrap = False
    if work_type:
        required = set(flows.requires(work_type, customer_facing))
        bootstrap = flows.is_bootstrap(work_type)
    items: list[dict[str, Any]] = []
    for key in BRIEF_KEYS:
        item = evaluate_context(client.dir, key, project, day)
        entry = _item(key, item["status"], key in required, item["path"], item["problems"])
        entry["last_reviewed"] = item["last_reviewed"]
        items.append(entry)
    rules = list_rules(client.dir)
    if not rules:
        items.append(_item("rules", "missing", "rules" in required, "rules/", ["No business rule exists yet"]))
    else:
        bad = [f"{r['file']}: {p}" for r in rules for p in r["problems"]]
        items.append(_item("rules", "partial" if bad else "present", "rules" in required, "rules/", bad))
    decisions = list_decisions(client.dir)
    items.append(_item("decisions", "present" if decisions else "missing", "decisions" in required, "decisions/",
                       [] if decisions else ["No decision recorded yet"]))
    label = client.instance_label
    instance = client.instance
    if instance is None or not instance.get("connector_prefix"):
        n8n = _item("n8n", "missing", "n8n" in required, None,
                    [f"Instance {label!r} is not bound (agentfactory n8n bind)" if label else "No n8n instance is set for this client"])
    else:
        probed = parse_iso(instance.get("probed_at"))
        if probed is None:
            n8n = _item("n8n", "stale", "n8n" in required, None, ["The instance was never probed (agentfactory n8n probe)"])
        elif now - probed > _dt.timedelta(hours=24):
            n8n = _item("n8n", "stale", "n8n" in required, None, [f"Last probe {instance.get('probed_at')}, more than 24 hours ago"])
        else:
            n8n = _item("n8n", "present", "n8n" in required)
    items.append(n8n)
    agent_items, harness = _agent_items(client, agent, required, templates)
    items += agent_items
    mode = client.ws.backup.get("mode", "none")
    items.append(_item("backup", "missing" if mode in (None, "none") else "present", False, None,
                       ["No backup configured for this workspace"] if mode in (None, "none") else []))
    order = {k: i for i, k in enumerate(PREFLIGHT_KEYS)}
    items.sort(key=lambda it: order.get(it["key"], 99))
    blocking = [] if bootstrap else [it["key"] for it in items
                                     if it["required"] and it["key"] not in NEVER_BLOCKING and it["status"] in ("missing", "partial")]
    warnings: list[str] = []
    questions: list[str] = []
    for it in items:
        if it["key"] == "backup" and it["status"] == "missing":
            warnings.append("backup: no backup configured for this workspace")
        elif it["required"] and it["status"] in ("draft", "stale"):
            warnings.append(f"{it['key']}: {it['status']}")
        if it["required"] or bootstrap:
            question = _question(it)
            if question and (it["status"] in ("draft", "stale", "partial")):
                questions.append(question)
    harness = {"n8n_bound": bool(instance and instance.get("connector_prefix")),
               "n8n_probed_at": (instance or {}).get("probed_at"), **harness, "backup": mode}
    return {"ready": not blocking, "initialized": True, "client": client.slug, "agent": agent,
            "work_type": work_type, "discovery": bootstrap, "items": items, "blocking": blocking,
            "warnings": warnings, "harness": harness, "questions": questions, "summary": _summary(client, project)}


def register(sub: Any, common: Any) -> None:
    from .runtime import leaf

    p = leaf(sub, "preflight", "Check that the client's context is ready for a type of work.", common)
    p.add_argument("--type", dest="work_type")
    p.add_argument("--agent")
    p.add_argument("--job")
    p.set_defaults(handler=_h_preflight)


def _h_preflight(ctx: Any) -> tuple[Any, int, str]:
    from .jobs import JobStore
    from .util import atomic_write_json
    from .workspace import find_root

    a = ctx.args
    if not getattr(a, "workspace", None) and find_root(ctx.cwd) is None:
        report = not_initialized(a.work_type, a.agent)
        return report, 2, "Preflight: not a workspace."
    client = ctx.client
    work_type, agent, customer_facing, job = a.work_type, a.agent, False, None
    store = None
    if a.job:
        store = JobStore(client, ctx.flows)
        job = store.load(store.resolve_id(a.job))
        if work_type and work_type != job["type"]:
            raise UsageError(f"--type {work_type} does not match the job's type {job['type']}.")
        if agent and job.get("agent") and agent != job["agent"]:
            raise UsageError(f"--agent {agent} does not match the job's agent {job['agent']}.")
        work_type = job["type"]
        agent = job.get("agent") or agent
        customer_facing = bool(job.get("customer_facing"))
    report = run(client, ctx.flows, work_type, agent, customer_facing, ctx.templates_root)
    if job is not None and store is not None:
        report["job"] = job["id"]
        atomic_write_json(store.job_dir(job["id"]) / "preflight.json", report)
    message = "Preflight: ready." if report["ready"] else "Preflight: not ready. Blocking: " + ", ".join(report["blocking"])
    return report, 0 if report["ready"] else 2, message
