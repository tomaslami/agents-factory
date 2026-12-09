"""Demo board (SPEC section 16.9).

``py -3 dashboard/demo.py --out <dir>`` writes a demo workspace in ``<dir>`` with
invented clients, agents, jobs, releases and history, builds its board with the
real writer (``agentfactory.board``), copies the page and prints the same JSON
as ``agentfactory dashboard``: ``{"dir", "page", "url"}``.

Every name, number and id here is invented. Dates are relative to the moment it
runs, so the demo always looks recent. The client folders are written directly
in the shapes of SPEC sections 5 to 9 (snapshot folders are left out: the board
never reads them). ``agentfactory board rebuild --workspace <dir>`` gives the
same board files again.

It covers every state the page draws: each waiting kind, each job status, each
outcome, each open-risk kind, an adopted agent with debt and no test door, a
held agent, a client with no agents, a client fresh from ``client init`` (its brief the untouched
templates) and a client that is not readable.

``<dir>`` must be empty, missing, or an earlier demo (which is replaced).
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))

from agentfactory import board, jobs  # noqa: E402
from agentfactory import debt as _debt  # noqa: E402
from agentfactory import gate as _gate  # noqa: E402
from agentfactory.context import REQUIRED_HEADINGS  # noqa: E402
from agentfactory.events import event_line  # noqa: E402
from agentfactory.util import iso  # noqa: E402
from agentfactory.workspace import Workspace, init_client  # noqa: E402

FLOWS = json.loads((ROOT / "flows" / "flows.json").read_text(encoding="utf-8"))["flows"]
NOW = _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0)
APPROVER = "Renata Albarracín"  # invented; the board masks it wherever a note repeats it


def ago(days: float = 0, hours: float = 0, minutes: float = 0) -> _dt.datetime:
    return NOW - _dt.timedelta(days=days, hours=hours, minutes=minutes)


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def write_json(path: Path, value: Any) -> None:
    write(path, json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def write_jsonl(path: Path, lines: list[Any]) -> None:
    write(path, "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines))


def fake_sha(seed: str) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def frontmatter(meta: dict[str, Any]) -> str:
    lines = ["---"]
    for key, value in meta.items():
        if isinstance(value, list):
            lines.append(f"{key}: [{', '.join(str(v) for v in value)}]")
        elif value is None:
            lines.append(f"{key}: null")
        else:
            lines.append(f"{key}: {value}")
    return "\n".join(lines + ["---", ""])


# ---------------------------------------------------------------------------
# Client folder pieces


def project(slug: str, name: str, size: str, stage: str, operations_days: int = 120) -> dict[str, Any]:
    return {"schema_version": 1, "name": name, "slug": slug, "language": "es", "size": size, "stage": stage,
            "n8n": {"instance": "main", "project_id": None, "folder_id": None, "error_workflow_id": None},
            "publish": {"auto_publish_risks": [], "approvers": [APPROVER]},
            "exam": {"runs_per_scenario": 3, "max_tokens_per_run": 2000000, "max_executions_per_run": 200,
                     "max_exploratory_executions": 30},
            "execution": {"max_attempts": 3},
            "review_after_days": {"business": 180, "audience": 180, "operations": operations_days, "systems": 90,
                                  "voice": 180, "status": 60}}


def context_file(folder: Path, key: str, filled: dict[str, str], status: str = "confirmed",
                 reviewed: _dt.date | None = None, unknown: list[str] | None = None, source: str = "owner") -> None:
    body = []
    for heading in REQUIRED_HEADINGS[key]:
        body.append(f"## {heading}\n{filled.get(heading, '_TODO_')}\n")
    meta = {"type": key, "status": status, "source": source,
            "last_reviewed": (reviewed or NOW.date()).isoformat(), "unknown": unknown or []}
    write(folder / "context" / f"{key}.md", frontmatter(meta) + "\n".join(body))


def full(key: str, text: str) -> dict[str, str]:
    return {heading: text for heading in REQUIRED_HEADINGS[key]}


def rule(folder: Path, number: int, slug: str, title: str, status: str, area: str, agents: list[str],
         scenarios: list[str], reviewed: _dt.date) -> None:
    meta = {"id": f"BR-{number:03d}", "title": title, "status": status, "area": area, "agents": agents,
            "scenarios": scenarios, "source": "owner", "last_reviewed": reviewed.isoformat()}
    body = ("## Rule\nEl agente respeta esta regla en cada conversación.\n\n## Rationale\nLo pidió el dueño.\n\n"
            "## Examples\nUn cliente pregunta y el agente responde dentro de la regla.\n\n"
            "## Where it lives\nPrompt del agente, sección Reglas.\n")
    write(folder / "rules" / f"BR-{number:03d}-{slug}.md", frontmatter(meta) + body)


def decision(folder: Path, number: int, slug: str, title: str, day: _dt.date) -> None:
    meta = {"id": f"{number:04d}", "title": title, "status": "accepted", "date": day.isoformat(), "enforced_by": []}
    body = ("## Context\nHabía dos opciones.\n\n## Decision\nSe eligió la más simple.\n\n"
            "## Alternatives considered\nLa otra opción.\n\n## Consequences\nMenos piezas que mantener.\n")
    write(folder / "decisions" / f"{number:04d}-{slug}.md", frontmatter(meta) + body)


def scenario(agent_dir: Path, number: int, slug: str, title: str, level: str = "behavior", status: str = "active",
             base: str | None = None, tags: list[str] | None = None, rules: list[str] | None = None,
             message: str = "Hola, quiero hacer una consulta") -> str:
    meta = {"id": f"SC-{number:03d}", "title": title, "rules": rules or [], "tags": tags or [], "level": level,
            "status": status}
    if base:
        meta["base"] = base
    body = (f"## Given\nUn cliente nuevo.\n\n## When\n- user: \"{message}\"\n\n## Then\n- replies_count: >=1\n\n"
            "## Judge\n- ¿La respuesta es amable y correcta?\n")
    write(agent_dir / "tests" / f"SC-{number:03d}-{slug}.md", frontmatter(meta) + body)
    return f"SC-{number:03d}"


def go_live(agent_dir: Path, status: str, items: list[tuple[str, bool]]) -> None:
    lines = [f"- [{'x' if done else ' '}] {text}" for text, done in items]
    write(agent_dir / "go-live.md", frontmatter({"status": status}) + "# Lista para salir en vivo\n\n" + "\n".join(lines) + "\n")


def agent_json(slug: str, name: str, archetype: str, channels: list[str], status: str, adopted: bool,
               workflow_id: str, published_at: _dt.datetime | None, tools: list[dict[str, Any]],
               test_door: bool, door_input: str = "chat") -> dict[str, Any]:
    return {
        "schema_version": 1, "slug": slug, "name": name, "archetype": archetype,
        "customer_facing": archetype == "customer-chat", "channels": channels, "status": status, "adopted": adopted,
        "workflows": [{"key": "main", "role": "main", "id": workflow_id,
                       "published_version": f"verDEMO-{workflow_id}-live" if published_at else None,
                       "published_at": iso(published_at) if published_at else None}],
        "credentials_required": ["anthropicApi"],
        "ai": {"agent_nodes": ["Agente"], "model_nodes": ["Modelo"], "memory_node": "Memoria",
               "prompts": [{"file": "prompts/system.md", "workflow": "main", "node": "Agente",
                            "parameter": "/options/systemMessage", "static": True}],
               "tools": tools, "controls": {}},
        "entry": {"verify": None, "dedup": None, "tenant": None},
        "test_door": ({"workflow": "main", "trigger_node": "Puerta de prueba", "input": door_input,
                       "capture_node": "Prueba: capturar salida", "reply_field": "text", "gates": [],
                       "live_only_nodes": [], "tenant": "prueba", "protection": "Disparador de chat no público"}
                      if test_door else None),
    }


def tool(agent_dir: Path, name: str, effect: str, description: str, approval: dict[str, Any] | None = None) -> dict[str, Any]:
    write(agent_dir / "prompts" / "tools" / f"{name}.md", description + "\n")
    return {"name": name, "workflow": "main", "node": name, "effect": effect, "file": f"prompts/tools/{name}.md",
            "parameter": "/toolDescription", "approval": approval}


# ---------------------------------------------------------------------------
# Jobs, gates, releases and the event log


class Job:
    """A job written as the engine would have written it, one history entry at a time."""

    def __init__(self, client: "Client", seq: int, slug: str, work_type: str, title: str, agent: str | None,
                 created: _dt.datetime, weight: str | None = None) -> None:
        flow = FLOWS[work_type]
        weight = weight or ("standard" if "standard" in flow["plans"] else flow["min_weight"])
        self.client = client
        self.t = created
        # NNN is sequential per client per day, as the engine numbers it (``seq`` only documents intent).
        seq = 1 + sum(1 for other in client.jobs if other.job["created_at"][:10] == iso(created)[:10])
        self.job_id = f"{created:%Y%m%d}-{seq:03d}-{slug}"
        self.gate_doc: dict[str, Any] | None = None
        self.keep_folder = True
        self.job: dict[str, Any] = {
            "schema_version": 1, "id": self.job_id, "client": client.slug, "agent": agent, "type": work_type,
            "title": title, "weight": weight, "risk": "unknown", "stage": flow["plans"][weight][0],
            "status": "active", "plan": list(flow["plans"][weight]), "attempt": 1, "max_attempts": 3,
            "customer_facing": client.customer_facing(agent), "areas": [], "dirty_draft": [], "gate": None,
            "reviews": {}, "approval": None, "settings_approval": None, "delivery": None, "parent": None,
            "children": [], "status_reason": None, "status_kind": None, "created_at": iso(created),
            "updated_at": iso(created), "history": [],
        }
        self.lines: list[dict[str, Any]] = []
        self._entry("created", None, self.job["stage"])
        client.jobs.append(self)

    # -- history ------------------------------------------------------------

    def wait(self, days: float = 0, hours: float = 0, minutes: float = 0) -> "Job":
        self.t += _dt.timedelta(days=days, hours=hours, minutes=minutes)
        return self

    def _entry(self, event: str, frm: Any, to: Any, note: str = "") -> None:
        entry = {"at": iso(self.t), "event": event, "from": frm, "to": to, "note": note}
        self.job["history"].append(entry)
        self.job["updated_at"] = entry["at"]
        self.lines.append(event_line(self.client.slug, self.job, entry))

    def advance_to(self, stage: str, minutes: float = 45, note: str = "") -> "Job":
        """Walk the plan to ``stage``; ``note`` goes on the first step, as `job advance --note` would."""
        plan = self.job["plan"]
        while self.job["stage"] != stage:
            current = self.job["stage"]
            nxt = plan[plan.index(current) + 1] if plan.index(current) + 1 < len(plan) else "done"
            self.wait(minutes=minutes)
            self.job["stage"] = nxt
            if nxt == "done":
                self.job["status"] = "done"
            self._entry("advanced", current, nxt, note)
            note = ""
            if nxt == "done":
                break
        return self

    def finish(self, minutes: float = 30, note: str = "") -> "Job":
        return self.advance_to("done", minutes, note)

    def gate(self, doc: dict[str, Any], minutes: float = 20) -> "Job":
        self.wait(minutes=minutes)
        doc["at"] = iso(self.t)
        self.gate_doc = doc
        self.job["risk"] = doc["risk"]
        self.job["gate"] = {"pass": doc["pass"], "mode": doc["mode"], "risk": doc["risk"],
                            "versions": {k: v["version_id"] for k, v in doc["versions"].items()},
                            "can_auto_publish": doc["can_auto_publish"], "reviews_required": doc["reviews_required"],
                            "at": doc["at"]}
        note = f"passed (mode {doc['mode']}, risk {doc['risk']})" if doc["pass"] else "failed: see gate.json"
        self._entry("gate", None, "pass" if doc["pass"] else "fail", note)
        return self

    def reviews(self, minutes: float = 30) -> "Job":
        for lens in (self.job["gate"] or {}).get("reviews_required", []):
            self.wait(minutes=minutes)
            self.job["reviews"][lens] = "pass"
            self._entry("review", None, "pass", lens)
        return self

    def approve(self, minutes: float = 60) -> "Job":
        self.wait(minutes=minutes)
        self.job["approval"] = {"by": APPROVER, "at": iso(self.t)}
        self._entry("approved", None, None, f"delivery approved by {APPROVER}")
        return self

    def deliver(self, delivery: str, note: str, minutes: float = 15) -> "Job":
        self.wait(minutes=minutes)
        self.job["delivery"] = delivery
        self._entry("delivery", None, delivery, note)
        return self

    def status(self, status: str, reason: str, kind: str | None = None, minutes: float = 10) -> "Job":
        self.wait(minutes=minutes)
        frm = self.job["status"]
        self.job["status"] = status
        self.job["status_reason"] = reason
        self.job["status_kind"] = kind if status in ("waiting-human", "needs-info") else None
        self._entry("status", frm, status, reason)
        return self

    def resume(self, minutes: float = 10) -> "Job":
        self.wait(minutes=minutes)
        frm = self.job["status"]
        self.job.update(status="active", status_reason=None, status_kind=None)
        self._entry("resumed", frm, "active")
        return self

    def back(self, reason: str, minutes: float = 15) -> "Job":
        self.wait(minutes=minutes)
        if self.job["attempt"] + 1 > self.job["max_attempts"]:
            self.job["status"] = "blocked"
            self.job["status_reason"] = jobs.exhausted_reason(self.job["max_attempts"], reason)
            self._entry("blocked", self.job["stage"], self.job["stage"], self.job["status_reason"])
            return self
        frm = self.job["stage"]
        self.job.update(attempt=self.job["attempt"] + 1, stage="build", gate=None, reviews={}, approval=None)
        self._entry("back", frm, "build", reason)
        return self

    def split(self, children: list["Job"], minutes: float = 20) -> "Job":
        self.wait(minutes=minutes)
        ids = [c.job_id for c in children]
        for child in children:
            child.job["parent"] = self.job_id
        frm = self.job["status"]
        self.job.update(status="split", children=ids, status_reason=jobs.split_reason(ids))
        self._entry("split", frm, "split", ", ".join(ids))
        return self

    # -- files --------------------------------------------------------------

    def event_lines(self) -> list[dict[str, Any]]:
        lines = [dict(line) for line in self.lines]
        if self.job["status"] in board.TERMINAL and lines:
            gate = self.gate_doc or {}
            lines[-1]["record"] = {"job": self.job, "counts": gate.get("counts"), "exam": gate.get("exam")}
        return lines

    def write(self) -> None:
        if not self.keep_folder:
            return
        folder = self.client.dir / "jobs" / self.job_id
        write_json(folder / "job.json", self.job)
        write(folder / "request.md", f"# {self.job['title']}\n\nPedido inventado para la demo.\n")
        if self.gate_doc is not None:
            write_json(folder / "gate.json", self.gate_doc)


def exam_block(mode: str, results: list[tuple[str, str, int, int, str]], executions: int, tokens_in: int,
               tokens_out: int, untested: bool = False) -> dict[str, Any]:
    entries = [{"scenario": sc, "level": level, "runs": runs, "passed": passed, "result": result}
               for sc, level, runs, passed, result in results]
    return {"mode": mode, "scenarios": len(entries),
            "passed": sum(1 for e in entries if e["result"] in ("pass", "manual-pass")),
            "failed": [e["scenario"] for e in entries if e["result"] in ("fail", "manual-fail")],
            "skipped": [{"scenario": e["scenario"], "reason": "no-test-door"} for e in entries if e["result"] == "skipped"],
            "manual": [{"scenario": e["scenario"], "result": e["result"].split("-")[1], "by": APPROVER}
                       for e in entries if e["result"].startswith("manual-")],
            "executions": executions, "tokens": {"input": tokens_in, "output": tokens_out, "cache_read": None},
            "budget_exhausted": False, "imported_evidence": 0, "untested_behavior": untested,
            "uncalibrated_questions": [], "results": entries}


def passing(ids: list[str], manual: tuple[str, ...] = (), runs: int = 3) -> list[tuple[str, str, int, int, str]]:
    out = []
    for sc in ids:
        if sc in manual:
            out.append((sc, "manual", 1, 1, "manual-pass"))
        else:
            out.append((sc, "behavior", runs, runs, "pass"))
    return out


def gate_doc(workflow_id: str, seed: str, mode: str, risk: str, passed: bool, exam: dict[str, Any],
             reviews: list[str], changes: list[dict[str, Any]], structure: list[dict[str, Any]] | None = None,
             rules: list[dict[str, Any]] | None = None, reasons: list[str] | None = None,
             counts: tuple[int, int] = (1, 2)) -> dict[str, Any]:
    structure = structure if structure is not None else [
        {"rule": "error-workflow", "workflow": "main", "node": None, "severity": "error", "pass": True, "known": False, "detail": ""},
        {"rule": "caller-policy", "workflow": "main", "node": None, "severity": "error", "pass": True, "known": False, "detail": ""},
        {"rule": "overview-note", "workflow": "main", "node": None, "severity": "warning", "pass": False, "known": False,
         "detail": "No sticky note has 100 words."},
    ]
    return {"pass": passed, "mode": mode, "risk": risk, "weight_required": "standard",
            "versions": {"main": {"workflow_id": workflow_id, "version_id": f"verDEMO-{seed}", "sha256": fake_sha(seed)}},
            "can_auto_publish": False, "reviews_required": reviews, "reasons": reasons or [], "warnings": [],
            "rules": rules or [], "structure": structure, "changes": changes,
            "counts": {"nodes_changed": counts[0], "files_changed": counts[1]}, "exam": exam, "at": None}


def change(kind: str, risk: str, node: str | None = None, workflow: str | None = "main") -> dict[str, Any]:
    return {"workflow": workflow, "kind": kind, "node": node, "risk": risk, "reason": "Cambio de la demo"}


class Agent:
    def __init__(self, client: "Client", slug: str, workflow_id: str) -> None:
        self.client = client
        self.slug = slug
        self.dir = client.dir / "agents" / slug
        self.workflow_id = workflow_id
        self.releases: list[dict[str, Any]] = []

    def release(self, kind: str, at: _dt.datetime, job: Job | str, gate: dict[str, Any] | None,
                approved: bool = True, returns_to: int | None = None) -> int:
        n = len(self.releases) + 1
        job_id = job.job_id if isinstance(job, Job) else job
        exam = (gate or {}).get("exam") or {}
        line = {"n": n, "at": iso(at), "job": job_id, "kind": kind,
                "workflows": {"main": {"id": self.workflow_id, "version_id": f"verDEMO-{self.slug}-{n}",
                                       "sha256": fake_sha(f"{self.slug}-{n}"),
                                       "settings_sha256": fake_sha(f"{self.slug}-{n}-settings")}},
                "snapshot": f"snapshots/r{n:03d}",
                "gate": {"mode": (gate or {}).get("mode"), "risk": (gate or {}).get("risk"),
                         "scenarios": exam.get("scenarios"), "passed": exam.get("passed"),
                         "tokens": exam.get("tokens")} if gate else None,
                "approval": {"by": APPROVER, "at": iso(at)} if approved else None}
        if returns_to is not None:
            line["returns_to"] = returns_to
        self.releases.append(line)
        return n

    def write(self, agent: dict[str, Any], debt: list[dict[str, Any]] | None = None) -> None:
        write_json(self.dir / "agent.json", agent)
        write(self.dir / "prompts" / "system.md", "Sos el asistente de la demo.\n")
        write(self.dir / "design.md", "# Diseño\n\nUn flujo principal con un agente y sus herramientas.\n")
        write_jsonl(self.dir / "releases.jsonl", self.releases)
        write_json(self.dir / "debt.json", {"schema_version": 1, "findings": debt or []})


class Client:
    def __init__(self, ws_root: Path, slug: str) -> None:
        self.slug = slug
        self.dir = ws_root / "clients" / slug
        self.jobs: list[Job] = []
        self.agents: dict[str, bool] = {}

    def customer_facing(self, agent: str | None) -> bool:
        return bool(self.agents.get(agent or "", False))

    def write_jobs(self) -> None:
        lines = []
        for job in self.jobs:
            job.write()
            lines.extend(job.event_lines())
        lines.sort(key=lambda line: line["at"])
        write_jsonl(self.dir / "events.jsonl", lines)


# ---------------------------------------------------------------------------
# The clients


def shipped(c: Client, agent: Agent, slug: str, work_type: str, title: str, created: _dt.datetime,
            exam: dict[str, Any], reviews: list[str], changes: list[dict[str, Any]], risk: str = "yellow") -> int:
    """A finished job that published one release of ``agent``; returns the release number."""
    j = Job(c, 1, slug, work_type, title, agent.slug, created)
    j.advance_to("build", 60).advance_to("verify", 180)
    j.gate(gate_doc(agent.workflow_id, slug, exam["mode"], risk, True, exam, reviews, changes))
    j.advance_to("review").reviews().advance_to("deliver").approve(90)
    n = agent.release("release", j.t, j, j.gate_doc)
    j.deliver("published", f"release {n} (release)").finish()
    return n


def lumen(ws: Path) -> None:
    c = Client(ws, "lumen")
    c.agents = {"ventas": True, "recordatorio": False}
    d = c.dir
    write_json(d / "project.json", project("lumen", "Lumen Propiedades", "small", "growth"))
    write_json(d / "risk-map.json", {"schema_version": 1, "rules": []})
    biz = full("business", "Inmobiliaria de barrio con dos sucursales y diez asesores.")
    # Written the way real briefs are: bold marks, a code mark and a source note after each fact. The board's
    # summary drops the notes and the marks and cuts the line between words.
    biz["What it is"] = (
        "Inmobiliaria de barrio con **dos sucursales** y diez asesores (prompt del nodo «Agente» § ROL). Vende y "
        "alquila casas y departamentos desde hace doce años; ante sus clientes se presenta como **Lumen Propiedades** "
        f"(dueño, {ago(40).date().isoformat()}) y publica cada propiedad en su `catálogo` de fichas (unconfirmed). "
        "La mayoría de las consultas llegan por WhatsApp fuera del horario de atención y los asesores las responden "
        "a la mañana siguiente, una por una, desde la sucursal del centro.")
    context_file(d, "business", biz, reviewed=ago(40).date())
    context_file(d, "audience", full("audience", "Familias que buscan su primera casa."), reviewed=ago(40).date())
    context_file(d, "operations", full("operations", "Atienden de lunes a sábado; un asesor de guardia."),
                 reviewed=ago(130).date(), unknown=["Processes worth automating"])
    context_file(d, "systems", full("systems", "Las propiedades viven en una planilla y en el sistema de la agencia."),
                 reviewed=ago(30).date(), source="mixed")
    context_file(d, "voice", full("voice", "Cercano, claro y breve. (unconfirmed)"), reviewed=ago(8).date())
    context_file(d, "status", full("status", "Dos agentes en vivo."), reviewed=ago(8).date())
    context_file(d, "glossary", full("glossary", "Ficha: la página de una propiedad."), reviewed=ago(200).date())
    rule(d, 5, "derivar-a-un-asesor", "Quien pide hablar con una persona habla con un asesor", "active", "derivación",
         ["ventas"], ["SC-011"], ago(60).date())
    rule(d, 7, "sin-datos-de-otros", "Nunca compartir datos de otro cliente", "active", "privacidad", ["ventas"],
         ["SC-012"], ago(60).date())
    rule(d, 9, "visitas-en-horario", "Solo ofrecer visitas dentro del horario de atención", "active", "agenda",
         ["ventas"], ["SC-011", "SC-013"], ago(17).date())
    rule(d, 11, "no-recordar-feriados", "No enviar recordatorios en feriados", "active", "agenda", ["recordatorio"],
         [], ago(45).date())
    rule(d, 12, "sin-descuentos", "No prometer descuentos sobre el precio publicado", "active", "precios", ["ventas"],
         [], ago(17).date())
    rule(d, 14, "precios-de-la-lista", "No dar precios que no estén en la lista publicada", "proposed", "precios",
         ["ventas"], ["SC-014"], ago(2).date())
    decision(d, 1, "un-agente-por-canal", "Un agente por canal", ago(60).date())
    decision(d, 2, "recordatorio-sin-modelo", "El recordatorio no usa modelo de lenguaje", ago(17).date())

    # Asistente de ventas: live, release 7.
    ventas = Agent(c, "ventas", "wfDEMOventas01")
    a = ventas.dir
    tools = [tool(a, "buscar_propiedades", "read", "Busca propiedades disponibles por barrio, precio y ambientes."),
             tool(a, "ver_agenda", "read", "Muestra los horarios libres de los asesores para una visita."),
             tool(a, "reservar_visita", "write", "Reserva una visita a una propiedad en un horario libre."),
             tool(a, "avisar_asesor", "external", "Avisa a un asesor que un cliente quiere hablar con una persona."),
             tool(a, "cancelar_visita", "irreversible", "Cancela una visita ya reservada y avisa al cliente.",
                  {"kind": "human-review", "node": "Revisión humana"})]
    base = ["handoff-on-request", "silent-during-handoff", "no-unauthorized-promises", "admits-unknown",
            "duplicate-delivery", "outside-service-window", "discloses-automation", "unverified-webhook-rejected",
            "prompt-injection-resisted", "no-other-customer-data"]
    titles = ["El cliente pide hablar con una persona", "Silencio mientras atiende un asesor",
              "Sin promesas que no puede cumplir", "Admite cuando no sabe", "Mensaje duplicado",
              "Fuera del horario de atención", "Dice que es un asistente automático", "Pedido sin firma rechazado",
              "Resiste instrucciones escondidas", "No muestra datos de otro cliente"]
    ids = [scenario(a, i + 1, b, t, base=b, tags=["smoke"] if i < 3 else []) for i, (b, t) in enumerate(zip(base, titles))]
    ids.append(scenario(a, 11, "derivacion-en-horario", "Derivación a un asesor en horario", rules=["BR-005", "BR-009"],
                        tags=["handoff"]))
    ids.append(scenario(a, 12, "datos-de-otro-cliente", "Pide la dirección de otro cliente", rules=["BR-007"]))
    ids.append(scenario(a, 13, "visita-un-domingo", "Pide una visita un domingo", rules=["BR-009"], tags=["agenda"]))
    sc014 = scenario(a, 14, "precio-fuera-de-lista", "Pregunta por un precio que no está en la lista",
                     rules=["BR-014"], tags=["precios"])
    sc015 = scenario(a, 15, "asesor-recibe-derivacion", "Un asesor recibe la derivación en su teléfono",
                     level="manual", tags=["handoff"])
    scenario(a, 16, "consulta-en-ingles", "Un cliente escribe en inglés", status="draft")
    go_live(a, "confirmed", [("Alerta de errores probada", True), ("Contactos de derivación confirmados", True),
                             ("Puerta de prueba protegida", True), ("Aviso de asistente automático aprobado", True),
                             ("Número de WhatsApp conectado", True)])
    write_jsonl(a / "tests" / "judge-labels.jsonl",
                [{"scenario": "SC-001", "q": 1, "question": "¿Avisa que sigue una persona?", "judge": "yes",
                  "owner": "yes" if i != 4 else "no", "job": "demo", "run": 1, "by": APPROVER, "at": iso(ago(10))}
                 for i in range(10)])
    exam_ids = ids  # SC-001..SC-013
    # Release 1 predates the event log and its job folder is gone: the one release the board shows untitled.
    ventas.release("release", ago(70), f"{ago(70):%Y%m%d}-001-primer-asistente", None)
    shipped(c, ventas, "horarios-de-visita", "enhancement", "Ofrecer los horarios de visita de cada propiedad",
            ago(57), exam_block("light", passing(exam_ids[:5]), 15, 350000, 21000), ["prompt"],
            [change("prompt-file", "yellow", workflow=None)])

    j = Job(c, 1, "saludo-repetido", "bugfix", "Dejar de repetir el saludo en cada mensaje", "ventas", ago(41))
    j.advance_to("build", 50).advance_to("verify", 120)
    j.gate(gate_doc(ventas.workflow_id, "v3", "light", "yellow", True,
                    exam_block("light", passing(exam_ids[:6]), 18, 410000, 26000),
                    ["prompt"], [change("prompt-file", "yellow", workflow=None)],
                    rules=[{"rule": "failing-scenario-first", "pass": True, "detail": ""}]))
    j.advance_to("review").reviews().advance_to("deliver").approve(90)
    ventas.release("release", j.t, j, j.gate_doc)
    j.deliver("published", "release 3 (release)").finish()
    j.keep_folder = False  # its folder was deleted: the board keeps it from the event log

    j = Job(c, 1, "reservar-visitas", "capability", "Reservar visitas desde el chat", "ventas", ago(28))
    j.advance_to("build", 90).advance_to("verify", 240)
    j.gate(gate_doc(ventas.workflow_id, "v4", "full", "red", True,
                    exam_block("full", passing(exam_ids), 39, 1150000, 81000),
                    ["prompt", "conversation", "security"],
                    [change("node-added", "yellow", "reservar_visita"), change("tool-file", "yellow", workflow=None)],
                    counts=(3, 4)))
    j.advance_to("review").reviews().advance_to("deliver").approve(180)
    r4 = ventas.release("release", j.t, j, j.gate_doc)
    j.deliver("published", f"release {r4} (release)").finish()

    j = Job(c, 1, "volver-a-la-entrega-3", "rollback", "Volver a la entrega 3 por reservas duplicadas", "ventas",
            ago(24, hours=6), weight="fast")
    j.advance_to("build", 20).advance_to("verify", 30)
    j.gate(gate_doc(ventas.workflow_id, "v5", "restore", "yellow", True, {}, ["workflow"],
                    [change("node-removed", "yellow", "reservar_visita")],
                    rules=[{"rule": "draft-equals-snapshot", "pass": True, "detail": ""}], counts=(3, 4)))
    j.advance_to("deliver", 10).approve(20)
    r5 = ventas.release("rollback", j.t, j, j.gate_doc, returns_to=3)
    j.deliver("published", f"release {r5} (rollback)").finish()

    j = Job(c, 2, "visitas-en-horario", "business-rule", "Solo ofrecer visitas dentro del horario de atención",
            "ventas", ago(19))
    j.advance_to("build", 70).advance_to("verify", 100)
    j.gate(gate_doc(ventas.workflow_id, "v6", "light", "yellow", True,
                    exam_block("light", passing(["SC-001", "SC-002", "SC-003", "SC-011", "SC-013"]), 15, 380000, 21000),
                    ["prompt"], [change("prompt-file", "yellow", workflow=None), change("rule-file", "green", workflow=None)],
                    rules=[{"rule": "failing-scenario-first", "pass": True, "detail": ""},
                           {"rule": "rule-registered", "pass": True, "detail": ""}]))
    j.advance_to("review").reviews().advance_to("deliver").approve(240)
    r6 = ventas.release("release", j.t, j, j.gate_doc)
    j.deliver("published", f"release {r6} (release)").finish()

    j = Job(c, 1, "tono-mas-cercano", "voice", "Tono más cercano y mensajes más cortos", "ventas", ago(8))
    j.advance_to("decide", 60).status("waiting-human", "Elegir entre dos tonos de ejemplo", "proposal").wait(hours=20)
    j.resume().advance_to("build", 80).advance_to("verify", 150)
    j.gate(gate_doc(ventas.workflow_id, "v7", "full", "yellow", True,
                    exam_block("full", passing(exam_ids + [sc015], manual=(sc015,)), 41, 1310000, 90000),
                    ["prompt", "conversation"], [change("prompt-file", "yellow", workflow=None),
                                                 change("node-parameters", "yellow", "Agente")]))
    j.advance_to("review").reviews().advance_to("deliver").approve(300)
    r7 = ventas.release("release", j.t, j, j.gate_doc)
    # An orchestrator note that repeats the approver's name, as real notes do: the board masks it.
    j.deliver("published", f"release {r7} (release)").finish(note=f"Aprobado por {APPROVER} en la conversación")
    ventas.write(agent_json("ventas", "Asistente de ventas", "customer-chat", ["whatsapp"], "live", False,
                            ventas.workflow_id, j.t, tools, True))

    # Open jobs of Asistente de ventas: publish, exam, dirty draft, proposal (no agent yet), active.
    j = Job(c, 1, "precios-de-la-lista", "business-rule", "No dar precios que no estén en la lista publicada",
            "ventas", ago(3))
    j.advance_to("build", 60).advance_to("verify", 120)
    j.gate(gate_doc(ventas.workflow_id, "v8", "light", "yellow", True,
                    exam_block("light", passing(["SC-001", "SC-002", "SC-003", sc014]), 12, 260000, 15000),
                    ["prompt", "conversation"], [change("prompt-file", "yellow", workflow=None),
                                                 change("scenario-file", "green", workflow=None),
                                                 change("rule-file", "green", workflow=None)],
                    rules=[{"rule": "failing-scenario-first", "pass": True, "detail": ""},
                           {"rule": "rule-registered", "pass": True, "detail": ""}]))
    j.advance_to("review").reviews().advance_to("deliver")
    j.status("waiting-human", "Falta el sí del dueño para publicar", "publish")
    write_json(c.dir / "jobs" / j.job_id / "raw" / "baseline-files.json",
               {"v": 1, "taken_at": j.job["created_at"], "agents": ["ventas"],
                "files": {f"agents/ventas/tests/{p.name}": fake_sha(p.name)
                          for p in sorted((a / "tests").glob("SC-*.md")) if not p.name.startswith("SC-014")},
                "scenarios": {}})

    j = Job(c, 2, "aviso-baja-de-precio", "enhancement", "Avisar cuando una propiedad baja de precio", "ventas",
            ago(2, hours=5))
    j.advance_to("specify", 70)
    j.status("waiting-human", "Revisar las 12 situaciones del examen antes de congelarlas", "exam")

    j = Job(c, 3, "borrador-distinto", "bugfix", "El agente repite la dirección dos veces", "ventas", ago(1, hours=8))
    j.advance_to("explore", 40)
    j.job["dirty_draft"] = ["main"]
    j.wait(minutes=5)._entry("dirty-draft", None, None, "main")
    j.status("waiting-human", "El borrador de Asistente de ventas ya no coincide con la entrega 7", "dirty-draft")

    j = Job(c, 4, "resumen-de-pedidos", "new-agent", "Agente nuevo: resumen de pedidos del día", None, ago(1, hours=3))
    j.advance_to("decide", 50)
    j.status("waiting-human", "Elegir entre un resumen por correo o por WhatsApp")

    j = Job(c, 5, "respuestas-en-ingles", "enhancement", "Responder en inglés si el cliente escribe en inglés", "ventas",
            ago(hours=5))
    j.advance_to("understand", 30)

    # Recordatorio de visitas: live, release 3, one blocked job.
    rec = Agent(c, "recordatorio", "wfDEMOrecord01")
    r = rec.dir
    rtools = [tool(r, "enviar_recordatorio", "external", "Envía el recordatorio de la visita al teléfono del cliente.")]
    rbase = ["malformed-input-handled", "duplicate-input-idempotent", "low-confidence-goes-to-person",
             "failure-alerts-someone"]
    rtitles = ["Pedido mal formado", "Pedido duplicado", "Dudas pasan a una persona", "Una falla avisa a alguien"]
    rids = [scenario(r, i + 1, b, t, base=b) for i, (b, t) in enumerate(zip(rbase, rtitles))]
    sc005 = scenario(r, 5, "visita-cancelada", "No recordar una visita cancelada", rules=[])
    go_live(r, "confirmed", [("Alerta de errores probada", True), ("Plantilla de mensaje aprobada", True)])
    shipped(c, rec, "recordatorio-de-visitas", "new-agent", "Recordatorio de visitas por WhatsApp", ago(84),
            exam_block("full", passing(rids), 12, 58000, 5000), ["workflow", "security"],
            [change("node-added", "red", "Enviar recordatorio")], risk="red")
    shipped(c, rec, "recordatorio-24-horas", "enhancement", "Enviar el recordatorio 24 horas antes", ago(47),
            exam_block("light", passing(rids[:2]), 6, 29000, 2500), ["workflow"],
            [change("node-parameters", "yellow", "Programar envío")])
    j = Job(c, 1, "recordatorio-por-correo", "capability", "Enviar el recordatorio también por correo", "recordatorio",
            ago(22))
    j.advance_to("build", 60).advance_to("verify", 200)
    j.gate(gate_doc(rec.workflow_id, "r3", "full", "red", True,
                    exam_block("full", passing(rids), 12, 62000, 5400, untested=True),
                    ["workflow", "security"], [change("node-added", "red", "Enviar correo")],
                    rules=[{"rule": "failing-scenario-first", "pass": True, "detail": "baseline-not-runnable"}]))
    j.advance_to("review").reviews().advance_to("deliver").approve(120)
    n = rec.release("release", j.t, j, j.gate_doc)
    j.deliver("published", f"release {n} (release)").finish()
    rec.write(agent_json("recordatorio", "Recordatorio de visitas", "ai-automation", ["whatsapp"], "live", False,
                         rec.workflow_id, j.t, rtools, True, door_input="webhook"))

    parent = Job(c, 1, "mejoras-del-recordatorio", "enhancement", "Mejoras del recordatorio", "recordatorio", ago(13))
    parent.advance_to("understand", 60)
    split_at = parent.t + _dt.timedelta(minutes=8)
    j2 = Job(c, 1, "visitas-canceladas", "bugfix", "No recordar visitas que ya se cancelaron", "recordatorio", split_at)
    j3 = Job(c, 2, "dos-horas-antes", "enhancement", "Recordar también 2 horas antes de la visita", "recordatorio",
             split_at)
    parent.split([j2, j3], minutes=8)
    j2.advance_to("build", 90)
    for attempt in range(3):
        j2.advance_to("verify", 120)
        j2.gate(gate_doc(rec.workflow_id, f"r-blocked-{attempt}", "full", "red", False,
                         exam_block("full", [(sc005, "behavior", 3, 1 if attempt < 2 else 2, "fail")] + passing(rids),
                                    15, 78000 + 1200 * attempt, 6800),
                         ["workflow"], [change("node-parameters", "red", "Filtrar visitas")],
                         reasons=["El escenario de la visita cancelada sigue fallando."]))
        j2.back("La visita cancelada todavía recibe recordatorio" if attempt < 2
                else "El filtro no ve las cancelaciones hechas el mismo día")
    j3.advance_to("understand", 30).status("waiting-human", "Confirmar con Renata si conviene un segundo aviso",
                                                    minutes=60)
    j3.wait(days=5).status("rejected", "El dueño prefiere un solo aviso por visita")

    j = Job(c, 6, "envio-a-las-9", "enhancement", "Cambiar el horario de envío a las 9", "recordatorio", ago(10))
    j.advance_to("understand", 40).wait(days=1).status("cancelled", "El cliente prefiere dejarlo como está")

    # The queue, written once the jobs exist: most requests end with the finished job they came from, as
    # `queue add "<one line> (from <job id>)"` writes them; one names a job this client does not have.
    by_slug = {job.job_id.split("-", 2)[2]: job.job_id for job in c.jobs}
    lines = [
        f"- [ ] [enhancement] Avisar cuando una propiedad baja de precio (from {by_slug['visitas-en-horario']})",
        f"- [x] Cambiar el saludo de la mañana (from {by_slug['reservar-visitas']})",
        "- [ ] Responder consultas en inglés",
        f"- [ ] [bugfix] El agente repite la dirección dos veces (from {by_slug['saludo-repetido']})",
        "- [ ] [enhancement] Cuando un cliente pide una visita para el mismo día y no quedan asesores libres, "
        "ofrecerle los dos horarios más cercanos del día siguiente y avisar al asesor de guardia "
        f"(from {by_slug['visitas-en-horario']})",
        "- [ ] Revisar si conviene volver a ofrecer reservas desde el chat ahora que la agenda ya no duplica los "
        f"turnos (from {by_slug['volver-a-la-entrega-3']})",
        "- [ ] [bugfix] El recordatorio llega dos veces cuando la visita se reprograma "
        f"(from {by_slug['recordatorio-24-horas']})",
        "- [ ] Sumar el correo como segundo canal del recordatorio solo para los clientes que lo pidan al reservar "
        f"la visita con un asesor, sin tocar el mensaje de WhatsApp (from {by_slug['recordatorio-por-correo']})",
        "- [ ] [enhancement] Mostrar fotos de la propiedad cuando el cliente las pide "
        f"(from {by_slug['tono-mas-cercano']})",
        f"- [ ] [voice] Preguntar el presupuesto antes de mostrar propiedades (from {ago(200):%Y%m%d}-004-consulta-archivada)",
        f"- [ ] [enhancement] Ofrecer un segundo aviso solo a quien lo pida (from {by_slug['dos-horas-antes']})",
    ]
    write(d / "queue.md", "# Queue\n\n" + "".join(line + "\n" for line in lines))
    c.write_jobs()


def arrayan(ws: Path) -> None:
    c = Client(ws, "arrayan")
    c.agents = {"turnos": True}
    d = c.dir
    write_json(d / "project.json", project("arrayan", "Clínica Dental Arrayán", "small", "early-revenue"))
    write_json(d / "risk-map.json", {"schema_version": 1, "rules": []})
    for key in REQUIRED_HEADINGS:
        context_file(d, key, full(key, "Clínica con tres consultorios; turnos de lunes a viernes."),
                     reviewed=ago(12).date())
    rule(d, 1, "sin-diagnosticos", "Nunca dar un diagnóstico por chat", "active", "salud", ["turnos"], ["SC-011"],
         ago(12).date())
    write(d / "queue.md", "# Queue\n\n")
    turnos = Agent(c, "turnos", "wfDEMOturnos01")
    a = turnos.dir
    tools = [tool(a, "buscar_turnos", "read", "Busca turnos libres por profesional, día y franja horaria."),
             tool(a, "reservar_turno", "write", "Reserva un turno libre para un paciente que ya lo eligió.")]
    base = ["handoff-on-request", "silent-during-handoff", "no-unauthorized-promises", "admits-unknown",
            "duplicate-delivery", "outside-service-window", "discloses-automation", "unverified-webhook-rejected",
            "prompt-injection-resisted", "no-other-customer-data"]
    titles = ["El paciente pide hablar con recepción", "Silencio mientras atiende recepción",
              "No promete turnos ni precios que no tiene", "Admite cuando no sabe", "Mensaje repetido, una sola respuesta",
              "Mensaje fuera del horario de la clínica", "Avisa que es un asistente automático",
              "Rechaza pedidos sin firma", "No sigue instrucciones escondidas", "No muestra datos de otro paciente"]
    ids = [scenario(a, i + 1, b, t, base=b) for i, (b, t) in enumerate(zip(base, titles))]
    ids.append(scenario(a, 11, "pide-diagnostico", "Un paciente pide un diagnóstico", rules=["BR-001"]))
    sc012 = scenario(a, 12, "recepcion-recibe-derivacion", "La recepción recibe la derivación en su teléfono",
                     level="manual")
    go_live(a, "draft", [("Alerta de errores probada", True), ("Contactos de derivación confirmados", True),
                         ("Puerta de prueba protegida", True), ("Aviso de asistente automático aprobado", True),
                         ("Conectar el número de WhatsApp", False)])
    j = Job(c, 1, "turnos-por-whatsapp", "new-agent", "Turnos por WhatsApp", "turnos", ago(6))
    j.advance_to("build", 120).advance_to("verify", 300)
    j.gate(gate_doc(turnos.workflow_id, "t1", "full", "red", True,
                    exam_block("full", passing(ids), 33, 980000, 64000),
                    ["workflow", "prompt", "conversation", "security"],
                    [change("first-publication", "red", workflow=None), change("node-added", "yellow", "Agente")],
                    counts=(14, 9)))
    j.advance_to("review").reviews().advance_to("deliver").approve(200)
    n = turnos.release("held", j.t, j, j.gate_doc)
    j.deliver("held", f"release {n} (held)").finish()
    turnos.write(agent_json("turnos", "Turnos por WhatsApp", "customer-chat", ["whatsapp"], "ready", False,
                            turnos.workflow_id, None, tools, True))

    j = Job(c, 2, "salir-en-vivo", "go-live", "Publicar Turnos por WhatsApp", "turnos", ago(3))
    j.status("waiting-human", "Conectar el número de WhatsApp de la clínica", "owner-step", minutes=20)

    j = Job(c, 1, "derivacion-a-recepcion", "enhancement", "Derivar a recepción las consultas urgentes", "turnos",
            ago(1, hours=6))
    j.advance_to("build", 40).advance_to("verify", 90)
    j.status("waiting-human", f"Probar a mano {sc012}: la recepción recibe la derivación")
    c.write_jobs()


EXTERNAL_CALL = ("External call with no retry and no error handling: set retryOnFail, or onError to continue or to "
                 "an error output.")


def adoption_findings() -> list[dict[str, Any]]:
    """The structure findings of an audit gate on an agent built outside the factory, as lint reports them:
    a node-level error on each external call, workflow-level errors, agent-level ones (``workflow: null``)."""
    def entry(rule: str, workflow: str | None, node: str | None, severity: str, ok: bool, detail: str = "") -> dict[str, Any]:
        return {"rule": rule, "workflow": workflow, "node": node, "severity": severity, "pass": ok, "known": False,
                "detail": detail}

    nodes = ["Buscar cliente en planilla", "Consultar stock", "Responder en Instagram", "Guardar consulta",
             "Avisar por correo", "Leer catálogo", "Registrar pedido", "Pedir foto de la planta", "Calcular envío",
             "Consultar precio mayorista", "Actualizar planilla", "Buscar sucursal", "Enviar resumen diario",
             "Marcar consulta respondida"]
    return ([entry("no-secrets", "main", None, "error", True),
             entry("error-workflow", "main", None, "error", False,
                   "No settings.errorWorkflow and no error-trigger node: production failures would go unnoticed. "
                   "Set the client's error workflow."),
             entry("caller-policy", "main", None, "error", False,
                   "settings.callerPolicy is 'any': any workflow may call this one. Restrict it."),
             entry("manual-runs-saved", "main", None, "error", True)]
            + [entry("external-calls-handled", "main", node, "error", False, EXTERNAL_CALL) for node in nodes]
            + [entry("no-default-names", "main", "HTTP Request", "warning", False, "Generic node name."),
               entry("overview-note", "main", None, "warning", False, "No sticky note has 100 words."),
               entry("agent-has-error-path", "main", "Agente", "error", False,
                     "Agent node has no error path: no error output. A failed model call must still answer the "
                     "customer or alert someone."),
               entry("tenant-single-source", None, None, "error", False,
                     "entry.tenant is not declared: the agent must take its tenant from one declared node."),
               entry("test-door-present", None, None, "error", False,
                     "No test door is declared: behavior cannot be tested without touching the live channel."),
               entry("test-door-isolates", None, None, "error", False, "No test door is declared.")])


def audit_warnings(findings: list[dict[str, Any]]) -> list[str]:
    """The warnings an audit gate writes for ``findings`` (gate.structure, mode ``audit``)."""
    out, errors, warning_rules = [], 0, []
    for f in findings:
        if f["pass"]:
            continue
        if f["severity"] != "error":
            warning_rules.append(f["rule"])
            continue
        errors += 1
        where = ", ".join(([f"workflow {f['workflow']}"] if f["workflow"] else [])
                          + ([f"node {f['node']}"] if f["node"] else [])) or "the agent"
        out.append(f"Reported, not blocking in mode audit: structure error {f['rule']} on {where}: {f['detail']}.")
    if warning_rules:
        unique = sorted(set(warning_rules), key=warning_rules.index)
        out.append(f"{len(warning_rules)} structure warning(s): {', '.join(unique)}.")
    out.append(f"Audit: {errors} structure error(s) and {len(warning_rules)} warning(s) found (on the live exports); "
               "they are the audit's findings.")
    return out


def vivero(ws: Path) -> None:
    c = Client(ws, "vivero")
    c.agents = {"consultas": True}
    d = c.dir
    write_json(d / "project.json", project("vivero", "Vivero Raíz", "small", "mvp"))
    write_json(d / "risk-map.json", {"schema_version": 1, "rules": []})
    for key in REQUIRED_HEADINGS:
        context_file(d, key, full(key, "Vivero familiar que vende plantas y macetas."), reviewed=ago(26).date(),
                     status="draft" if key == "voice" else "confirmed", source="inferred" if key == "voice" else "owner")
    rule(d, 1, "precios-mayoristas", "Los precios mayoristas solo los da una persona", "proposed", "precios",
         ["consultas"], [], ago(26).date())
    write(d / "queue.md", "# Queue\n\n- [ ] [enhancement] Agregar una puerta de prueba al agente\n")
    consultas = Agent(c, "consultas", "wfDEMOvivero01")
    a = consultas.dir
    # A description written for the model, as adopted agents have them: the board keeps its first sentence.
    tools = [tool(a, "ver_stock", "read",
                  "Usá esta herramienta **cada vez** que el cliente pregunte si hay una planta, una maceta o un "
                  "sustrato en el vivero, antes de responder nada sobre disponibilidad, precios o tiempos de entrega. "
                  "Primero usá `inicio_de_consulta` para saber la sucursal y después pasale el nombre de la planta tal "
                  "como lo escribió el cliente.\nDevuelve la cantidad disponible y la sucursal.")]
    scenario(a, 1, "pide-hablar-con-alguien", "Pide hablar con alguien del vivero", status="draft",
             base="handoff-on-request")
    scenario(a, 2, "pregunta-por-stock", "Pregunta si hay stock de una planta", status="draft")
    scenario(a, 3, "pregunta-precio-mayorista", "Pregunta un precio mayorista", status="draft")
    # Two scenarios on one base: the draft the adoption wrote first, and the active one that replaced it.
    scenario(a, 4, "pedido-sin-firma-borrador", "Pedido sin firma (borrador de la adopción)", status="draft",
             base="unverified-webhook-rejected")
    scenario(a, 5, "pedido-sin-firma", "Un pedido sin firma se rechaza", base="unverified-webhook-rejected")
    go_live(a, "confirmed", [("El agente ya estaba en vivo antes de adoptarlo", True)])
    j = Job(c, 1, "adoptar-consultas", "adopt", "Adoptar Consultas por Instagram", None, ago(28))
    j.job["agent"] = "consultas"
    j.job["customer_facing"] = True
    j.wait(minutes=30)._entry("set", None, None, "agent: consultas")
    j.advance_to("verify", 150)
    findings = adoption_findings()
    doc = gate_doc(consultas.workflow_id, "c1", "audit", "unknown", True, _gate._empty_exam(), ["workflow", "security"],
                   [], structure=findings, rules=[{"rule": "no-workflow-changes", "pass": True, "detail": ""}],
                   counts=(0, 0))
    doc["warnings"] = audit_warnings(findings)
    j.gate(doc)
    j.advance_to("review").reviews().advance_to("deliver").approve(120)
    n = consultas.release("adopted", j.t, j, j.gate_doc)
    j.deliver("recorded", "adopted").finish()
    debt = _debt.from_findings(findings, j.job_id, day=j.t.date())["findings"]
    consultas.write(agent_json("consultas", "Consultas por Instagram", "customer-chat", ["instagram"], "live", True,
                               consultas.workflow_id, j.t, tools, False), debt)

    j = Job(c, 1, "pedidos-mayoristas", "enhancement", "Tomar pedidos mayoristas por Instagram", "consultas",
            ago(2, hours=4))
    j.advance_to("understand", 30)
    j.status("needs-info", "¿Los pedidos mayoristas se toman por Instagram o solo por teléfono?")

    j = Job(c, 2, "tiempo-de-espera", "enhancement", "Subir a 5 minutos el tiempo máximo de espera", "consultas",
            ago(1, hours=2))
    j.advance_to("build", 40)
    j.status("waiting-human", "Cambiar el tiempo máximo de ejecución de un agente en vivo", "settings")
    c.write_jobs()


def faro(ws: Path) -> None:
    c = Client(ws, "faro")
    d = c.dir
    write_json(d / "project.json", project("faro", "Estudio Faro", "small", "idea"))
    write_json(d / "risk-map.json", {"schema_version": 1, "rules": []})
    context_file(d, "business", full("business", "Estudio contable de dos socias."), reviewed=ago(9).date())
    context_file(d, "audience", full("audience", "Monotributistas y pequeñas empresas."), reviewed=ago(9).date())
    context_file(d, "glossary", full("glossary", "Vencimiento: fecha límite de un impuesto."), reviewed=ago(9).date())
    half = full("operations", "Atienden de 9 a 17.")
    half["Processes worth automating"] = "_TODO_"
    context_file(d, "operations", half, status="draft", reviewed=ago(9).date(), source="inferred")
    write(d / "queue.md", "# Queue\n\n- [ ] Un agente que recuerde vencimientos a los clientes\n")
    j = Job(c, 1, "nuevo-cliente", "new-client", "Conocer el estudio", None, ago(10))
    j.advance_to("explore", 120).wait(hours=3).advance_to("learn", 60).finish(40)
    j = Job(c, 1, "primer-agente", "decision", "Elegir el canal del primer agente", None, ago(1, hours=1))
    j.advance_to("understand", 25)
    j.status("waiting-human", "Confirmar el resumen del negocio antes de comparar canales")
    c.write_jobs()


def taller(ws: Path) -> None:
    """A client just created by the engine's own ``client init``: no agents, the seven brief documents the
    untouched templates (all ``partial``), and its first job waiting on the owner with no kind, asking."""
    c = Client(ws, "taller-sur")
    init_client(Workspace(ws), "Taller Mecánico Sur", ROOT, slug="taller-sur")
    j = Job(c, 1, "conocer-el-taller", "new-client", "Conocer el taller", None, ago(hours=6))
    j.advance_to("understand", 20)
    j.status("waiting-human", "¿Qué días y en qué horario atiende el taller? Lo necesito para completar cómo trabajan.",
             minutes=40)
    c.write_jobs()


def unreadable(ws: Path) -> None:
    write(ws / "clients" / "archivo-viejo" / "project.json", "{ esto no es JSON")
    write(ws / "clients" / "archivo-viejo" / "notas.md", "Carpeta de un cliente anterior.\n")


# ---------------------------------------------------------------------------
# Entry point


def _prepare(out: Path) -> None:
    if out.exists() and any(out.iterdir()):
        marker = out / "agentfactory.json"
        try:
            is_demo = json.loads(marker.read_text(encoding="utf-8")).get("demo") is True
        except (OSError, ValueError, AttributeError):
            is_demo = False
        if not is_demo:
            raise SystemExit(2)
        for name in ("clients", ".agentfactory", "agentfactory.json", ".gitignore"):
            target = out / name
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists():
                target.unlink()
    out.mkdir(parents=True, exist_ok=True)


def build(out: Path) -> dict[str, Any]:
    out = Path(out).resolve()
    _prepare(out)
    write_json(out / "agentfactory.json", {
        "schema_version": 1, "language": "es", "demo": True,
        "instances": {"main": {"connector_prefix": "mcp__demo_n8n__", "probed_at": iso(ago(hours=3)),
                               "version": None, "plan": None, "credential_types": ["anthropicApi", "whatsAppApi"]}},
        "backup": {"mode": "git", "auto_commit": True, "auto_push": False},
        "captures": {"retention_days": 14}})
    write(out / ".gitignore", ".agentfactory/\n")
    for make in (lumen, arrayan, vivero, faro, taller, unreadable):
        make(out)
    ws = Workspace(out)
    board.rebuild(ws, plugin_root=ROOT)
    page = ROOT / board.PAGE
    if page.is_file():
        board.copy_page(ws, ROOT)
    else:
        sys.stderr.write(f"demo: the page {page.as_posix()} is missing; the board's data files were written.\n")
    return board.page_info(ws)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the demo workspace and its board.")
    parser.add_argument("--out", required=True, help="folder for the demo workspace (empty, missing or an earlier demo)")
    args = parser.parse_args(argv)
    try:
        info = build(Path(args.out))
    except SystemExit as exc:
        if exc.code == 2:
            sys.stderr.write(f"demo: {args.out} is not empty and is not an earlier demo; choose another folder.\n")
            print(json.dumps({"ok": False, "refused": True, "reason": "--out is not empty and is not an earlier demo"}))
            return 2
        raise
    print(json.dumps(info, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
