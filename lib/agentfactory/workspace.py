"""The workspace and its clients (SPEC sections 3, 5.1 and 5.2).

* Discovery: the workspace is the nearest ancestor of the cwd that contains
  ``agentfactory.json`` (:func:`find_root`). ``--workspace`` names it directly.
* Client resolution: ``--client``, else the client whose folder contains the
  cwd, else the only client; otherwise exit 1 listing the clients
  (:func:`resolve_client`).
* ``workspace init`` and ``client init`` copy the plugin's templates at run
  time (root overridable: function parameter, then ``AGENTFACTORY_TEMPLATES_DIR``,
  then ``<plugin root>/templates``). They never overwrite a file.

This module is imported by the hook fast path: keep its imports light.

API: :func:`find_root`, :func:`open_workspace`, :class:`Workspace`,
:class:`Client`, :func:`resolve_client`, :func:`templates_root`,
:func:`copy_tree`, :func:`stamp_last_reviewed`, :func:`init_workspace`,
:func:`init_client`, :func:`list_clients`.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

from .errors import AFError, Refused, UsageError
from .util import SLUG_RE, atomic_write_json, atomic_write_text, posix, read_json, read_text, slugify, today

MARKER = "agentfactory.json"
STATE_DIR = ".agentfactory"
LANGUAGE_DEFAULT = "es"
TEMPLATES_ENV = "AGENTFACTORY_TEMPLATES_DIR"
BACKUP_MODES = ("git", "synced-folder", "none")


def find_root(start: Path | str | None) -> Path | None:
    """Nearest ancestor of ``start`` (itself included) holding ``agentfactory.json``."""
    if not start:
        return None
    try:
        current = Path(start).resolve()
    except OSError:
        return None
    for candidate in (current, *current.parents):
        if (candidate / MARKER).is_file():
            return candidate
    return None


class Workspace:
    """One workspace folder and its ``agentfactory.json``."""

    def __init__(self, root: Path, config: dict[str, Any] | None = None) -> None:
        self.root = Path(root).resolve()
        self._config = config

    @property
    def config(self) -> dict[str, Any]:
        if self._config is None:
            self._config = load_config(self.root)
        return self._config

    def reload(self) -> None:
        self._config = None

    def save_config(self) -> None:
        atomic_write_json(self.root / MARKER, self.config)

    @property
    def state_dir(self) -> Path:
        return self.root / STATE_DIR

    @property
    def captures_dir(self) -> Path:
        return self.state_dir / "captures"

    @property
    def locks_dir(self) -> Path:
        return self.state_dir / "locks"

    @property
    def clients_dir(self) -> Path:
        return self.root / "clients"

    @property
    def language(self) -> str:
        return str(self.config.get("language") or LANGUAGE_DEFAULT)

    def instances(self) -> dict[str, dict[str, Any]]:
        value = self.config.get("instances")
        return value if isinstance(value, dict) else {}

    def bound_prefixes(self) -> list[str]:
        out = []
        for entry in self.instances().values():
            prefix = entry.get("connector_prefix") if isinstance(entry, dict) else None
            if isinstance(prefix, str) and prefix:
                out.append(prefix)
        return out

    def instance_for_prefix(self, prefix: str) -> str | None:
        for label, entry in self.instances().items():
            if isinstance(entry, dict) and entry.get("connector_prefix") == prefix:
                return label
        return None

    @property
    def retention_days(self) -> int:
        value = (self.config.get("captures") or {}).get("retention_days")
        return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 14

    @property
    def backup(self) -> dict[str, Any]:
        value = self.config.get("backup")
        return value if isinstance(value, dict) else {"mode": "none"}

    def client_slugs(self) -> list[str]:
        if not self.clients_dir.is_dir():
            return []
        return sorted(p.name for p in self.clients_dir.iterdir()
                      if p.is_dir() and (p / "project.json").is_file())

    def client(self, slug: str) -> "Client":
        folder = self.clients_dir / slug
        if not slug or "/" in slug or "\\" in slug or slug.startswith(".") or not (folder / "project.json").is_file():
            raise UsageError(f"No client {slug!r} in this workspace.", fix=_clients_fix(self), clients=self.client_slugs())
        return Client(self, slug)


def load_config(root: Path) -> dict[str, Any]:
    path = Path(root) / MARKER
    try:
        data = read_json(path)
    except FileNotFoundError as exc:
        raise UsageError(f"{posix(path)} not found.", fix="Run `agentfactory workspace init`.") from exc
    except json.JSONDecodeError as exc:
        raise AFError(f"{MARKER} is not valid JSON ({exc.msg}, line {exc.lineno}).") from exc
    if not isinstance(data, dict):
        raise AFError(f"{MARKER} must be a JSON object.")
    return data


def open_workspace(explicit: str | Path | None = None, cwd: Path | None = None) -> Workspace:
    """The workspace named by ``--workspace``, or the one found above the cwd."""
    if explicit:
        root = Path(explicit).resolve()
        if not (root / MARKER).is_file():
            raise UsageError(f"{posix(root)} is not a workspace (no {MARKER}).",
                             fix="Run `agentfactory workspace init` there, or pass the right --workspace.")
        return Workspace(root)
    root = find_root(cwd or Path.cwd())
    if root is None:
        raise UsageError("Not inside an Agents Factory workspace (no agentfactory.json above the current folder).",
                         fix="Run `agentfactory workspace init` in the workspace folder, or pass --workspace <dir>.",
                         initialized=False)
    return Workspace(root)


class Client:
    """One client folder: ``clients/<slug>/``."""

    def __init__(self, ws: Workspace, slug: str) -> None:
        self.ws = ws
        self.slug = slug
        self.dir = ws.clients_dir / slug
        self._project: dict[str, Any] | None = None

    @property
    def project(self) -> dict[str, Any]:
        if self._project is None:
            from .project import load_project

            self._project = load_project(self.dir)
        return self._project

    @property
    def instance_label(self) -> str | None:
        """The client's n8n instance: ``project.json`` -> ``n8n.instance``.

        When that is null and the workspace has exactly one instance, that one.
        """
        label = ((self.project.get("n8n") or {}).get("instance"))
        if isinstance(label, str) and label:
            return label
        instances = self.ws.instances()
        return next(iter(instances)) if len(instances) == 1 else None

    @property
    def instance(self) -> dict[str, Any] | None:
        label = self.instance_label
        entry = self.ws.instances().get(label) if label else None
        return entry if isinstance(entry, dict) else None

    @property
    def jobs_dir(self) -> Path:
        return self.dir / "jobs"

    @property
    def agents_dir(self) -> Path:
        return self.dir / "agents"

    def agent_dir(self, slug: str) -> Path:
        return self.agents_dir / slug

    def agent_slugs(self) -> list[str]:
        if not self.agents_dir.is_dir():
            return []
        return sorted(p.name for p in self.agents_dir.iterdir() if p.is_dir() and (p / "agent.json").is_file())

    @property
    def events_path(self) -> Path:
        return self.dir / "events.jsonl"

    @property
    def queue_path(self) -> Path:
        return self.dir / "queue.md"


def _clients_fix(ws: Workspace) -> str:
    slugs = ws.client_slugs()
    if not slugs:
        return "This workspace has no clients yet: run `agentfactory client init --name \"...\"`."
    return "Pass --client with one of: " + ", ".join(slugs) + "."


def resolve_client(ws: Workspace, explicit: str | None = None, cwd: Path | None = None) -> Client:
    """``--client``, else the client folder containing the cwd, else the only client."""
    if explicit:
        return ws.client(explicit)
    here = Path(cwd or Path.cwd()).resolve()
    try:
        relative = here.relative_to(ws.clients_dir.resolve())
        if relative.parts:
            return ws.client(relative.parts[0])
    except ValueError:
        pass
    slugs = ws.client_slugs()
    if len(slugs) == 1:
        return ws.client(slugs[0])
    if not slugs:
        raise UsageError("This workspace has no clients yet.", fix=_clients_fix(ws), clients=[])
    raise UsageError("Several clients exist; say which one.", fix=_clients_fix(ws), clients=slugs)


# ---------------------------------------------------------------------------
# Templates


def templates_root(plugin_root: Path | None, override: Path | str | None = None) -> Path:
    """Where templates are read from: ``override``, then the env var, then ``<plugin>/templates``."""
    if override:
        return Path(override)
    env = os.environ.get(TEMPLATES_ENV)
    if env:
        return Path(env)
    if plugin_root is None:
        plugin_root = Path(__file__).resolve().parents[2]
    return Path(plugin_root) / "templates"


def require_template(root: Path, *parts: str) -> Path:
    path = Path(root).joinpath(*parts)
    if not path.exists():
        raise AFError(f"Template not found: {posix(path)}.",
                      fix="Reinstall the plugin, or point AGENTFACTORY_TEMPLATES_DIR at a templates folder.")
    return path


def copy_tree(src: Path, dst: Path, skip: tuple[str, ...] = ()) -> tuple[list[str], list[str]]:
    """Copy every file of ``src`` into ``dst`` without overwriting. Returns (created, kept).

    ``skip`` holds relative posix paths (files) not to copy. Paths returned are
    relative posix paths.
    """
    created: list[str] = []
    kept: list[str] = []
    src = Path(src)
    for current, dirs, files in os.walk(src):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        base = Path(current)
        for name in sorted(files):
            source = base / name
            relative = posix(source.relative_to(src))
            if relative in skip:
                continue
            target = Path(dst) / relative
            if target.exists():
                kept.append(relative)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            created.append(relative)
        for name in dirs:
            (Path(dst) / posix((base / name).relative_to(src))).mkdir(parents=True, exist_ok=True)
    return created, kept


def stamp_last_reviewed(folder: Path, files: list[str], day: Any = None) -> list[str]:
    """Set ``last_reviewed`` to today in the given Markdown files that carry that key."""
    from . import frontmatter

    day = day or today()
    stamped = []
    for relative in files:
        path = Path(folder) / relative
        if path.suffix.lower() != ".md":
            continue
        try:
            text = read_text(path)
            meta, _ = frontmatter.parse(text)
        except (OSError, frontmatter.FrontmatterError):
            continue
        if meta is not None and "last_reviewed" in meta:
            atomic_write_text(path, frontmatter.update(text, {"last_reviewed": day}))
            stamped.append(relative)
    return stamped


# ---------------------------------------------------------------------------
# Init commands


def init_workspace(target: Path, plugin_root: Path | None, language: str | None = None,
                   templates: Path | None = None) -> dict[str, Any]:
    """``workspace init``: copy ``templates/workspace/`` into ``target``; never overwrite."""
    target = Path(target).resolve()
    source = require_template(templates_root(plugin_root, templates), "workspace")
    existed = (target / MARKER).is_file()
    target.mkdir(parents=True, exist_ok=True)
    created, kept = copy_tree(source, target)
    (target / "clients").mkdir(exist_ok=True)
    if not (target / MARKER).is_file():
        raise AFError(f"templates/workspace has no {MARKER}.")
    if MARKER in created:
        config = load_config(target)
        if language:
            config["language"] = language
        config.setdefault("schema_version", 1)
        atomic_write_json(target / MARKER, config)
    elif language:
        kept_note = "agentfactory.json already existed; --language was not applied."
        return {"ok": True, "workspace": posix(target), "created": created, "kept": kept,
                "already_initialized": existed, "note": kept_note}
    return {"ok": True, "workspace": posix(target), "created": created, "kept": kept, "already_initialized": existed}


def init_client(ws: Workspace, name: str, plugin_root: Path | None, slug: str | None = None,
                language: str | None = None, templates: Path | None = None) -> dict[str, Any]:
    """``client init``: create ``clients/<slug>/`` from ``templates/client/``."""
    name = " ".join((name or "").split())
    if not name:
        raise UsageError("A client needs a name.", fix='Pass --name "...".')
    slug = slug or slugify(name, fallback="client")
    if not SLUG_RE.match(slug):
        raise UsageError(f"Invalid client slug {slug!r}: use lowercase letters, digits and dashes.")
    folder = ws.clients_dir / slug
    if (folder / "project.json").is_file():
        raise Refused(f"Client {slug!r} already exists.", fix="Choose another --slug, or work with the existing client.")
    source = require_template(templates_root(plugin_root, templates), "client")
    folder.mkdir(parents=True, exist_ok=True)
    created, kept = copy_tree(source, folder)
    project_path = folder / "project.json"
    try:
        project = read_json(project_path)
    except (OSError, json.JSONDecodeError) as exc:
        raise AFError(f"templates/client/project.json is missing or invalid: {exc}") from exc
    project["schema_version"] = project.get("schema_version") or 1
    project["name"] = name
    project["slug"] = slug
    project["language"] = language or ws.language
    atomic_write_json(project_path, project)
    stamped = stamp_last_reviewed(folder, created)
    return {"ok": True, "client": slug, "name": name, "path": posix(folder), "language": project["language"],
            "created": created, "kept": kept, "last_reviewed_set": stamped}


def list_clients(ws: Workspace) -> dict[str, Any]:
    from .util import read_json as _read

    out = []
    for slug in ws.client_slugs():
        client = Client(ws, slug)
        try:
            project = _read(client.dir / "project.json")
        except (OSError, json.JSONDecodeError):
            project = {}
        open_jobs = 0
        if client.jobs_dir.is_dir():
            for job_dir in client.jobs_dir.iterdir():
                try:
                    job = _read(job_dir / "job.json")
                except (OSError, json.JSONDecodeError):
                    continue
                if isinstance(job, dict) and job.get("status") not in ("done", "cancelled", "rejected", "split"):
                    open_jobs += 1
        out.append({"slug": slug, "name": project.get("name") if isinstance(project, dict) else None,
                    "language": project.get("language") if isinstance(project, dict) else None,
                    "path": posix(client.dir), "agents": client.agent_slugs(), "open_jobs": open_jobs})
    return {"workspace": posix(ws.root), "clients": out}


# ---------------------------------------------------------------------------
# Commands


def register(sub: Any, common: Any) -> None:
    from .runtime import group, leaf

    g = group(sub, "workspace", "Create the workspace.", common)
    p = leaf(g, "init", "Create agentfactory.json, .gitignore and clients/ here (never overwrites).", common)
    p.add_argument("--language")
    p.set_defaults(handler=_h_workspace_init)

    g = group(sub, "client", "Clients of the workspace.", common)
    p = leaf(g, "init", "Create a client folder from templates/client/.", common)
    p.add_argument("--name", required=True)
    p.add_argument("--slug")
    p.add_argument("--language")
    p.set_defaults(handler=_h_client_init)
    p = leaf(g, "list", "List the clients.", common)
    p.set_defaults(handler=_h_client_list)


def _h_workspace_init(ctx: Any) -> tuple[Any, int, str]:
    target = Path(ctx.args.workspace) if getattr(ctx.args, "workspace", None) else ctx.cwd
    result = init_workspace(target, ctx.plugin_root, language=ctx.args.language, templates=ctx.templates_override)
    verb = "already initialized" if result["already_initialized"] else "initialized"
    return result, 0, f"Workspace {verb} at {result['workspace']} ({len(result['created'])} files created)."


def _h_client_init(ctx: Any) -> tuple[Any, int, str]:
    result = init_client(ctx.workspace, ctx.args.name, ctx.plugin_root, slug=ctx.args.slug,
                         language=ctx.args.language, templates=ctx.templates_override)
    return result, 0, f"Client {result['client']} created at {result['path']}."


def _h_client_list(ctx: Any) -> tuple[Any, int, str]:
    return list_clients(ctx.workspace), 0, ""
