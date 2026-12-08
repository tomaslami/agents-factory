"""Helpers for the delivery, rollback and guard tests: a job at stage ``deliver`` with a gate verdict on disk.

The gate is not imported: the helper writes ``gate.json`` by hand (SPEC 8.6) and
records its summary with ``jobs.record_gate``, as the gate would. Exports are
built from synthetic captures documents (``support_export``). Every value is
invented; nothing here writes outside the test's temporary folder.
"""

from __future__ import annotations

import copy
import datetime as _dt
from typing import Any

import support
import support_export as sx
from agentfactory import agents, jobs, releases
from agentfactory import export as exportmod
from agentfactory.util import atomic_write_json, atomic_write_text, iso, utc_now

WF = sx.WF
WF_ERR = "wfDemoErr"
WF_UTIL = "wfDemoUtil"


def at(minutes_ago: float) -> _dt.datetime:
    return utc_now().replace(microsecond=0) - _dt.timedelta(minutes=minutes_ago)


GATE_AGO = 30  # the gate ran 30 minutes ago; captures after it are "newer"


def variant_nodes(variant: int) -> list[dict[str, Any]]:
    """The base graph; ``variant`` changes one parameter so that the content hash differs."""
    nodes = sx.base_nodes()
    if variant:
        sx.find(nodes, "Config: Hours")["parameters"]["hours"] = f"variant-{variant}"
    return nodes


def make_export(key: str = "main", workflow_id: str = WF, version: str = "ver-002", active: str | None = None,
                variant: int = 0, as_: str = "draft", prompt: str | None = None) -> dict[str, Any]:
    nodes = variant_nodes(variant)
    if prompt is not None:
        sx.find(nodes, "Agent")["parameters"]["options"]["systemMessage"] = prompt
    doc = {"tool": "get_workflow_details", "at": iso(at(40)), "input": {"workflowId": workflow_id},
           "response": sx.workflow_response(version, active, nodes=nodes, wf=workflow_id), "ok": True}
    return exportmod.build_export(doc, key, as_)


class DeliverCase(support.WorkspaceTestCase):
    """A workspace with one client and agent ``sales`` (customer-chat, workflow ``main``)."""

    def setUp(self) -> None:
        super().setUp()
        self.tw = self.make_workspace()
        self.client = self.tw.add_client()
        self.tw.add_agent(self.client, "sales")
        self.tw.bind_workflow(self.client, "sales", "main", WF)
        data = sx.declarations(agents.load_agent(self.client.dir, "sales"))
        agents.save_agent(self.client.dir, "sales", data)
        self.agent_dir = self.client.agent_dir("sales")
        self.flows = support.load_flows()
        self.store = jobs.JobStore(self.client, self.flows)

    # -- agent ---------------------------------------------------------------

    def agent(self) -> dict[str, Any]:
        return agents.load_agent(self.client.dir, "sales")

    def set_agent(self, **fields: Any) -> None:
        data = self.agent()
        data.update(fields)
        agents.save_agent(self.client.dir, "sales", data)

    def add_workflow(self, key: str, role: str, workflow_id: str) -> None:
        self.tw.bind_workflow(self.client, "sales", key, workflow_id, role=role)

    def set_published(self, key: str, version: str | None) -> None:
        data = self.agent()
        for wf in data["workflows"]:
            if wf["key"] == key:
                wf["published_version"] = version
                wf["published_at"] = iso(at(1000)) if version else None
        agents.save_agent(self.client.dir, "sales", data)

    def channel_ready(self, ready: bool = True) -> None:
        status = "confirmed" if ready else "draft"
        box = "x" if ready else " "
        atomic_write_text(self.agent_dir / "go-live.md",
                          f"---\nstatus: {status}\n---\n# Go-live checklist\n\n- [{box}] Handoff was tested\n")

    def write_prompt_files(self) -> None:
        folder = self.agent_dir / "prompts"
        atomic_write_text(folder / "system.md", "You are a demo assistant.\n")
        atomic_write_text(folder / "tools" / "search_catalog.md",
                          "Searches the demo catalog by keyword and returns matching items.\n")
        atomic_write_text(folder / "tools" / "create_order.md", "Creates an order in the demo shop system.\n")

    # -- releases ------------------------------------------------------------

    def release(self, exports: dict[str, dict[str, Any]], kind: str = "release", job: str = "20261201-001-demo",
                agent_json: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
        n = releases.next_number(self.agent_dir)
        snapshot = releases.write_snapshot(self.agent_dir, n, exports, agent_json or self.agent())
        record = {"job": job, "kind": kind, "snapshot": snapshot,
                  "workflows": {k: {"id": e["workflow_id"], "version_id": e["version_id"], "sha256": e["sha256"],
                                    "settings_sha256": e["settings_sha256"]} for k, e in exports.items()}}
        record.update(extra)
        return releases.append_release(self.agent_dir, record)

    # -- jobs ----------------------------------------------------------------

    def make_job(self, work_type: str = "enhancement", title: str = "Change demo hours",
                 stage: str = "deliver") -> dict[str, Any]:
        weight = self.flows.weights_for(work_type)[0]
        job = jobs.create(self.store, work_type, title, agent="sales", weight=weight)
        if stage:
            with self.store.mutate(job["id"]) as data:
                data["stage"] = stage
        return self.store.load(job["id"])

    def job_dir(self, job: dict[str, Any]):
        return self.store.job_dir(job["id"])

    def write_exports(self, job: dict[str, Any], exports: dict[str, dict[str, Any]], as_: str = "draft") -> None:
        for key, export in exports.items():
            export = dict(export, **{"as": as_})
            support.write_json(exportmod.export_path(self.job_dir(job), key, as_), export)

    def write_gate(self, job: dict[str, Any], drafts: dict[str, dict[str, Any]], passed: bool = True,
                   mode: str = "light", risk: str = "yellow", can_auto_publish: bool = False,
                   structure: list[dict[str, Any]] | None = None, ago: float = GATE_AGO,
                   write_drafts: bool = True) -> dict[str, Any]:
        """Write the draft exports, ``gate.json`` and the ``job.gate`` summary."""
        if write_drafts:
            self.write_exports(job, drafts, "draft")
        moment = iso(at(ago))
        versions = {k: {"workflow_id": e["workflow_id"], "version_id": e["version_id"], "sha256": e["sha256"]}
                    for k, e in drafts.items()}
        gate = {"pass": passed, "mode": mode, "risk": risk, "weight_required": "standard", "versions": versions,
                "can_auto_publish": can_auto_publish, "reviews_required": [], "reasons": [], "warnings": [],
                "rules": [], "structure": structure or [], "changes": [],
                "counts": {"nodes_changed": 1, "files_changed": 0},
                "exam": {"mode": mode, "scenarios": 4, "passed": 4, "failed": [], "skipped": [], "manual": [],
                         "executions": 6, "tokens": {"input": 1000, "output": 100, "cache_read": None},
                         "budget_exhausted": False, "imported_evidence": 0, "untested_behavior": False,
                         "uncalibrated_questions": []} if mode in ("full", "light") else None,
                "at": moment}
        atomic_write_json(self.job_dir(job) / "gate.json", gate)
        summary = {"pass": passed, "mode": mode, "risk": risk,
                   "versions": {k: v["version_id"] for k, v in versions.items()},
                   "can_auto_publish": can_auto_publish, "reviews_required": [], "at": moment}
        jobs.record_gate(self.store, job["id"], summary)
        return gate

    def approve(self, job: dict[str, Any], scope: str = "delivery") -> None:
        jobs.approve(self.store, job["id"], "Owner Demo", scope)

    def reload(self, job: dict[str, Any]) -> dict[str, Any]:
        return self.store.load(job["id"])

    # -- captures ------------------------------------------------------------

    def publish_capture(self, version: str, ago: float, workflow_id: str = WF, ok: bool = True):
        return self.tw.capture("publish_workflow", {"workflowId": workflow_id, "versionId": version},
                               {"success": ok}, at=at(ago), ok=ok)

    def read_capture(self, draft: str, active: str | None, ago: float, workflow_id: str = WF):
        return self.tw.capture("get_workflow_details", {"workflowId": workflow_id, "detailLevel": "execution"},
                               sx.execution_response(draft, active, wf=workflow_id), at=at(ago))

    def update_capture(self, ago: float, workflow_id: str = WF, settings: bool = False, version: str = "ver-009"):
        ops = [{"type": "setWorkflowSettings", "settings": {"executionTimeout": 60}}] if settings else \
            [{"type": "updateNode"}]
        return self.tw.capture("update_workflow", {"workflowId": workflow_id, "operations": ops},
                               {"workflow": {"id": workflow_id, "versionId": version}}, at=at(ago))


__all__ = ["WF", "WF_ERR", "WF_UTIL", "at", "GATE_AGO", "variant_nodes", "make_export", "DeliverCase", "copy"]
