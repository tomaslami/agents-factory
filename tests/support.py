"""Shared helpers for the test suite (standard library only).

Builds throwaway workspaces, clients, agents and captures in a temporary
folder, following SPEC section 5, and offers a builder for a capture of each
connector tool. Waves 2 and 3 reuse these helpers.

Nothing here writes outside the temporary folder of the test that calls it.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
LIB = REPO / "lib"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
TEMPLATES = FIXTURES / "templates"
CONNECTOR = FIXTURES / "connector"
HOOKS = FIXTURES / "hooks"
CLI = REPO / "cli" / "agentfactory.py"
PREFIX = "mcp__demo_n8n__"

if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from agentfactory import agents, captures, flows as flowsmod, workspace  # noqa: E402
from agentfactory.util import atomic_write_json, atomic_write_text, iso, read_json, utc_now  # noqa: E402


def connector_sample(name: str) -> Any:
    """A synthetic connector response from ``tests/fixtures/connector/<name>.json``."""
    return json.loads((CONNECTOR / f"{name}.json").read_text(encoding="utf-8"))


def hook_payload(name: str, cwd: Path | str, outside: Path | str | None = None) -> str:
    """A hook payload from ``tests/fixtures/hooks/<name>.json`` with ``cwd`` filled in."""
    data = json.loads((HOOKS / f"{name}.json").read_text(encoding="utf-8"))
    if data.get("cwd") == "__WORKSPACE__":
        data["cwd"] = str(cwd)
    elif data.get("cwd") == "__OUTSIDE__":
        data["cwd"] = str(outside or cwd)
    return json.dumps(data)


def load_flows():
    return flowsmod.load(REPO)


class TempWorkspace:
    """A workspace in a temporary folder: ``root``, ``ws``, helpers to add a client, an agent, captures."""

    def __init__(self, base: Path, bind: bool = True, probe: bool = True) -> None:
        self.base = Path(base)
        self.root = self.base / "ws"
        workspace.init_workspace(self.root, REPO, templates=TEMPLATES)
        self.ws = workspace.Workspace(self.root)
        if bind:
            config = self.ws.config
            config.setdefault("instances", {})["main"] = {
                "connector_prefix": PREFIX, "probed_at": iso(utc_now()) if probe else None,
                "version": None, "plan": None, "credential_types": ["openAiApi", "postgres"]}
            self.ws.save_config()
            self.ws.reload()

    # -- clients and agents -------------------------------------------------

    def add_client(self, name: str = "Demo Shop", slug: str = "demo-shop") -> workspace.Client:
        workspace.init_client(self.ws, name, REPO, slug=slug, templates=TEMPLATES)
        return self.ws.client(slug)

    def add_agent(self, client: workspace.Client, slug: str = "sales", archetype: str = "customer-chat",
                  name: str = "Sales") -> dict[str, Any]:
        return agents.init_agent(client, slug, name, archetype, TEMPLATES)

    def bind_workflow(self, client: workspace.Client, agent: str, key: str = "main", workflow_id: str = "wfDemo001",
                      role: str = "main") -> None:
        """Write a binding directly (no capture needed)."""
        data = agents.load_agent(client.dir, agent)
        data.setdefault("workflows", []).append({"key": key, "role": role, "id": workflow_id,
                                                 "published_version": None, "published_at": None})
        agents.save_agent(client.dir, agent, data)

    # -- context -----------------------------------------------------------

    def fill_context(self, client: workspace.Client, key: str, status: str = "confirmed",
                     last_reviewed: _dt.date | str | None = None) -> Path:
        """Fill every required section of ``context/<key>.md``."""
        from agentfactory.context import REQUIRED_HEADINGS

        day = last_reviewed or utc_now().date()
        body = "".join(f"## {h}\nInvented answer for {h.lower()}.\n\n" for h in REQUIRED_HEADINGS[key])
        path = client.dir / "context" / f"{key}.md"
        atomic_write_text(path, f"---\ntype: {key}\nstatus: {status}\nsource: owner\nlast_reviewed: {day}\n"
                                f"unknown: []\n---\n{body}")
        return path

    def add_rule(self, client: workspace.Client, number: int = 1, status: str = "active",
                 scenarios: str = "[]") -> Path:
        rid = f"BR-{number:03d}"
        path = client.dir / "rules" / f"{rid}-demo-rule.md"
        atomic_write_text(path, f"---\nid: {rid}\ntitle: Demo rule {number}\nstatus: {status}\narea: sales\n"
                                f"agents: []\nscenarios: {scenarios}\nsource: owner\nlast_reviewed: 2026-12-01\n---\n"
                                "## Rule\nPrices are quoted only from the catalog.\n\n## Rationale\nInvented.\n\n"
                                "## Examples\nInvented.\n\n## Where it lives\nThe prompt.\n")
        return path

    def add_decision(self, client: workspace.Client, number: int = 1, status: str = "accepted") -> Path:
        did = f"{number:04d}"
        path = client.dir / "decisions" / f"{did}-demo-decision.md"
        atomic_write_text(path, f'---\nid: "{did}"\ntitle: Demo decision\nstatus: {status}\ndate: 2026-12-01\n'
                                "enforced_by: []\n---\n## Context\nInvented.\n\n## Decision\nInvented.\n\n"
                                "## Alternatives considered\nNone.\n\n## Consequences\nNone.\n")
        return path

    def write_scenario(self, client: workspace.Client, agent: str, name: str, text: str) -> Path:
        path = client.agent_dir(agent) / "tests" / name
        atomic_write_text(path, text)
        return path

    # -- captures ----------------------------------------------------------

    def capture(self, tool: str, tool_input: dict[str, Any] | None = None, response: Any = None,
                at: _dt.datetime | None = None, ok: bool | None = None, instance: str | None = "main",
                agent_type: str | None = None) -> captures.CaptureRef:
        """Write a capture of ``tool`` (default response: the connector sample of that tool)."""
        if response is None:
            response = default_response(tool)
        tool_input = default_input(tool) if tool_input is None else tool_input
        at = at or utc_now()
        doc = captures.build_capture(tool, tool_input, response, at=at, connector_prefix=PREFIX,
                                     instance=instance, agent_type=agent_type)
        if ok is not None:
            doc["ok"] = ok
        path = captures.write_capture(self.ws, doc, at)
        return ref_for(self.ws, path)


def ref_for(ws: Any, path: Path) -> captures.CaptureRef:
    """The :class:`CaptureRef` of a capture file."""
    for ref in captures.iter_captures(ws):
        if ref.path == path:
            return ref
    raise LookupError(f"no capture at {path}")


def default_input(tool: str) -> dict[str, Any]:
    return {
        "search_workflows": {"limit": 5},
        "list_credentials": {},
        "get_workflow_details": {"workflowId": "wfDemo001"},
        "get_workflow_version": {"workflowId": "wfDemo001", "versionId": "ver-001"},
        "get_workflow_history": {"workflowId": "wfDemo001"},
        # The real connector takes both ids; ``includeData`` is what a fetch with run data adds.
        "get_workflow_execution": {"workflowId": "wfDemo001", "executionId": "exec-501", "includeData": True},
        "search_workflow_executions": {"workflowId": "wfDemo001"},
        "create_workflow_from_code": {"code": "// invented"},
        "update_workflow": {"workflowId": "wfDemo001", "operations": [{"type": "updateNode"}]},
        "restore_workflow_version": {"workflowId": "wfDemo001", "versionId": "ver-001"},
        "test_workflow": {"workflowId": "wfDemo001"},
        "execute_workflow": {"workflowId": "wfDemo001", "executionMode": "manual"},
        "publish_workflow": {"workflowId": "wfDemo001"},
        "unpublish_workflow": {"workflowId": "wfDemo001"},
        "archive_workflow": {"workflowId": "wfDemo001"},
    }.get(tool, {})


def default_response(tool: str) -> Any:
    samples = {
        "search_workflows": "search_workflows", "list_credentials": "list_credentials",
        "get_workflow_details": "get_workflow_details_full", "get_workflow_version": "get_workflow_version",
        "get_workflow_history": "get_workflow_history", "get_workflow_execution": "get_workflow_execution",
        "search_workflow_executions": "search_workflow_executions",
    }
    if tool in samples:
        return connector_sample(samples[tool])
    if tool == "create_workflow_from_code":
        return {"workflow": {"id": "wfDemo009", "versionId": "ver-100", "nodes": []}}
    if tool in ("update_workflow", "restore_workflow_version"):
        return {"workflow": {"id": "wfDemo001", "versionId": "ver-003"}}
    if tool in ("test_workflow", "execute_workflow"):
        return {"executionId": "exec-600", "status": "success"}
    return {"success": True}


class WorkspaceTestCase(unittest.TestCase):
    """A test case with a fresh temporary folder (``self.tmp``) and the templates env var set."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aftest-")
        self.tmp = Path(self._tmp.name).resolve()
        self._env = mock_env({workspace.TEMPLATES_ENV: str(TEMPLATES)})
        self._env.__enter__()

    def tearDown(self) -> None:
        self._env.__exit__(None, None, None)
        self._tmp.cleanup()

    def make_workspace(self, bind: bool = True, probe: bool = True) -> TempWorkspace:
        return TempWorkspace(self.tmp, bind=bind, probe=probe)


@contextlib.contextmanager
def mock_env(values: dict[str, str | None]):
    old = {k: os.environ.get(k) for k in values}
    try:
        for key, value in values.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        yield
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def run_cli(args: list[str], cwd: Path, stdin: str | None = None, env: dict[str, str] | None = None
            ) -> tuple[int, Any, str]:
    """Run the CLI in a subprocess: ``(exit code, parsed stdout JSON or raw text, stderr)``."""
    full_env = dict(os.environ)
    full_env[workspace.TEMPLATES_ENV] = str(TEMPLATES)
    full_env["PYTHONIOENCODING"] = "utf-8"
    full_env.update(env or {})
    proc = subprocess.run([sys.executable, str(CLI), *args], cwd=str(cwd), input=stdin, capture_output=True,
                          text=True, encoding="utf-8", env=full_env, timeout=60)
    try:
        out = json.loads(proc.stdout) if proc.stdout.strip() else None
    except json.JSONDecodeError:
        out = proc.stdout
    return proc.returncode, out, proc.stderr


def run_main(args: list[str], cwd: Path) -> tuple[int, Any, str]:
    """Run ``cli.main`` in process (faster); stdout parsed as JSON."""
    from agentfactory import cli

    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(args, plugin_root=REPO, cwd=cwd)
    text = out.getvalue()
    try:
        data = json.loads(text) if text.strip() else None
    except json.JSONDecodeError:
        data = text
    return code, data, err.getvalue()


def write_json(path: Path, data: Any) -> Path:
    atomic_write_json(path, data)
    return path


__all__ = [
    "REPO", "LIB", "FIXTURES", "TEMPLATES", "CONNECTOR", "HOOKS", "PREFIX", "TempWorkspace", "WorkspaceTestCase",
    "connector_sample", "hook_payload", "load_flows", "default_input", "default_response", "run_cli", "run_main",
    "mock_env", "write_json", "read_json", "shutil",
]
