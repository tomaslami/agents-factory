"""The board: small derived files that a static page reads (SPEC section 16).

The CLI is the only writer of job state, so the CLI also keeps the board
current. After a state change it rewrites a few files under
``<workspace>/.agentfactory/board/``; ``dashboard/index.html`` reads them with
``<script>`` tags from a ``file://`` page. Nothing here calls n8n or reads a
capture.

* **A view, never a source.** Everything is derived from the client folders;
  :func:`rebuild` recreates all of it.
* **Best effort.** :func:`after_command` never raises: a failure prints
  ``agentfactory: board not updated: ...`` on stderr and changes nothing else.
* **Allow-list.** Payloads are built field by field. No client file is copied
  whole and no key is passed through because it happened to be there.
* **Redaction.** Free text passes through :func:`redact`.

Files: ``version.js``, ``workspace.js``, ``c/<client>/state.js``,
``c/<client>/a/<agent>.js``, ``c/<client>/w/<YYYY>-W<WW>.js``. Each is one
function call whose arguments are JSON (``ensure_ascii=True``).

API: :func:`redact`, :func:`update`, :func:`rebuild`, :func:`ensure`,
:func:`after_command`, :func:`mark_job_saved`, :func:`read_call`,
:func:`render_call`.
"""

from __future__ import annotations

import contextlib
import contextvars
import datetime as _dt
import json
import os
import re
import shutil
import sys
import time
import uuid
import webbrowser
from pathlib import Path
from typing import Any, Iterable

from . import context as _context
from . import frontmatter, markdown, people, scan
from . import jobs as _jobs
from .errors import AFError, Refused
from .lock import FileLock, LockHeld
from .util import parse_iso, posix, read_json, read_jsonl, read_text, utc_now, utc_now_iso

SCHEMA = 1
MASK = "•••"
MAX_TEXT = 400
SUMMARY_CHARS = 280
TOOL_SUMMARY_CHARS = 160
EVENTS_SHOWN = 60
RELEASES_SHOWN = 100
CHANGES_SHOWN = 200
BOARD_DIR = "board"
LOCK_FILE = "board.lock"
LOCK_WAIT_SECONDS = 2.0
REPLACE_RETRY_SECONDS = 1.0
PAGE = Path("dashboard") / "index.html"

TERMINAL = ("done", "cancelled", "rejected", "split")
WAITING = ("needs-info", "waiting-human", "blocked")
OPEN_STATUSES = ("active",) + WAITING
CONTEXT_TYPES = _context.CONTEXT_TYPES
BRIEF_OPEN = ("draft", "stale", "partial", "missing")
#: History events whose note the board never shows: approvals name the approver, and a gate
#: note is an engine sentence that may hold a workflow id.
SILENT_NOTES = ("approved", "settings-approved", "gate")
URL = scan.URL
WEEK_FILE = re.compile(r"^(\d{4}-W\d{2})\.js$")
#: What ends a text the board cut (SPEC 16.2): the cut falls between words, and the text with it fits.
ELLIPSIS = "…"
#: Left at the end of a cut text, these are dropped before the ellipsis.
CUT_TRAILING = " \t\r\n,;:-–—(«\"'"
#: Markdown that the board's one-line texts drop: links keep their words, emphasis and code marks go.
MD_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
MD_EMPHASIS = re.compile(r"(?<![\w*_])[*_]{1,3}(?=[^\s*_])|(?<=[^\s*_])[*_]{1,3}(?![\w*_])")
MD_LINE_MARK = re.compile(r"^\s*(?:#{1,6}\s+|[-*+]\s+|>\s*|\d+[.)]\s+)")
#: A source note in a brief: every parenthesised group (the document's own status is shown elsewhere).
SOURCE_NOTE = re.compile(r"\s*\([^()]*\)")
SPACE_BEFORE_PUNCTUATION = re.compile(r"\s+([.,;:!?»”)\]])")
#: The end of a tool description's first sentence: a period and a space, or a semicolon and a space.
SENTENCE_END = re.compile(r"(?<=\.)\s|;\s")
#: The engine's origin note at the end of a queue line (PROTOCOL: ``queue add "<one line> (from <job id>)"``).
QUEUE_ORIGIN = re.compile(r"\s*\((?i:from)\s+(?P<id>\d{8}-\d{3,}-[a-z0-9]+(?:-[a-z0-9]+)*)\)\s*$")


class BoardError(Exception):
    """The board could not be written (the command that triggered it is not affected)."""


# ---------------------------------------------------------------------------
# Redaction and small readers


#: The approver names of the client whose board is being written (people.pattern), set by :func:`masking`.
_PEOPLE: contextvars.ContextVar[re.Pattern[str] | None] = contextvars.ContextVar("agentfactory_board_people",
                                                                                 default=None)


def _mask(text: str) -> str:
    """URLs, scan patterns (secrets, phones, e-mails) and, inside :func:`masking`, the approver names -> ``•••``."""
    text = scan.mask(text, MASK)
    names = _PEOPLE.get()
    return names.sub(MASK, text) if names is not None else text


def clip(text: str, limit: int) -> str:
    """``text`` within ``limit`` characters: when longer, cut at the last word boundary that fits and ended with
    ``…`` (ellipsis included in ``limit``). A single word longer than the room is cut where the room ends."""
    if len(text) <= limit:
        return text
    room = max(limit - len(ELLIPSIS), 0)
    head = text[:room]
    if head and not text[room].isspace() and not head[-1].isspace():
        space = max(head.rfind(" "), head.rfind("\n"), head.rfind("\t"))
        if space > 0:
            head = head[:space]
    head = head.rstrip(CUT_TRAILING) or text[:room]
    return head + ELLIPSIS


def redact(value: Any, limit: int = MAX_TEXT) -> str | None:
    """Free text for the board: :func:`_mask`, then :func:`clip` to ``limit``."""
    if value is None:
        return None
    return clip(_mask(value if isinstance(value, str) else str(value)), limit)


def unmark(text: str) -> str:
    """One line of Markdown as plain words: links keep their text; emphasis and code marks are dropped."""
    text = MD_LINK.sub(r"\1", text).replace("`", "")
    return MD_EMPHASIS.sub("", text)


def tidy(text: str) -> str:
    """Spaces collapsed, and no space left before punctuation."""
    return SPACE_BEFORE_PUNCTUATION.sub(r"\1", " ".join(text.split())).strip()


@contextlib.contextmanager
def masking(names: re.Pattern[str] | None) -> Any:
    """While a client's files are built, :func:`redact` also masks ``names`` (people.pattern of its approvers)."""
    token = _PEOPLE.set(names)
    try:
        yield
    finally:
        _PEOPLE.reset(token)


def _mentions(value: Any, names: re.Pattern[str] | None) -> bool:
    """Whether any string in ``value`` (a payload) still holds one of ``names``."""
    if names is None:
        return False
    if isinstance(value, str):
        return names.search(value) is not None
    if isinstance(value, dict):
        return any(_mentions(k, names) or _mentions(v, names) for k, v in value.items())
    if isinstance(value, list):
        return any(_mentions(item, names) for item in value)
    return False


def _text(value: Any, limit: int = MAX_TEXT) -> str | None:
    return redact(value, limit) if isinstance(value, str) else None


def _own_words(value: Any) -> str | None:
    """A reason or note without the engine's attempts-exhausted sentence: what the agent wrote, redacted."""
    if not isinstance(value, str):
        return None
    text = _jobs.EXHAUSTED_PATTERN.sub("", value, count=1).strip()
    return _text(text) if text else None


def _reason(job: dict[str, Any]) -> str | None:
    """``reason`` of a job: a split job's is null (its ``children`` say it), the engine's own words are dropped."""
    if job.get("status") == "split":
        return None
    return _own_words(job.get("status_reason"))


def _json(path: Path) -> Any:
    try:
        return read_json(path)
    except (OSError, ValueError):
        return None


def _obj(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _str(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _strs(value: Any) -> list[str]:
    return [v for v in _list(value) if isinstance(v, str)]


def _bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _seconds(value: float) -> float | int:
    value = round(value, 3)
    return int(value) if value == int(value) else value


def _tokens(value: Any) -> dict[str, Any]:
    value = _obj(value)
    return {"input": _int(value.get("input")), "output": _int(value.get("output")),
            "cache_read": _int(value.get("cache_read"))}


def _frontmatter(path: Path) -> tuple[dict[str, Any] | None, str] | None:
    """``(meta, body)`` of a Markdown file, ``None`` when it cannot be read."""
    try:
        text = read_text(path)
    except OSError:
        return None
    try:
        meta, body = frontmatter.parse(text)
    except frontmatter.FrontmatterError:
        return None, text
    return meta, body


def local_week(moment: Any) -> str | None:
    """ISO week ``YYYY-Www`` of a timestamp, in the machine's local time zone (SPEC 16.6)."""
    parsed = parse_iso(moment)
    if parsed is None:
        return None
    year, week, _ = parsed.astimezone().isocalendar()
    return f"{year:04d}-W{week:02d}"


# ---------------------------------------------------------------------------
# Data files


def render_call(name: str, *args: Any) -> bytes:
    body = ", ".join(json.dumps(a, ensure_ascii=True, separators=(",", ":")) for a in args)
    return f"{name}({body});\n".encode("ascii")


def read_call(path: Path, name: str) -> list[Any] | None:
    """The arguments of a board file ``name(...);``, or None when missing or unreadable."""
    try:
        text = Path(path).read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError):
        return None
    prefix = name + "("
    if not text.startswith(prefix) or not text.endswith(");"):
        return None
    try:
        args = json.loads("[" + text[len(prefix):-2] + "]")
    except ValueError:
        return None
    return args if isinstance(args, list) else None


def _payload(path: Path, name: str, index: int) -> dict[str, Any] | None:
    args = read_call(path, name)
    if not args or len(args) <= index or not isinstance(args[index], dict):
        return None
    return args[index]


def _same(old: dict[str, Any] | None, new: dict[str, Any]) -> bool:
    if old is None:
        return False
    strip = lambda d: {k: v for k, v in d.items() if k != "generated_at"}  # noqa: E731
    return strip(old) == strip(new)


def write_file(path: Path, data: bytes) -> None:
    """Atomic write; the replace is retried on ``PermissionError`` for about a second (a browser may hold it)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_bytes(data)
    deadline = time.monotonic() + REPLACE_RETRY_SECONDS
    while True:
        try:
            os.replace(tmp, path)
            return
        except PermissionError as exc:
            if time.monotonic() >= deadline:
                try:
                    tmp.unlink()
                except OSError:
                    pass
                raise BoardError(f"{posix(path)} is held by another program") from exc
            time.sleep(0.05)


def _remove(path: Path) -> None:
    try:
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()
    except OSError as exc:
        raise BoardError(f"could not remove {posix(path)}: {exc}") from exc


# ---------------------------------------------------------------------------
# Reading a client


class ClientData:
    """Everything the board derives from one client folder, read once per update."""

    def __init__(self, ws: Any, slug: str, templates: Path | None, types: list[str] | None,
                 day: _dt.date | None = None) -> None:
        from .project import load_project

        self.ws = ws
        self.slug = slug
        self.dir = ws.clients_dir / slug
        self.templates = templates
        self.types = types
        self.day = day
        self.project = load_project(self.dir)  # raises AFError when missing or invalid
        self.jobs = self._read_jobs()
        self.log_exists = (self.dir / "events.jsonl").is_file()
        self.events = self._read_events()
        self.records = self._read_records()
        self.rules = self._read_rules()
        self.agents = self._read_agents()
        #: Every approver name the folder records, as one pattern (people.py); masked in all board text.
        self.people = people.pattern(people.collect(self.dir, self.project, jobs=self.jobs, events=self.events))

    # -- raw reads ----------------------------------------------------------

    def _read_jobs(self) -> dict[str, dict[str, Any]]:
        jobs: dict[str, dict[str, Any]] = {}
        folder = self.dir / "jobs"
        if not folder.is_dir():
            return jobs
        for job_dir in sorted(folder.iterdir()):
            job = _json(job_dir / "job.json") if job_dir.is_dir() else None
            if isinstance(job, dict) and isinstance(job.get("id"), str):
                jobs[job["id"]] = job
        return jobs

    def _read_events(self) -> list[dict[str, Any]]:
        if self.log_exists:
            return [e for e in read_jsonl(self.dir / "events.jsonl") if isinstance(e, dict)]
        # No log: replay the histories of the job folders (the stage and status of each line are the job's last).
        from .events import event_line

        lines = []
        for job in self.jobs.values():
            for entry in _list(job.get("history")):
                if isinstance(entry, dict):
                    lines.append(event_line(self.slug, job, entry))
        lines.sort(key=lambda e: str(e.get("at") or ""))
        return lines

    def _read_records(self) -> dict[str, dict[str, Any]]:
        """Terminal records by job id: from the log, then backfilled from the job folders."""
        records: dict[str, dict[str, Any]] = {}
        for line in self.events:
            record = line.get("record")
            job = _obj(record).get("job") if isinstance(record, dict) else None
            if isinstance(job, dict) and isinstance(job.get("id"), str) and job.get("status") in TERMINAL:
                records[job["id"]] = record
        for job_id, job in self.jobs.items():
            if job.get("status") in TERMINAL and job_id not in records:
                gate = _obj(self.gate_doc(job_id))
                records[job_id] = {"job": job, "counts": gate.get("counts"), "exam": gate.get("exam")}
        return records

    def _read_rules(self) -> list[dict[str, Any]]:
        from .rules import list_rules

        out = [r for r in list_rules(self.dir) if isinstance(r.get("id"), str)]
        return sorted(out, key=lambda r: _id_number(r["id"]), reverse=True)

    def _read_agents(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        folder = self.dir / "agents"
        if not folder.is_dir():
            return out
        for agent_dir in sorted(folder.iterdir()):
            agent = _json(agent_dir / "agent.json") if agent_dir.is_dir() else None
            if isinstance(agent, dict):
                out[agent_dir.name] = agent
        return out

    def gate_doc(self, job_id: str) -> dict[str, Any] | None:
        doc = _json(self.dir / "jobs" / job_id / "gate.json")
        return doc if isinstance(doc, dict) else None

    def releases(self, agent: str | None) -> list[dict[str, Any]]:
        if not agent:
            return []
        return [r for r in read_jsonl(self.dir / "agents" / agent / "releases.jsonl") if isinstance(r, dict)]

    def job_facts(self, job_id: Any) -> dict[str, Any] | None:
        """job.json, else the job as the log knows it (title, type)."""
        if not isinstance(job_id, str):
            return None
        if job_id in self.jobs:
            return self.jobs[job_id]
        if job_id in self.records:
            return _obj(self.records[job_id].get("job"))
        for line in reversed(self.events):
            if line.get("job") == job_id:
                return {"title": line.get("title"), "type": line.get("type")}
        return None

    def scenario_titles(self, agent: str | None) -> dict[str, dict[str, Any]]:
        from .scenarios import list_scenarios

        if not agent:
            return {}
        return {sc["id"]: sc for sc in list_scenarios(self.dir / "agents" / agent) if isinstance(sc.get("id"), str)}


def _id_number(value: str) -> int:
    digits = re.sub(r"\D", "", value or "")
    return int(digits) if digits else 0


# ---------------------------------------------------------------------------
# Pieces shared by open jobs and records


def _status_walk(history: list[Any]) -> list[tuple[dict[str, Any], str | None, str | None]]:
    """Each history entry with the (stage, status) it leaves the job in."""
    out = []
    stage: str | None = None
    status: str | None = None
    for entry in history:
        if not isinstance(entry, dict):
            continue
        event, to = entry.get("event"), entry.get("to")
        if event == "created":
            stage, status = to, "active"
        elif event == "advanced":
            stage = to
            if to == "done":
                status = "done"
        elif event == "back":
            stage = to
        elif event == "blocked":
            status = "blocked"
        elif event == "status":
            status = to
        elif event == "resumed":
            status = "active"
        elif event == "split":
            status = "split"
        out.append((entry, stage, status))
    return out


STATUS_EVENTS = ("created", "advanced", "blocked", "status", "resumed", "split")


def _waiting_since(job: dict[str, Any]) -> str | None:
    """The ``at`` of the history entry that put the job in its current status (None while active)."""
    status = job.get("status")
    if status == "active":
        return None
    found = None
    previous = None
    for entry, _stage, after in _status_walk(_list(job.get("history"))):
        if after == status and entry.get("event") in STATUS_EVENTS and (previous != after or entry.get("event") == "status"):
            found = entry.get("at")
        previous = after
    return found


def _finished_at(job: dict[str, Any]) -> str | None:
    for entry, _stage, after in _status_walk(_list(job.get("history"))):
        if after in TERMINAL:
            return entry.get("at")
    return job.get("updated_at")


def _history(job: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for entry in _list(job.get("history")):
        if not isinstance(entry, dict):
            continue
        note = "" if entry.get("event") in SILENT_NOTES else (_own_words(entry.get("note")) or "")
        out.append({"at": entry.get("at"), "event": entry.get("event"), "from": _plain(entry.get("from")),
                    "to": _plain(entry.get("to")), "note": note})
    return out


def _plain(value: Any) -> Any:
    """``from`` / ``to`` of a history entry: stage, status, verdict or risk ids; anything else is text."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return _text(value) if isinstance(value, str) else None


def _ids(value: Any) -> list[str]:
    out = []
    for item in _list(value):
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, dict) and isinstance(item.get("scenario"), str):
            out.append(item["scenario"])
    if isinstance(value, dict):  # an older shape: {scenario: {...}}
        out.extend(k for k in value if isinstance(k, str))
    return out


def _exam(block: Any, data: ClientData, agent: str | None, job_id: str | None) -> dict[str, Any] | None:
    """A gate's ``exam`` block reduced for the board; None when the gate ran none."""
    block = _obj(block)
    if not block or block.get("mode") in (None, "restore", "audit"):
        return None
    titles = data.scenario_titles(agent)
    baseline = None
    if job_id:
        from .baseline import load as load_baseline

        baseline = load_baseline(data.dir / "jobs" / job_id)
    known_files = set(_obj((baseline or {}).get("files"))) | set(_obj((baseline or {}).get("scenarios")))
    results = []
    for entry in _list(block.get("results")):
        if not isinstance(entry, dict) or not isinstance(entry.get("scenario"), str):
            continue
        sc = titles.get(entry["scenario"])
        rel = f"agents/{agent}/{sc['file']}" if sc and agent else None
        results.append({"scenario": entry["scenario"], "title": _text(sc.get("title")) if sc else None,
                        "level": _str(entry.get("level")), "runs": _int(entry.get("runs")),
                        "passed": _int(entry.get("passed")), "result": _str(entry.get("result")),
                        "new": bool(baseline is not None and rel is not None and rel not in known_files)})
    uncalibrated = block.get("uncalibrated_questions")
    return {"mode": block.get("mode"), "scenarios": _int(block.get("scenarios")), "passed": _int(block.get("passed")),
            "failed": _ids(block.get("failed")), "skipped": _ids(block.get("skipped")),
            "manual": _ids(block.get("manual")), "executions": _int(block.get("executions")),
            "tokens": _tokens(block.get("tokens")), "budget_exhausted": bool(block.get("budget_exhausted")),
            "untested_behavior": bool(block.get("untested_behavior")),
            "uncalibrated_questions": len(uncalibrated) if isinstance(uncalibrated, list) else (_int(uncalibrated) or 0),
            "results": results}


def _evidence(gate: dict[str, Any] | None, data: ClientData, agent: str | None, job_id: str | None) -> dict[str, Any] | None:
    """The job's last ``gate.json``, reduced (SPEC 16.4)."""
    if not isinstance(gate, dict):
        return None
    versions = []
    for key, value in _obj(gate.get("versions")).items():
        sha = _obj(value).get("sha256")
        versions.append({"key": key, "sha": sha[:6] if isinstance(sha, str) and len(sha) >= 6 else None})
    structure = [s for s in _list(gate.get("structure")) if isinstance(s, dict)]
    failing = [s for s in structure if s.get("pass") is False]
    changes = [c for c in _list(gate.get("changes")) if isinstance(c, dict)]
    counts = _obj(gate.get("counts"))
    return {
        "pass": _bool(gate.get("pass")), "mode": _str(gate.get("mode")), "risk": _str(gate.get("risk")),
        "at": _str(gate.get("at")), "can_auto_publish": _bool(gate.get("can_auto_publish")),
        "reasons": len(_list(gate.get("reasons"))),
        "versions": versions,
        "rules": [{"rule": r.get("rule"), "pass": _bool(r.get("pass"))}
                  for r in _list(gate.get("rules")) if isinstance(r, dict)],
        "structure": {
            "checks": len(structure),
            "errors": sum(1 for s in failing if s.get("severity") == "error" and not s.get("known")),
            "known": sum(1 for s in failing if s.get("known")),
            "warnings": sum(1 for s in failing if s.get("severity") == "warning"),
            "findings": [{"rule": s.get("rule"), "workflow": _str(s.get("workflow")), "node": _text(s.get("node")),
                          "severity": _str(s.get("severity")), "known": bool(s.get("known"))} for s in failing],
        },
        "changes": [{"kind": c.get("kind"), "workflow": _str(c.get("workflow")), "node": _text(c.get("node")),
                     "risk": _str(c.get("risk"))} for c in changes[:CHANGES_SHOWN]],
        "counts": {"nodes_changed": _int(counts.get("nodes_changed")),
                   "files_changed": _int(counts.get("files_changed"))} if counts else None,
        "exam": _exam(gate.get("exam"), data, agent, job_id),
    }


def _record_evidence(record: dict[str, Any], data: ClientData, agent: str | None) -> dict[str, Any] | None:
    """Evidence of a finished job whose folder is gone: only what the log kept."""
    job = _obj(record.get("job"))
    summary = _obj(job.get("gate"))
    counts = _obj(record.get("counts"))
    exam = _exam(record.get("exam"), data, agent, None)
    if not summary and not counts and exam is None:
        return None
    return {"pass": _bool(summary.get("pass")), "mode": _str(summary.get("mode")), "risk": _str(summary.get("risk")),
            "at": _str(summary.get("at")), "can_auto_publish": None, "reasons": None, "versions": None,
            "rules": None, "structure": None, "changes": None,
            "counts": {"nodes_changed": _int(counts.get("nodes_changed")),
                       "files_changed": _int(counts.get("files_changed"))} if counts else None,
            "exam": exam}


# ---------------------------------------------------------------------------
# state.js


def _brief(data: ClientData) -> list[dict[str, Any]]:
    out = []
    limits = _obj(data.project.get("review_after_days"))
    for key in CONTEXT_TYPES:
        item = _context.evaluate(data.dir, key, data.project, data.day)
        status = item["status"]
        if key == "glossary" and status == "stale":
            status = "present"
        read = _frontmatter(_context.context_path(data.dir, key)) if status != "missing" else None
        meta, body = (read if read else (None, ""))
        meta = _obj(meta)
        limit = _int(limits.get(key)) if key != "glossary" else None
        out.append({"key": key, "status": status, "confirmed": meta.get("status") == "confirmed",
                    "source": meta.get("source") if meta.get("source") in _context.SOURCES else None,
                    "last_reviewed": item.get("last_reviewed"), "review_after_days": limit,
                    "unknown": len(_list(item.get("unknown"))),
                    "unconfirmed": body.count("(unconfirmed)") if isinstance(body, str) else 0})
    return out


def _summary_line(data: ClientData) -> str:
    read = _frontmatter(_context.context_path(data.dir, "business"))
    if not read:
        return ""
    found = markdown.sections(read[1])
    paragraph = markdown.first_paragraph(found.get("What it is", ""))
    return summary_text(paragraph)


def summary_text(paragraph: str) -> str:
    """A brief paragraph as the client's one clean line (SPEC 16.2): masked; without source notes (every
    parenthesised group), Markdown marks or stray spaces; cut to :data:`SUMMARY_CHARS`."""
    text = _mask(" ".join(paragraph.split()))
    text = MD_LINK.sub(r"\1", text)
    while True:
        shorter = SOURCE_NOTE.sub("", text)
        if shorter == text:
            break
        text = shorter
    text = unmark(text.replace("(", "").replace(")", ""))
    return redact(tidy(text), SUMMARY_CHARS) or ""


def _client_block(data: ClientData) -> dict[str, Any]:
    project = data.project
    exam = _obj(project.get("exam"))
    return {"slug": data.slug, "name": _text(project.get("name")) or data.slug,
            "language": _str(project.get("language")), "size": _str(project.get("size")),
            "stage": _str(project.get("stage")), "summary": _summary_line(data),
            "instance": _str(_obj(project.get("n8n")).get("instance")),
            "auto_publish_risks": _strs(_obj(project.get("publish")).get("auto_publish_risks")),
            "exam_budget": {"runs_per_scenario": _int(exam.get("runs_per_scenario")),
                            "max_tokens": _int(exam.get("max_tokens_per_run")),
                            "max_executions": _int(exam.get("max_executions_per_run"))}}


def _rule_entry(rule: dict[str, Any]) -> dict[str, Any]:
    return {"id": rule["id"], "title": _text(rule.get("title")), "status": _str(rule.get("status")),
            "area": _text(rule.get("area")), "agents": _strs(rule.get("agents")),
            "scenarios": _strs(rule.get("scenarios")), "last_reviewed": rule.get("last_reviewed")}


def _unenforced(rule: dict[str, Any]) -> bool:
    return rule.get("status") == "active" and not _strs(rule.get("scenarios"))


def _decisions(data: ClientData) -> dict[str, Any]:
    from .rules import list_decisions

    found = list_decisions(data.dir)
    dates = [d["date"] for d in found if isinstance(d.get("date"), str)]
    return {"count": len(found), "last": max(dates) if dates else None}


def _queue(data: ClientData) -> list[dict[str, Any]]:
    from .queue import parse

    path = data.dir / "queue.md"
    if not path.is_file():
        return []
    try:
        items = parse(read_text(path), data.types)
    except OSError:
        return []
    return [queue_item(data, i) for i in items if not i.get("taken")]


def queue_item(data: ClientData, item: dict[str, Any]) -> dict[str, Any]:
    """An open request: its text without the trailing ``(from <job id>)``, which becomes ``from``, plus that
    job's title and, once it is finished, the week whose file holds it."""
    text = str(item.get("text") or "")
    origin = QUEUE_ORIGIN.search(text)
    job_id = None
    if origin:
        text = text[:origin.start()]
        # An id is shown only as written by the engine: one that a mask would change is not shown.
        job_id = origin.group("id") if _mask(origin.group("id")) == origin.group("id") else None
    record = data.records.get(job_id) if job_id else None
    job = data.jobs.get(job_id) if job_id else None
    facts = _obj(job) or _obj(_obj(record).get("job"))
    return {"type": item.get("type"), "text": _text(text.strip()), "from": job_id,
            "from_title": _text(facts.get("title")),
            "from_week": local_week(_finished_at(_obj(record.get("job")))) if record else None}


def _event(line: dict[str, Any]) -> dict[str, Any]:
    note = "" if line.get("event") in SILENT_NOTES else (_own_words(line.get("note")) or "")
    return {"at": line.get("at"), "agent": _str(line.get("agent")), "job": _str(line.get("job")),
            "type": _str(line.get("type")), "title": _text(line.get("title")), "event": _str(line.get("event")),
            "from": _plain(line.get("from")), "to": _plain(line.get("to")), "note": note,
            "actor": _str(line.get("actor")), "stage": _str(line.get("stage")), "status": _str(line.get("status")),
            "risk": _str(line.get("risk"))}


def _go_live(agent_dir: Path) -> dict[str, Any] | None:
    read = _frontmatter(agent_dir / "go-live.md")
    if read is None:
        return None
    meta, body = read
    items = markdown.checklist(body)
    return {"status": _str(_obj(meta).get("status")), "total": len(items),
            "done": sum(1 for i in items if i["checked"]),
            "pending": [_text(str(i["text"])) for i in items if not i["checked"]]}


def _newest(lines: list[dict[str, Any]], kinds: Iterable[str]) -> tuple[int, dict[str, Any]] | None:
    wanted = set(kinds)
    for index in range(len(lines) - 1, -1, -1):
        if lines[index].get("kind") in wanted:
            return index, lines[index]
    return None


def _agent_exam(data: ClientData, lines: list[dict[str, Any]], agent: str) -> dict[str, Any] | None:
    found = _newest(lines, ("release", "held", "rollback"))
    if found is None:
        return None
    line = found[1]
    job_id = _str(line.get("job"))
    gate = data.gate_doc(job_id) if job_id else None
    if gate is not None:
        block = _obj(gate.get("exam"))
        if not block or block.get("mode") in (None, "restore", "audit"):
            return None
        return {"at": _str(gate.get("at")), "job": job_id, "mode": block.get("mode"),
                "scenarios": _int(block.get("scenarios")), "passed": _int(block.get("passed")),
                "failed": len(_ids(block.get("failed"))), "skipped": len(_ids(block.get("skipped"))),
                "executions": _int(block.get("executions")), "tokens": _tokens(block.get("tokens")),
                "untested_behavior": bool(block.get("untested_behavior"))}
    summary = _obj(line.get("gate"))
    if not summary or summary.get("mode") in (None, "restore", "audit"):
        return None
    return {"at": None, "job": job_id, "mode": summary.get("mode"), "scenarios": _int(summary.get("scenarios")),
            "passed": _int(summary.get("passed")), "failed": None, "skipped": None, "executions": None,
            "tokens": _tokens(summary.get("tokens")), "untested_behavior": None}


def _agent_summary(data: ClientData, slug: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """The agent summary, plus what the agent file needs from the same reads."""
    from .agents import base_ids, load_debt
    from .rules import decision_ids
    from .scenarios import base_coverage, list_scenarios

    agent = data.agents[slug]
    agent_dir = data.dir / "agents" / slug
    lines = data.releases(slug)
    live = _newest(lines, ("release", "rollback", "adopted"))
    held = _newest(lines, ("held",)) if agent.get("status") == "ready" else None
    go_live = _go_live(agent_dir)
    scenarios = list_scenarios(agent_dir)
    archetype = agent.get("archetype")
    base = (base_ids(data.templates, archetype) if data.templates and isinstance(archetype, str) else None) or []
    missing = base_coverage(scenarios, base, decision_ids(data.dir)) if base else []
    debt = [f for f in _list(load_debt(data.dir, slug).get("findings")) if isinstance(f, dict)]
    summary = {
        "slug": slug, "name": _text(agent.get("name")) or slug, "archetype": _str(archetype),
        "customer_facing": agent.get("customer_facing") is True, "channels": _strs(agent.get("channels")),
        "status": _str(agent.get("status")), "adopted": agent.get("adopted") is True,
        "test_door": isinstance(agent.get("test_door"), dict),
        "live": None if live is None else {"n": _int(live[1].get("n")), "kind": live[1].get("kind"),
                                           "at": _str(live[1].get("at")), "job": _str(live[1].get("job")),
                                           "approved": bool(live[1].get("approval"))},
        "held": None if held is None else {"n": _int(held[1].get("n")), "at": _str(held[1].get("at")),
                                           "job": _str(held[1].get("job"))},
        "go_live": None if go_live is None else {k: go_live[k] for k in ("status", "total", "done")},
        "exam": _agent_exam(data, lines, slug),
        "scenarios": {"active": sum(1 for s in scenarios if s.get("status") == "active"),
                      "base_required": len(base), "base_covered": len(base) - len(missing)},
        "debt": len(debt),
        "unenforced_rules": sum(1 for r in data.rules if _unenforced(r) and slug in _strs(r.get("agents"))),
    }
    extra = {"lines": lines, "live_index": live[0] if live else None, "go_live": go_live, "scenarios": scenarios,
             "base": base, "missing": missing, "debt": debt, "agent": agent, "dir": agent_dir}
    return summary, extra


def _kind(job: dict[str, Any]) -> str | None:
    """What a job that is not active waits for (SPEC 16.4): ``blocked``; its recorded ``status_kind``; else
    ``question`` for needs-info, and for waiting-human the kind its stage implies, or null when the stage
    implies none (a waiting job with no recorded kind is never called an approval)."""
    status = job.get("status")
    if status == "active":
        return None
    if status == "blocked":
        return "blocked"
    if job.get("status_kind") in _jobs.STATUS_KINDS:
        return job["status_kind"]
    if status == "needs-info":
        return "question"
    return {"deliver": "publish", "decide": "proposal", "specify": "exam",
            "verify": "manual-test"}.get(job.get("stage"))


def _open_job(data: ClientData, job: dict[str, Any]) -> dict[str, Any]:
    agent = _str(job.get("agent"))
    return {
        "id": job["id"], "agent": agent, "type": _str(job.get("type")), "title": _text(job.get("title")),
        "weight": _str(job.get("weight")), "risk": _str(job.get("risk")), "stage": _str(job.get("stage")),
        "status": job.get("status"), "plan": _strs(job.get("plan")), "attempt": _int(job.get("attempt")),
        "max_attempts": _int(job.get("max_attempts")), "customer_facing": job.get("customer_facing") is True,
        "kind": _kind(job), "reason": _reason(job), "waiting_since": _waiting_since(job),
        "created_at": _str(job.get("created_at")), "updated_at": _str(job.get("updated_at")),
        "approved": bool(job.get("approval")), "settings_approved": bool(job.get("settings_approval")),
        "dirty_draft": len(_list(job.get("dirty_draft"))),
        "reviews_required": _strs(_obj(job.get("gate")).get("reviews_required")),
        "reviews": {k: v for k, v in _obj(job.get("reviews")).items() if isinstance(k, str) and isinstance(v, str)},
        "history": _history(job),
        "evidence": _evidence(data.gate_doc(job["id"]), data, agent, job["id"]),
    }


def _open_items(data: ClientData, brief: list[dict[str, Any]], agents: list[dict[str, Any]],
                extras: dict[str, dict[str, Any]], jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []

    def add(kind: str, agent: Any, ref: Any, title: Any, since: Any, detail: dict[str, Any]) -> None:
        items.append({"kind": kind, "agent": agent, "ref": ref, "title": title, "since": since, "detail": detail})

    for summary in agents:
        if summary["status"] != "live":
            continue
        exam = summary["exam"]
        # ``skipped`` counts the behavior scenarios that had no test door; an untested exam with none of them is
        # a manual scenario the owner recorded as not run.
        cause = ("no-test-door" if not summary["test_door"] else "never-examined" if exam is None
                 else ("not-run" if exam.get("skipped") == 0 else "skipped") if exam.get("untested_behavior") else None)
        if cause:
            add("untested-behavior", summary["slug"], None, None, (summary["live"] or {}).get("at"), {"cause": cause})
    for summary in agents:
        for finding in extras[summary["slug"]]["debt"]:
            add("debt", summary["slug"], _str(finding.get("rule")), None, _str(finding.get("since")),
                {"workflow": _str(finding.get("workflow")), "node": _text(finding.get("node"))})
    for job in jobs:
        if job["status"] == "blocked":
            add("blocked", job["agent"], job["id"], job["title"], job["waiting_since"],
                {"attempt": job["attempt"], "max_attempts": job["max_attempts"], "stage": job["stage"]})
    for rule in data.rules:
        if _unenforced(rule):
            agents_named = _strs(rule.get("agents"))
            add("unenforced-rule", agents_named[0] if agents_named else None, rule["id"], _text(rule.get("title")),
                rule.get("last_reviewed"), {})
    for summary in agents:
        if summary["status"] == "ready":
            go_live = extras[summary["slug"]]["go_live"]
            add("held", summary["slug"], None, None, (summary["held"] or {}).get("at"),
                {"pending_steps": list(go_live["pending"]) if go_live else []})
    for entry in brief:
        if entry["status"] in BRIEF_OPEN:
            add("brief", None, entry["key"], None, entry["last_reviewed"],
                {"status": entry["status"], "review_after_days": entry["review_after_days"]})
    return items


# ---------------------------------------------------------------------------
# Week records


def _walk_times(job: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, float | int]]:
    plan = _strs(job.get("plan"))
    stages: dict[str, float] = {s: 0.0 for s in plan}
    waiting: dict[str, float] = {s: 0.0 for s in WAITING}
    previous_at = None
    stage = status = None
    for entry, after_stage, after_status in _status_walk(_list(job.get("history"))):
        at = parse_iso(entry.get("at"))
        if at is not None and previous_at is not None and status is not None:
            delta = max(0.0, (at - previous_at).total_seconds())
            if status == "active" and stage:
                stages[stage] = stages.get(stage, 0.0) + delta
            elif status in waiting:
                waiting[status] += delta
        if at is not None:
            previous_at = at
        stage, status = after_stage, after_status
        if status in TERMINAL:
            break
    return ([{"stage": s, "seconds": _seconds(v)} for s, v in stages.items()],
            {k: _seconds(v) for k, v in waiting.items()})


def _first_pass(job: dict[str, Any]) -> bool | None:
    for entry in _list(job.get("history")):
        if isinstance(entry, dict) and entry.get("event") == "gate":
            return entry.get("to") == "pass"
    return None


def _outcome(job: dict[str, Any], release: dict[str, Any] | None) -> str:
    status = job.get("status")
    if status == "split":
        return "split"
    if status in ("cancelled", "rejected"):
        return "not-delivered"
    kind = (release or {}).get("kind")
    if kind in ("rollback", "adopted"):
        return kind
    delivery = job.get("delivery")
    if delivery == "published" or kind == "release":
        return "published"
    if delivery == "held" or kind == "held":
        return "held"
    return "recorded"


class Week:
    """A finished job, light until its evidence is needed."""

    def __init__(self, data: ClientData, record: dict[str, Any]) -> None:
        self.data = data
        self.record = record
        self.job = _obj(record.get("job"))
        self.id = self.job["id"]
        self.finished_at = _finished_at(self.job)
        self.week = local_week(self.finished_at)
        agent = _str(self.job.get("agent"))
        matches = [r for r in data.releases(agent) if r.get("job") == self.id]
        self.release = matches[-1] if matches else None
        self.outcome = _outcome(self.job, self.release)

    def full(self) -> dict[str, Any]:
        job, data = self.job, self.data
        agent = _str(job.get("agent"))
        stages, waiting = _walk_times(job)
        gate = data.gate_doc(self.id) if self.id in data.jobs else None
        evidence = (_evidence(gate, data, agent, self.id) if gate is not None
                    else _record_evidence(self.record, data, agent))
        release = self.release
        return {
            "id": self.id, "agent": agent, "type": _str(job.get("type")), "title": _text(job.get("title")),
            "weight": _str(job.get("weight")), "risk": _str(job.get("risk")), "status": job.get("status"),
            "plan": _strs(job.get("plan")), "outcome": self.outcome,
            "release": None if release is None else {"n": _int(release.get("n")), "kind": release.get("kind"),
                                                     "returns_to": _int(release.get("returns_to"))},
            "created_at": _str(job.get("created_at")), "finished_at": self.finished_at,
            "approved": bool(job.get("approval")), "attempts": _int(job.get("attempt")),
            "first_pass": _first_pass(job), "stages": stages, "waiting_seconds": waiting,
            "reason": None if job.get("status") == "done" else _reason(job),
            "parent": _str(job.get("parent")), "children": _strs(job.get("children")),
            "history": _history(job), "evidence": evidence,
        }


def _weeks(data: ClientData) -> dict[str, list[Week]]:
    grouped: dict[str, list[Week]] = {}
    for record in data.records.values():
        item = Week(data, record)
        if item.week:
            grouped.setdefault(item.week, []).append(item)
    for items in grouped.values():
        items.sort(key=lambda w: (str(w.finished_at or ""), w.id))
    return grouped


# ---------------------------------------------------------------------------
# Agent file


def _agent_file(data: ClientData, summary: dict[str, Any], extra: dict[str, Any], generated_at: str) -> dict[str, Any]:
    slug = summary["slug"]
    agent = extra["agent"]
    lines = extra["lines"]
    releases = []
    for index in range(len(lines) - 1, -1, -1):
        line = lines[index]
        facts = _obj(data.job_facts(line.get("job")))
        gate = _obj(line.get("gate"))
        releases.append({"n": _int(line.get("n")), "kind": _str(line.get("kind")), "at": _str(line.get("at")),
                         "job": _str(line.get("job")), "title": _text(facts.get("title")),
                         "type": _str(facts.get("type")), "returns_to": _int(line.get("returns_to")),
                         "approved": bool(line.get("approval")), "live": index == extra["live_index"],
                         "gate": {"mode": _str(gate.get("mode")), "risk": _str(gate.get("risk")),
                                  "scenarios": _int(gate.get("scenarios")), "passed": _int(gate.get("passed"))}
                         if gate else None})
        if len(releases) >= RELEASES_SHOWN:
            break
    last = _last_results(data, slug)
    scenarios = []
    for sc in sorted(extra["scenarios"], key=lambda s: _id_number(str(s.get("id") or ""))):
        if not isinstance(sc.get("id"), str):
            continue
        scenarios.append({"id": sc["id"], "title": _text(sc.get("title")), "level": _str(sc.get("level")),
                          "status": _str(sc.get("status")), "rules": _strs(sc.get("rules")),
                          "tags": [_text(t) for t in _strs(sc.get("tags"))], "base": _str(sc.get("base")),
                          "waived": bool(sc.get("waived_by")), "last": last.get(sc["id"])})
    tools = []
    for tool in _list(_obj(agent.get("ai")).get("tools")):
        if not isinstance(tool, dict):
            continue
        approval = _obj(tool.get("approval")).get("kind")
        tools.append({"name": _text(tool.get("name")), "summary": _tool_summary(extra["dir"], tool.get("file")),
                      "effect": _str(tool.get("effect")),
                      "approval": approval if approval in ("human-review", "waived") else None})
    rules = [{"id": r["id"], "title": _text(r.get("title")), "status": _str(r.get("status")),
              "scenarios": len(_strs(r.get("scenarios")))} for r in data.rules if slug in _strs(r.get("agents"))]
    return {
        "schema": SCHEMA, "generated_at": generated_at, "agent": summary,
        "workflows": [{"key": _str(w.get("key")), "role": _str(w.get("role")),
                       "published": bool(w.get("published_version")), "published_at": _str(w.get("published_at"))}
                      for w in _list(agent.get("workflows")) if isinstance(w, dict)],
        "releases": releases, "scenarios": scenarios,
        "base": {"required": list(extra["base"]), "missing": list(extra["missing"])},
        "tools": tools, "rules": rules,
        "debt": [{"rule": _str(f.get("rule")), "workflow": _str(f.get("workflow")), "node": _text(f.get("node")),
                  "since": _str(f.get("since")), "job": _str(f.get("job"))} for f in extra["debt"]],
        "go_live": extra["go_live"],
        "judge": _judge(extra["dir"]),
    }


def _last_results(data: ClientData, slug: str) -> dict[str, dict[str, Any]]:
    """Per scenario: its entry in the newest gate (by ``at``) among the agent's delivered jobs."""
    candidates: dict[str, tuple[str, list[Any]]] = {}
    for job_id, record in data.records.items():
        job = _obj(record.get("job"))
        if job.get("agent") == slug and job.get("delivery"):
            exam = _obj(record.get("exam"))
            candidates[job_id] = (str(_obj(job.get("gate")).get("at") or ""), _list(exam.get("results")))
    for job_id, job in data.jobs.items():
        if job.get("agent") != slug or not job.get("delivery"):
            continue
        gate = data.gate_doc(job_id)
        if gate is not None:
            candidates[job_id] = (str(gate.get("at") or ""), _list(_obj(gate.get("exam")).get("results")))
    out: dict[str, dict[str, Any]] = {}
    for job_id, (at, results) in sorted(candidates.items(), key=lambda kv: (kv[1][0], kv[0])):
        for entry in results:
            if isinstance(entry, dict) and isinstance(entry.get("scenario"), str):
                out[entry["scenario"]] = {"result": _str(entry.get("result")), "runs": _int(entry.get("runs")),
                                          "passed": _int(entry.get("passed")), "at": at or None, "job": job_id}
    return out


def _tool_summary(agent_dir: Path, file: Any) -> str | None:
    if not isinstance(file, str) or not file:
        return None
    path = (agent_dir / file).resolve()
    try:
        path.relative_to(agent_dir.resolve())
        text = read_text(path)
    except (OSError, ValueError):
        return None
    for line in markdown.strip_comments(text).split("\n"):
        if line.strip():
            return tool_summary_text(line)
    return None


def tool_summary_text(line: str) -> str | None:
    """A tool description's first line as what the tool does: its first sentence (up to ``. ``, ``; `` or the
    line end), without Markdown marks, cut to :data:`TOOL_SUMMARY_CHARS`."""
    line = MD_LINE_MARK.sub("", _mask(line.strip()))
    end = SENTENCE_END.search(line)
    sentence = tidy(unmark(line[:end.start()] if end else line)).rstrip(" ;")
    return redact(sentence, TOOL_SUMMARY_CHARS) if sentence else None


def _judge(agent_dir: Path) -> dict[str, int] | None:
    labels = [line for line in read_jsonl(agent_dir / "tests" / "judge-labels.jsonl") if isinstance(line, dict)]
    if not labels:
        return None
    return {"labels": len(labels), "agree": sum(1 for line in labels if line.get("judge") == line.get("owner"))}


# ---------------------------------------------------------------------------
# One client, assembled


class ClientBoard:
    def __init__(self, data: ClientData, generated_at: str) -> None:
        self.data = data
        self.generated_at = generated_at
        summaries = []
        self.extras: dict[str, dict[str, Any]] = {}
        for slug in data.agents:
            summary, extra = _agent_summary(data, slug)
            summaries.append(summary)
            self.extras[slug] = extra
        self.summaries = summaries
        self.weeks = _weeks(data)
        brief = _brief(data)
        jobs = sorted((j for j in data.jobs.values() if j.get("status") in OPEN_STATUSES),
                      key=lambda j: (str(j.get("created_at") or ""), j["id"]))
        open_jobs = [_open_job(data, j) for j in jobs]
        events = [_event(line) for line in reversed(data.events)][:EVENTS_SHOWN]
        self.state = {
            "schema": SCHEMA, "generated_at": generated_at, "client": _client_block(data), "brief": brief,
            "rules": [_rule_entry(r) for r in data.rules], "decisions": _decisions(data),
            "agents": summaries, "jobs": open_jobs, "queue": _queue(data), "events": events,
            "weeks": [{"id": week, "finished": len(items), "published": sum(1 for w in items if w.outcome == "published")}
                      for week, items in sorted(self.weeks.items(), reverse=True)],
            "open": _open_items(data, brief, summaries, self.extras, open_jobs),
        }

    def agent_payloads(self) -> dict[str, dict[str, Any]]:
        return {s["slug"]: _agent_file(self.data, s, self.extras[s["slug"]], self.generated_at) for s in self.summaries}

    def week_payload(self, week: str) -> dict[str, Any]:
        return {"schema": SCHEMA, "generated_at": self.generated_at, "week": week,
                "jobs": [w.full() for w in self.weeks.get(week, [])]}


# ---------------------------------------------------------------------------
# workspace.js


def _workspace_payload(ws: Any, generated_at: str) -> dict[str, Any]:
    from .project import load_project

    backup = _obj(ws.backup)
    clients = []
    folder = ws.clients_dir
    if folder.is_dir():
        for entry in sorted(folder.iterdir()):
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            try:
                project = load_project(entry)
                with masking(people.pattern(people.collect(entry, project))):
                    name = _text(project.get("name"))
                clients.append({"slug": entry.name, "name": name or entry.name, "readable": True})
            except (AFError, OSError, ValueError):
                clients.append({"slug": entry.name, "name": entry.name, "readable": False})
    return {
        "schema": SCHEMA, "generated_at": generated_at, "demo": ws.config.get("demo") is True,
        "workspace": {"name": ws.root.name, "language": ws.language,
                      "backup": {"mode": _str(backup.get("mode")), "auto_commit": backup.get("auto_commit") is True,
                                 "auto_push": backup.get("auto_push") is True}},
        "n8n": [{"instance": label, "bound": bool(_obj(entry).get("connector_prefix")),
                 "probed_at": _str(_obj(entry).get("probed_at"))} for label, entry in ws.instances().items()],
        "clients": clients,
    }


# ---------------------------------------------------------------------------
# The writer


class Writer:
    """Writes the board of one workspace. Use :func:`update` and :func:`rebuild`."""

    def __init__(self, ws: Any, plugin_root: Path | None = None, templates: Path | None = None,
                 day: _dt.date | None = None) -> None:
        from .workspace import templates_root

        self.ws = ws
        self.plugin_root = Path(plugin_root) if plugin_root else Path(__file__).resolve().parents[2]
        self.templates = Path(templates) if templates else templates_root(self.plugin_root)
        self.day = day
        self.dir = ws.state_dir / BOARD_DIR
        self.generated_at = utc_now_iso()
        self.written: list[str] = []
        self._types: list[str] | None = None
        self._types_read = False

    @property
    def types(self) -> list[str] | None:
        if not self._types_read:
            self._types_read = True
            try:
                from .flows import load

                self._types = list(load(self.plugin_root).types)
            except Exception:  # noqa: BLE001 - without flows every queue tag is kept as it is
                self._types = None
        return self._types

    # -- files --------------------------------------------------------------

    def _write(self, path: Path, data: bytes) -> None:
        write_file(path, data)
        self.written.append(posix(path.relative_to(self.dir)))

    def _write_payload(self, path: Path, name: str, index: int, args: tuple[Any, ...], always: bool = True) -> None:
        if not always and _same(_payload(path, name, index), args[index]):
            return
        self._write(path, render_call(name, *args))

    def write_version(self) -> str:
        now = utc_now()
        token = now.strftime("%Y-%m-%dT%H:%M:%S") + f".{now.microsecond:06d}Z-{os.getpid()}"
        self._write(self.dir / "version.js", render_call("__af_version", token))
        return token

    def write_workspace(self) -> dict[str, Any]:
        payload = _workspace_payload(self.ws, self.generated_at)
        self._write_payload(self.dir / "workspace.js", "__af_workspace", 0, (payload,))
        return payload

    def readable_clients(self, payload: dict[str, Any]) -> list[str]:
        return [c["slug"] for c in payload["clients"] if c["readable"]]

    def prune_clients(self, readable: list[str]) -> None:
        folder = self.dir / "c"
        if folder.is_dir():
            for entry in folder.iterdir():
                if entry.name not in readable:
                    _remove(entry)

    def write_client(self, slug: str, full: bool) -> None:
        """One client's ``state.js``, agent files and week files. ``full`` rewrites every week file."""
        folder = self.dir / "c" / slug
        previous = None if full else _payload(folder / "state.js", "__af_client", 1)
        if previous is not None and previous.get("schema") != SCHEMA:
            previous = None
        if previous is None:
            full = True
        data = ClientData(self.ws, slug, self.templates, self.types, self.day)
        with masking(data.people):
            self._write_client_files(folder, slug, data, full, previous)

    def _write_client_files(self, folder: Path, slug: str, data: ClientData, full: bool,
                            previous: dict[str, Any] | None) -> None:
        board = ClientBoard(data, self.generated_at)
        agents = board.agent_payloads()
        for agent_slug, payload in agents.items():
            self._write_payload(folder / "a" / f"{agent_slug}.js", "__af_agent", 2, (slug, agent_slug, payload),
                                always=full)
        self._prune(folder / "a", {f"{a}.js" for a in agents})
        before = {w.get("id"): (w.get("finished"), w.get("published"))
                  for w in _list((previous or {}).get("weeks")) if isinstance(w, dict)}
        for week in board.weeks:
            path = folder / "w" / f"{week}.js"
            entry = next(w for w in board.state["weeks"] if w["id"] == week)
            # A week file is rewritten when its jobs changed, and when it still holds a name that became an
            # approver's after it was written (a rebuild would mask it).
            if (full or not path.is_file() or before.get(week) != (entry["finished"], entry["published"])
                    or _mentions(_payload(path, "__af_week", 2), data.people)):
                self._write(path, render_call("__af_week", slug, week, board.week_payload(week)))
        self._prune(folder / "w", {f"{w}.js" for w in board.weeks})
        self._write(folder / "state.js", render_call("__af_client", slug, board.state))

    def _prune(self, folder: Path, keep: set[str]) -> None:
        if not folder.is_dir():
            return
        for entry in folder.iterdir():
            if entry.name not in keep and not entry.name.startswith("."):
                _remove(entry)

    def lock(self) -> FileLock:
        return FileLock(self.dir / LOCK_FILE, label="board lock", wait_seconds=LOCK_WAIT_SECONDS)

    # -- operations ---------------------------------------------------------

    def rebuild(self, client: str | None = None) -> dict[str, Any]:
        with self.lock():
            payload = self.write_workspace()
            readable = self.readable_clients(payload)
            if client is None:
                self.prune_clients(readable)
                for slug in readable:
                    self.write_client(slug, full=True)
            elif client in readable:
                self.write_client(client, full=True)
            else:
                _remove(self.dir / "c" / client)
            token = self.write_version()
        return {"dir": posix(self.dir), "clients": readable if client is None else [client],
                "files": len(self.written), "version": token}

    def update(self, clients: Iterable[str] = ()) -> dict[str, Any]:
        """An incremental update after a command: ``workspace.js``, the named clients, ``version.js``."""
        previous = _payload(self.dir / "workspace.js", "__af_workspace", 0)
        if previous is None or previous.get("schema") != SCHEMA:
            return self.rebuild()
        with self.lock():
            payload = self.write_workspace()
            readable = self.readable_clients(payload)
            self.prune_clients(readable)
            for slug in dict.fromkeys(clients):
                if slug in readable:
                    self.write_client(slug, full=False)
            token = self.write_version()
        return {"dir": posix(self.dir), "clients": [c for c in clients if c in readable],
                "files": len(self.written), "version": token}


def update(ws: Any, clients: Iterable[str] = (), plugin_root: Path | None = None,
           templates: Path | None = None) -> dict[str, Any]:
    return Writer(ws, plugin_root, templates).update(list(clients))


def rebuild(ws: Any, client: str | None = None, plugin_root: Path | None = None,
            templates: Path | None = None) -> dict[str, Any]:
    return Writer(ws, plugin_root, templates).rebuild(client)


def is_current(ws: Any) -> bool:
    board = ws.state_dir / BOARD_DIR
    payload = _payload(board / "workspace.js", "__af_workspace", 0)
    return (payload is not None and payload.get("schema") == SCHEMA
            and read_call(board / "version.js", "__af_version") is not None)


def ensure(ws: Any, plugin_root: Path | None = None, templates: Path | None = None) -> dict[str, Any] | None:
    """Rebuild when the board is missing or has another schema; None when it was current."""
    if is_current(ws):
        return None
    return rebuild(ws, plugin_root=plugin_root, templates=templates)


def copy_page(ws: Any, plugin_root: Path) -> Path:
    source = Path(plugin_root) / PAGE
    if not source.is_file():
        raise Refused(f"The board's page is missing from this build ({posix(source)}).",
                      fix="Install a complete build of the plugin; run `agentfactory doctor`.")
    target = ws.state_dir / BOARD_DIR / "index.html"
    write_file(target, source.read_bytes())
    return target


def page_info(ws: Any) -> dict[str, Any]:
    folder = ws.state_dir / BOARD_DIR
    page = folder / "index.html"
    return {"dir": posix(folder), "page": posix(page), "url": page.resolve().as_uri()}


# ---------------------------------------------------------------------------
# Triggers (SPEC 16.7)

#: Clients whose job was saved during this command, by workspace root.
_SAVED: dict[str, set[str]] = {}

#: (command, action) -> what it touches: "client", "workspace" or "both".
TRIGGERS: dict[tuple[str, str | None], str] = {
    ("gate", None): "client", ("debt", "sync"): "client", ("exam", "record-manual"): "client",
    ("debt", "mark-scenario"): "client", ("debt", "unmark-scenario"): "client",
    ("scenarios", "pause"): "client", ("scenarios", "resume"): "client",
    ("queue", "add"): "client", ("queue", "next"): "client", ("preflight", None): "client",
    ("context", "touch"): "client", ("rules", "index"): "client",
    ("workspace", "init"): "workspace", ("n8n", "bind"): "workspace", ("n8n", "probe"): "workspace",
    ("client", "init"): "both", ("agent", "init"): "both", ("agent", "bind"): "both",
}
JOB_ACTIONS = ("create", "advance", "back", "set-status", "resume", "review", "approve", "set", "split")


def mark_job_saved(ws_root: Path, client: str) -> None:
    """Called by :meth:`JobStore.save`: the client's board is updated when the command ends."""
    try:
        _SAVED.setdefault(str(Path(ws_root)), set()).add(client)
    except Exception:  # noqa: BLE001 - never let the board disturb a job save
        pass


def _trigger(args: Any, payload: Any) -> str | None:
    command = getattr(args, "command", None)
    action = getattr(args, "action", None)
    if command == "job":
        return "client" if action in JOB_ACTIONS else None
    if command == "deliver":
        words = getattr(args, "words", None) or []
        return "client" if words[:1] and words[0] in ("record", "hold") else None
    if command == "queue" and action == "next" and getattr(args, "peek", False):
        return None
    return TRIGGERS.get((command, action))


def _trigger_workspace(ctx: Any, args: Any, payload: Any) -> Any:
    from .workspace import MARKER, Workspace, open_workspace

    if getattr(args, "command", None) == "workspace" and isinstance(payload, dict) and payload.get("workspace"):
        root = Path(payload["workspace"])
        return Workspace(root) if (root / MARKER).is_file() else None
    if ctx._workspace is not None:
        return ctx._workspace
    try:
        return open_workspace(getattr(args, "workspace", None), ctx.cwd)
    except AFError:
        return None


def _trigger_client(ctx: Any, args: Any, payload: Any) -> str | None:
    if getattr(args, "command", None) == "client" and isinstance(payload, dict):
        return payload.get("client") if isinstance(payload.get("client"), str) else None
    if ctx._client is not None:
        return ctx._client.slug
    try:
        return ctx.client.slug
    except AFError:
        return None


def after_command(ctx: Any, payload: Any, code: int) -> None:
    """Best effort: update the board after a command. Never raises; never writes stdout."""
    saved = dict(_SAVED)
    _SAVED.clear()
    try:
        args = getattr(ctx, "args", None)
        kind = _trigger(args, payload) if args is not None and code != 1 else None
        if kind is None and not saved:
            return
        ws = _trigger_workspace(ctx, args, payload) if (kind or saved) else None
        if ws is None:
            return
        clients = set(saved.get(str(ws.root), set()))
        if kind in ("client", "both"):
            slug = _trigger_client(ctx, args, payload)
            if slug:
                clients.add(slug)
        Writer(ws, ctx.plugin_root, getattr(ctx, "templates_override", None)).update(sorted(clients))
    except BaseException as exc:  # noqa: BLE001 - best effort, by contract
        if isinstance(exc, KeyboardInterrupt):
            reason = "interrupted"
        elif isinstance(exc, LockHeld):
            reason = "another command holds the board lock; run `agentfactory board rebuild`"
        else:
            reason = f"{type(exc).__name__}: {exc}"
        try:
            sys.stderr.write(f"agentfactory: board not updated: {reason}\n")
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------------------
# Commands


def register(sub: Any, common: Any) -> None:
    from .runtime import group, leaf

    p = leaf(sub, "dashboard", "Say where the board's page is, creating the board when it is missing.", common)
    p.add_argument("--open", action="store_true", help="open the page in the default browser")
    p.set_defaults(handler=_h_dashboard)
    g = group(sub, "board", "The board's derived files.", common)
    p = leaf(g, "rebuild", "Recreate the board's files from the client folders.", common)
    p.set_defaults(handler=_h_rebuild)


def _h_dashboard(ctx: Any) -> tuple[Any, int, str]:
    ws = ctx.workspace
    source = ctx.plugin_root / PAGE
    if not source.is_file():
        raise Refused(f"The board's page is missing from this build ({posix(source)}).",
                      fix="Install a complete build of the plugin; run `agentfactory doctor`.")
    try:
        ensure(ws, ctx.plugin_root, ctx.templates_override)
    except (BoardError, LockHeld, OSError) as exc:
        raise AFError(f"The board could not be written: {exc}", fix="Run `agentfactory board rebuild`.") from exc
    copy_page(ws, ctx.plugin_root)
    info = page_info(ws)
    if getattr(ctx.args, "open", False):
        info["opened"] = bool(webbrowser.open(info["url"]))
    return info, 0, f"Board page: {info['page']}"


def _h_rebuild(ctx: Any) -> tuple[Any, int, str]:
    ws = ctx.workspace
    client = getattr(ctx.args, "client", None)
    if client:
        ws.client(client)  # a usage error when there is no such readable client folder
    try:
        result = rebuild(ws, client=client, plugin_root=ctx.plugin_root, templates=ctx.templates_override)
    except (BoardError, OSError) as exc:
        raise AFError(f"The board could not be written: {exc}", fix="Close programs holding the board's files and retry.") from exc
    return result, 0, f"Board rebuilt: {result['files']} file(s) in {result['dir']}."
