"""Tests for the gate (SPEC 8.6): every step, every gate rule, each mode, the lock, reviews and auto-publish.

Each class builds its ready-for-the-gate workspace once (``support_gate.GateCase``)
and every test works on a fresh copy of it. All data is synthetic.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import shutil
import time
import unittest
from pathlib import Path

import support
import support_gate as sg
from agentfactory import debt as debtmod
from agentfactory import evidence, exam, jobs, lock
from agentfactory import export as exportmod
from agentfactory import gate as gatemod
from agentfactory.errors import Refused
from agentfactory.util import atomic_write_json, atomic_write_text, parse_iso, read_json

GATE_KEYS = {"pass", "mode", "risk", "weight_required", "versions", "can_auto_publish", "reviews_required",
             "reasons", "warnings", "rules", "structure", "changes", "counts", "exam", "at"}
EXAM_KEYS = {"mode", "scenarios", "passed", "failed", "known_failing", "skipped", "manual", "executions", "tokens",
             "budget_exhausted", "imported_evidence", "untested_behavior", "uncalibrated_questions", "results"}
RESULT_KEYS = {"scenario", "level", "runs", "passed", "result"}


def joined(verdict: dict) -> str:
    return " ".join(verdict["reasons"])


class GateTestMixin:
    fx: sg.GateFixture

    def assertFails(self, verdict: dict, *fragments: str) -> None:  # noqa: N802
        self.assertFalse(verdict["pass"], verdict["reasons"])
        text = joined(verdict)
        for fragment in fragments:
            self.assertIn(fragment, text)
        self.assertFalse(self.fx.gate_file()["pass"])
        self.assertIs(self.fx.load_job()["gate"]["pass"], False)

    def assertPasses(self, verdict: dict) -> None:  # noqa: N802
        self.assertTrue(verdict["pass"], verdict["reasons"])
        self.assertEqual(verdict["reasons"], [])

    def fresh_copy(self, name: str) -> sg.GateFixture:
        """Another fresh copy of the class workspace (for loops of cases inside one test)."""
        base = self.tmp / name
        shutil.copytree(self._root, base / "ws")
        return sg.GateFixture.reopen(base, self._state)


# ---------------------------------------------------------------------------
# By-risk flow on a live agent: the main path and the hard failures


class EnhancementGateTest(GateTestMixin, sg.GateCase):
    options = {"work_type": "enhancement", "weight": "fast"}

    def test_pass_writes_gate_json_and_job_gate(self):
        verdict = self.fx.gate()
        self.assertPasses(verdict)
        self.assertEqual(verdict["mode"], "light")
        self.assertEqual(verdict["risk"], "yellow")
        self.assertEqual(set(verdict), GATE_KEYS)
        self.assertEqual(set(verdict["exam"]), EXAM_KEYS)
        self.assertEqual(verdict["exam"]["mode"], "light")
        self.assertEqual(verdict["exam"]["passed"], 1)
        results = verdict["exam"]["results"]
        self.assertEqual(len(results), verdict["exam"]["scenarios"])
        self.assertTrue(all(set(r) == RESULT_KEYS for r in results))
        self.assertEqual([r["result"] for r in results], ["pass"])
        self.assertEqual(results[0]["passed"], results[0]["runs"])
        draft = exportmod.load_export(self.fx.job_dir, "main", "draft")
        self.assertEqual(verdict["versions"], {"main": {"workflow_id": sg.WF, "version_id": "ver-002",
                                                        "sha256": draft["sha256"]}})
        self.assertEqual(verdict["counts"], {"nodes_changed": 1, "files_changed": 0})
        self.assertEqual([(c["kind"], c["node"], c["risk"]) for c in verdict["changes"]],
                         [("node-parameters", "Error Reply", "yellow")])
        self.assertTrue(all(set(s) == {"rule", "workflow", "node", "severity", "pass", "known", "detail"}
                            for s in verdict["structure"]))
        self.assertEqual(self.fx.gate_file(), verdict)
        job = self.fx.load_job()
        self.assertEqual(job["risk"], "yellow")
        self.assertEqual(job["gate"], {"pass": True, "mode": "light", "risk": "yellow", "versions": {"main": "ver-002"},
                                       "can_auto_publish": False, "reviews_required": ["workflow", "conversation"],
                                       "at": verdict["at"]})
        self.assertEqual(job["history"][-1]["event"], "gate")
        self.assertFalse((self.fx.ws.locks_dir / lock.GATE_LOCK).exists())

    def test_weight_upgrade_never_downgrades(self):
        verdict = self.fx.gate()
        self.assertEqual(verdict["weight_required"], "standard")
        job = self.fx.load_job()
        self.assertEqual(job["weight"], "standard")
        self.assertIn("review", job["plan"])
        self.assertTrue(any("upgraded" in w for w in verdict["warnings"]))
        again = self.fx.gate()
        self.assertFalse(any("upgraded" in w for w in again["warnings"]))
        self.assertEqual(self.fx.load_job()["weight"], "standard")

    def test_cli_exit_codes(self):
        code, payload, _ = support.run_main(["gate", self.fx.jid], cwd=self.fx.tw.root)
        self.assertEqual(code, 0, payload)
        self.assertTrue(payload["pass"])
        atomic_write_text(self.fx.client.dir / "risk-map.json", '{"schema_version": 1, "rules": []}\n')
        code, payload, err = support.run_main(["gate", self.fx.jid[:12]], cwd=self.fx.tw.root)
        self.assertEqual(code, 2)
        self.assertFalse(payload["pass"])
        self.assertIn("Gate failed", err)

    def test_policy_files_changed_fail(self):
        for name, path in (("project", "project.json"), ("riskmap", "risk-map.json"),
                           ("debt", "agents/sales/debt.json")):
            with self.subTest(path):
                fx = self.fresh_copy(name)
                target = fx.client.dir / path
                data = read_json(target)
                data["invented"] = True
                atomic_write_json(target, data)
                verdict = fx.gate()
                self.assertFalse(verdict["pass"])
                self.assertIn(f"{path} was changed", joined(verdict))
                self.assertEqual(verdict["rules"], [])
                self.assertEqual(verdict["structure"], [])
                self.assertFalse(read_json(fx.job_dir / "gate.json")["pass"])

    def test_missing_file_baseline_fails(self):
        (self.fx.job_dir / "raw" / "baseline-files.json").unlink()
        self.assertFails(self.fx.gate(), "file baseline")

    def test_missing_draft_export_fails(self):
        exportmod.export_path(self.fx.job_dir, "main", "draft").unlink()
        self.assertFails(self.fx.gate(), "no draft export of workflow main", "--as draft")

    def test_stale_export_fails(self):
        self.fx.capture("update_workflow", {"workflowId": sg.WF, "operations": [{"type": "updateNode"}]},
                        agent_type=sg.BUILDER)
        self.assertFails(self.fx.gate(), "is stale", "update_workflow")

    def test_no_fresh_confirmation_fails(self):
        self.assertFails(self.fx.gate(advance=20 * 60), "no fresh confirmation", "older than 15 minutes")

    def test_attribution_other_role_fails(self):
        between = parse_iso(self.fx.times["build"])
        self.fx.capture("update_workflow", {"workflowId": sg.WF, "operations": [{"type": "addNode"}]},
                        agent_type="agentfactory:tester", at=between)
        verdict = self.fx.gate()
        self.assertFails(verdict, "Only the builder", "agentfactory:tester")
        self.assertEqual(verdict["rules"], [])

    def test_attribution_main_session_fails(self):
        between = parse_iso(self.fx.times["build"])
        self.fx.capture("restore_workflow_version", {"workflowId": sg.WF, "versionId": "ver-001"}, at=between)
        self.assertFails(self.fx.gate(), "restore_workflow_version", "no agent_type")

    def test_attribution_without_agent_type_warns(self):
        self.fx.rewrite_capture(self.fx.builder_capture(), lambda d: d.update(agent_type=None))
        verdict = self.fx.gate()
        self.assertPasses(verdict)
        self.assertTrue(any("carries an agent_type" in w for w in verdict["warnings"]))

    def test_attribution_accepts_bare_builder(self):
        self.fx.rewrite_capture(self.fx.builder_capture(), lambda d: d.update(agent_type="builder"))
        verdict = self.fx.gate()
        self.assertPasses(verdict)
        self.assertFalse(any("agent_type" in w for w in verdict["warnings"]))

    def test_new_structure_error_fails(self):
        atomic_write_text(self.fx.agent_dir / "prompts" / "system.md", "An invented prompt that differs.\n")
        verdict = self.fx.gate()
        self.assertFails(verdict, "prompts-match-files")
        failing = [s for s in verdict["structure"] if not s["pass"]]
        self.assertEqual([(s["rule"], s["known"]) for s in failing], [("prompts-match-files", False)])
        self.assertIn("prompt", verdict["reviews_required"])

    def test_known_debt_does_not_fail(self):
        atomic_write_text(self.fx.agent_dir / "prompts" / "system.md", "An invented prompt that differs.\n")
        finding = next(s for s in self.fx.gate()["structure"] if not s["pass"])
        debtmod.write(self.fx.client.dir, sg.SLUG, {"findings": [
            {"rule": finding["rule"], "workflow": finding["workflow"], "node": finding["node"],
             "since": "2026-12-01", "job": "20261201-001-invented"}]})
        self.fx.rebaseline()
        verdict = self.fx.gate()
        self.assertPasses(verdict)
        known = [s for s in verdict["structure"] if not s["pass"]]
        self.assertEqual([(s["rule"], s["known"]) for s in known], [("prompts-match-files", True)])
        self.assertTrue(any(w.startswith("Known debt") for w in verdict["warnings"]))

    def test_red_risk_needs_full_exam_and_security_review(self):
        atomic_write_json(self.fx.client.dir / "risk-map.json", {"schema_version": 1, "rules": [
            {"risk": "red", "nodes": ["Error *"], "reason": "Invented: replies to customers in trouble"}]})
        self.fx.rebaseline()
        verdict = self.fx.gate()
        self.assertEqual(verdict["risk"], "red")
        self.assertEqual(verdict["mode"], "full")
        self.assertFails(verdict, "a full exam is required")
        self.assertEqual(verdict["reviews_required"], ["workflow", "security", "conversation"])
        self.assertEqual(self.fx.load_job()["weight"], "full")

    def test_can_auto_publish_when_policy_allows(self):
        self.fx.edit_project(lambda p: p["publish"].update(auto_publish_risks=["green", "yellow"]))
        self.fx.rebaseline()
        verdict = self.fx.gate()
        self.assertPasses(verdict)
        self.assertTrue(verdict["can_auto_publish"])
        self.assertTrue(self.fx.load_job()["gate"]["can_auto_publish"])

    def test_can_auto_publish_false_for_imported_evidence(self):
        self.fx.edit_project(lambda p: p["publish"].update(auto_publish_risks=["yellow"]))
        self.fx.rebaseline()
        path = evidence.evidence_path(self.fx.job_dir, "SC-001", 1)
        doc = read_json(path)
        doc["imported"] = True
        atomic_write_json(path, doc)
        verdict = self.fx.gate()
        self.assertPasses(verdict)
        self.assertEqual(verdict["exam"]["imported_evidence"], 1)
        self.assertFalse(verdict["can_auto_publish"])

    def test_can_auto_publish_false_when_risk_not_listed(self):
        self.fx.edit_project(lambda p: p["publish"].update(auto_publish_risks=["green"]))
        self.fx.rebaseline()
        verdict = self.fx.gate()
        self.assertPasses(verdict)
        self.assertFalse(verdict["can_auto_publish"])

    def test_invalid_exam_each_way(self):
        def drop(path):
            return lambda fx: (fx.job_dir / path).unlink()

        def state(**fields):
            return lambda fx: fx.edit_exam_state(lambda s: s.update(fields))

        def evidence_fail(fx):
            path = evidence.evidence_path(fx.job_dir, "SC-001", 1)
            doc = read_json(path)
            doc.update(then_pass=False, **{"pass": False})
            atomic_write_json(path, doc)

        def manual(fx):
            fx.edit_exam_plan(lambda p: p["scenarios"].append(
                {"id": "SC-009", "file": "agents/sales/tests/SC-009-x.md", "level": "manual", "runs": 1, "tags": [],
                 "selected_by": ["full"], "steps": 1, "judge": 0, "skipped": None}))

        def frozen(fx):
            path = fx.agent_dir / "tests" / "SC-001-smoke-check.md"
            atomic_write_text(path, path.read_text(encoding="utf-8") + "\n")

        def versions(fx):
            fx.edit_exam_state(lambda s: s["versions"]["main"].update(version_id="ver-077"))

        cases = [
            ("not planned", drop(exam.PLAN_FILE), "No exam was planned"),
            ("not begun", state(begun_at=None), "never begun"),
            ("not ended", state(ended_at=None), "has not ended"),
            ("void", state(void=True, void_reason="invented edit"), "is void"),
            ("other version", versions, "ran on version ver-077"),
            ("frozen", frozen, "changed after the exam was planned"),
            ("incomplete", drop(f"raw/evidence/{evidence.evidence_path(Path('.'), 'SC-001', 1).name}"),
             "No result yet"),
            ("failed", evidence_fail, "Scenarios failed: SC-001"),
            ("manual", manual, "Manual scenarios not recorded: SC-009"),
            ("budget", state(budget_exhausted=True), "budget was spent"),
        ]
        for i, (label, mutate, fragment) in enumerate(cases):
            with self.subTest(label):
                fx = self.fresh_copy(f"exam{i}")
                mutate(fx)
                verdict = fx.gate()
                self.assertFalse(verdict["pass"])
                self.assertIn(fragment, joined(verdict))

    def test_manual_not_run_is_untested_behavior(self):
        """A manual scenario nobody could run: not a failure, but the gate cannot call that behavior tested."""
        self.fx.edit_project(lambda p: p["publish"].update(auto_publish_risks=["green", "yellow", "red"]))
        self.fx.rebaseline()
        # Red risk asks for a full exam, as it does for a skipped behavior scenario.
        self.fx.edit_exam_plan(lambda p: (p["scenarios"].append(
            {"id": "SC-009", "file": "agents/sales/tests/SC-009-x.md", "level": "manual", "runs": 1, "tags": [],
             "selected_by": ["full"], "steps": 1, "judge": 0, "skipped": None}), p.update(mode="full")))
        self.fx.edit_exam_state(lambda s: s.setdefault("manual", {}).update(
            {"SC-009": {"result": "not-run", "by": "Owner Demo", "at": "2026-12-08T10:05:00Z",
                        "reason": "There is no test environment for the invoicing system"}}))
        verdict = self.fx.gate()
        self.assertPasses(verdict)
        self.assertEqual(verdict["risk"], "red")
        self.assertTrue(verdict["exam"]["untested_behavior"])
        self.assertEqual(verdict["exam"]["failed"], [])
        self.assertIn("untested-behavior", [c["kind"] for c in verdict["changes"]])
        self.assertIn({"scenario": "SC-009", "level": "manual", "runs": 1, "passed": 0, "result": "manual-not-run"},
                      verdict["exam"]["results"])
        self.assertTrue(any("SC-009" in w and "no test environment" in w for w in verdict["warnings"]),
                        verdict["warnings"])
        self.assertFalse(verdict["can_auto_publish"])

    def fail_scenario(self, fx):
        path = evidence.evidence_path(fx.job_dir, "SC-001", 1)
        doc = read_json(path)
        doc.update(then_pass=False, **{"pass": False})
        atomic_write_json(path, doc)

    def mark_known_failing(self, fx, scenario="SC-001"):
        fx.tw.add_decision(fx.client, 2)
        atomic_write_json(fx.agent_dir / "debt.json", {
            "schema_version": 1, "findings": [],
            "scenarios": [{"scenario": scenario, "reason": "The prompt does not resist injection yet; fix queued",
                           "decision": "0002", "since": "2026-12-01"}]})
        fx.edit_project(lambda p: p["publish"].update(auto_publish_risks=["green", "yellow", "red"]))
        fx.rebaseline()

    def test_known_failing_scenario_does_not_fail_the_gate(self):
        """The owner accepted that SC-001 fails for now: the exam still runs it, the gate does not fail on it,
        and nothing publishes without a person while it fails."""
        self.fail_scenario(self.fx)
        self.assertFails(self.fx.gate(), "Scenarios failed: SC-001")
        fx = self.fresh_copy("known")
        self.fail_scenario(fx)
        self.mark_known_failing(fx)
        verdict = fx.gate()
        self.assertPasses(verdict)
        self.assertEqual(verdict["exam"]["failed"], [])
        self.assertEqual(verdict["exam"]["known_failing"], ["SC-001"])
        self.assertEqual([r["result"] for r in verdict["exam"]["results"]], ["fail"])
        self.assertTrue(any("Known failing" in w and "SC-001" in w and "injection" in w for w in verdict["warnings"]),
                        verdict["warnings"])
        self.assertFalse(verdict["can_auto_publish"])

    def test_known_failing_that_passes_asks_to_remove_the_mark(self):
        self.mark_known_failing(self.fx)
        verdict = self.fx.gate()
        self.assertPasses(verdict)
        self.assertEqual(verdict["exam"]["known_failing"], [])
        self.assertTrue(any("SC-001" in w and "unmark-scenario" in w for w in verdict["warnings"]), verdict["warnings"])

    def test_another_failing_scenario_still_fails(self):
        self.fail_scenario(self.fx)
        self.mark_known_failing(self.fx, scenario="SC-777")
        self.assertFails(self.fx.gate(), "Scenarios failed: SC-001")

    def test_a_job_that_marks_known_failing_fails_the_gate(self):
        """Marking is its own conversation with the owner, not something a job does along the way."""
        self.fx.tw.add_decision(self.fx.client, 2)
        atomic_write_json(self.fx.agent_dir / "debt.json", {
            "schema_version": 1, "findings": [],
            "scenarios": [{"scenario": "SC-001", "reason": "x", "decision": "0002", "since": "2026-12-09"}]})
        self.assertFails(self.fx.gate(), "debt.json was changed")

    def test_paused_scenarios_are_listed_in_every_job(self):
        self.fx.tw.add_decision(self.fx.client, 3)
        self.fx.scenario("SC-005", "paused-case", level="behavior", status="paused", extra='waived_by: "0003"')
        verdict = self.fx.gate()
        self.assertTrue(any("SC-005" in w and "0003" in w and "not watched" in w for w in verdict["warnings"]),
                        verdict["warnings"])

    def test_lock_held_is_refused(self):
        path = self.fx.ws.locks_dir / lock.GATE_LOCK
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"pid": os.getpid(), "token": "other", "started_at": "2026-12-08T10:00:00Z",
                                    "started_epoch": time.time(), "job": "20261208-009-other",
                                    "client": "demo-shop"}), encoding="utf-8")
        with self.assertRaises(Refused) as caught:
            self.fx.gate()
        self.assertIn("20261208-009-other", caught.exception.message)
        self.assertIn(str(os.getpid()), caught.exception.message)
        self.assertFalse((self.fx.job_dir / "gate.json").exists())
        self.assertTrue(path.exists())
        code, payload, _ = support.run_main(["gate", self.fx.jid], cwd=self.fx.tw.root)
        self.assertEqual(code, 2)
        self.assertTrue(payload["refused"])

    def test_stale_lock_is_taken_over(self):
        path = self.fx.ws.locks_dir / lock.GATE_LOCK
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"pid": 999999991, "token": "dead", "started_epoch": time.time()}),
                        encoding="utf-8")
        verdict = self.fx.gate()
        self.assertPasses(verdict)
        self.assertTrue(any("stale gate lock" in w for w in verdict["warnings"]))
        self.assertFalse(path.exists())

    def test_finished_job_is_refused(self):
        jobs.set_status(self.fx.store, self.fx.jid, "cancelled", "invented")
        with self.assertRaises(Refused):
            self.fx.gate()


# ---------------------------------------------------------------------------
# Mode full and scenarios-must-not-change


class RefactorGateTest(GateTestMixin, sg.GateCase):
    options = {"work_type": "refactor", "weight": "standard"}

    def test_full_mode_passes(self):
        verdict = self.fx.gate()
        self.assertPasses(verdict)
        self.assertEqual(verdict["mode"], "full")
        self.assertEqual(verdict["exam"]["mode"], "full")
        self.assertEqual(verdict["rules"], [{"rule": "scenarios-must-not-change", "pass": True, "detail": ""}])

    def test_scenario_changed_fails_the_rule(self):
        self.fx.scenario("SC-003", "extra", level="plumbing", then=[f"node_ran: {sg.RAN}"])
        verdict = self.fx.gate()
        self.assertFails(verdict, "scenarios-must-not-change", "SC-003-extra.md (added)")
        self.assertEqual(verdict["rules"][0]["pass"], False)


# ---------------------------------------------------------------------------
# failing-scenario-first and rule-registered


class BusinessRuleGateTest(GateTestMixin, sg.GateCase):
    options = {"work_type": "business-rule", "weight": "standard", "add_scenario": "plumbing", "add_rule": True}

    def baseline_doc(self) -> Path:
        return evidence.evidence_path(self.fx.job_dir, "SC-002", 1, "baseline")

    def test_pass_with_failing_baseline_and_rule(self):
        verdict = self.fx.gate()
        self.assertPasses(verdict)
        rules = {r["rule"]: r for r in verdict["rules"]}
        self.assertEqual(list(rules), ["failing-scenario-first", "rule-registered"])
        self.assertIn("SC-002: baseline failed", rules["failing-scenario-first"]["detail"])
        self.assertEqual(rules["rule-registered"]["detail"], "rules/BR-001-demo-rule.md")

    def test_rule_not_registered_fails(self):
        (self.fx.client.dir / "rules" / "BR-001-demo-rule.md").unlink()
        self.assertFails(self.fx.gate(), "rule-registered", "rules index")

    def test_baseline_missing_fails(self):
        self.baseline_doc().unlink()
        self.assertFails(self.fx.gate(), "failing-scenario-first", "no baseline run of SC-002", "--phase baseline")

    def test_baseline_that_passed_fails(self):
        path = self.baseline_doc()
        doc = read_json(path)
        doc.update(then_pass=True, checks=[], **{"pass": True})
        atomic_write_json(path, doc)
        self.assertFails(self.fx.gate(), "failing-scenario-first", "baseline passed")

    def test_scenario_changed_after_the_plan_does_not_count(self):
        path = self.fx.agent_dir / "tests" / "SC-002-new-case.md"
        atomic_write_text(path, path.read_text(encoding="utf-8") + "\n")
        verdict = self.fx.gate()
        self.assertFails(verdict, "changed after the exam plan was frozen")


class BusinessRuleWithoutScenarioTest(GateTestMixin, sg.GateCase):
    options = {"work_type": "business-rule", "weight": "standard", "add_rule": True}

    def test_no_new_scenario_fails(self):
        verdict = self.fx.gate()
        self.assertFails(verdict, "failing-scenario-first", "added or changed no scenario")
        self.assertEqual(verdict["rules"][1], {"rule": "rule-registered", "pass": True,
                                               "detail": "rules/BR-001-demo-rule.md"})


class NoTestDoorGateTest(GateTestMixin, sg.GateCase):
    options = {"work_type": "business-rule", "weight": "standard", "add_scenario": "behavior", "add_rule": True,
               "door": False, "customer_facing": False, "exam_mode": "full"}

    def test_baseline_not_runnable_passes_as_untested_behavior(self):
        self.fx.edit_project(lambda p: p["publish"].update(auto_publish_risks=["green", "yellow", "red"]))
        self.fx.rebaseline()
        verdict = self.fx.gate()
        self.assertPasses(verdict)
        self.assertEqual(verdict["rules"][0], {"rule": "failing-scenario-first", "pass": True,
                                               "detail": "baseline-not-runnable"})
        self.assertTrue(verdict["exam"]["untested_behavior"])
        self.assertEqual(verdict["exam"]["skipped"], [{"scenario": "SC-002", "reason": "no-test-door"}])
        skipped = [r for r in verdict["exam"]["results"] if r["scenario"] == "SC-002"]
        self.assertEqual([(r["result"], r["passed"]) for r in skipped], [("skipped", 0)])
        self.assertEqual(verdict["risk"], "red")
        self.assertIn("untested-behavior", [c["kind"] for c in verdict["changes"]])
        self.assertEqual(verdict["weight_required"], "full")
        self.assertEqual(self.fx.load_job()["weight"], "full")
        self.assertEqual(verdict["reviews_required"], ["workflow", "security"])
        self.assertFalse(verdict["can_auto_publish"])


# ---------------------------------------------------------------------------
# Mode restore and draft-equals-snapshot


class RollbackGateTest(GateTestMixin, sg.GateCase):
    options = {"work_type": "rollback", "rollback": True}

    def test_restore_passes(self):
        verdict = self.fx.gate()
        self.assertPasses(verdict)
        self.assertEqual(verdict["mode"], "restore")
        self.assertEqual(verdict["exam"]["mode"], None)
        self.assertEqual(verdict["rules"], [{"rule": "draft-equals-snapshot", "pass": True, "detail": "release 1"}])

    def test_draft_differs_from_snapshot_fails(self):
        atomic_write_json(self.fx.job_dir / "rollback.json", {"release": 2})
        self.assertFails(self.fx.gate(), "draft-equals-snapshot", "differs from its snapshot in release 2")

    def test_missing_rollback_plan_fails(self):
        (self.fx.job_dir / "rollback.json").unlink()
        self.assertFails(self.fx.gate(), "draft-equals-snapshot", "rollback plan --job")

    def test_only_prompts_match_files_can_fail(self):
        def irreversible(agent):
            agent["ai"]["tools"][0]["effect"] = "irreversible"

        self.fx.edit_agent(irreversible)
        verdict = self.fx.gate()
        self.assertPasses(verdict)
        failing = [s["rule"] for s in verdict["structure"] if not s["pass"]]
        self.assertIn("irreversible-tools-gated", failing)
        self.assertTrue(any("not blocking in mode restore" in w for w in verdict["warnings"]))
        atomic_write_text(self.fx.agent_dir / "prompts" / "system.md", "An invented prompt that differs.\n")
        self.assertFails(self.fx.gate(), "prompts-match-files")


# ---------------------------------------------------------------------------
# Mode audit and no-workflow-changes


class ReviewGateTest(GateTestMixin, sg.GateCase):
    options = {"work_type": "review", "weight": "standard", "change": False}

    def test_audit_passes_with_unknown_risk(self):
        verdict = self.fx.gate()
        self.assertPasses(verdict)
        self.assertEqual(verdict["mode"], "audit")
        self.assertEqual(verdict["risk"], "unknown")
        self.assertEqual(verdict["changes"], [])
        self.assertEqual(verdict["rules"], [{"rule": "no-workflow-changes", "pass": True, "detail": ""}])
        self.assertEqual(verdict["reviews_required"], ["workflow", "prompt", "security"])
        self.assertTrue(any("on the live exports" in w for w in verdict["warnings"]))
        self.assertEqual(self.fx.load_job()["risk"], "unknown")

    def test_audit_findings_never_fail(self):
        atomic_write_text(self.fx.agent_dir / "prompts" / "system.md", "An invented prompt that differs.\n")
        verdict = self.fx.gate()
        self.assertPasses(verdict)
        self.assertIn("prompts-match-files", [s["rule"] for s in verdict["structure"] if not s["pass"]])

    def test_draft_change_fails_no_workflow_changes(self):
        between = parse_iso(self.fx.times["build"])
        self.fx.capture("update_workflow", {"workflowId": sg.WF, "operations": [{"type": "updateNode"}]},
                        agent_type=sg.BUILDER, at=between)
        self.assertFails(self.fx.gate(), "no-workflow-changes", "update_workflow on main")

    def test_settings_change_fails_no_workflow_changes(self):
        between = parse_iso(self.fx.times["build"])
        self.fx.capture("update_workflow", {"workflowId": sg.WF, "operations": [{"type": "setWorkflowSettings"}]},
                        agent_type=sg.BUILDER, at=between)
        self.assertFails(self.fx.gate(), "no-workflow-changes")

    def test_missing_start_export_fails(self):
        exportmod.export_path(self.fx.job_dir, "main", "start").unlink()
        self.assertFails(self.fx.gate(), "no start export of main",
                         f"agentfactory export take --job {self.fx.jid} --as start")


# ---------------------------------------------------------------------------
# Mode none


class NoGateTest(support.WorkspaceTestCase):
    def test_flow_without_gate_is_refused(self):
        tw = self.make_workspace()
        client = tw.add_client()
        store = jobs.JobStore(client, support.load_flows())
        job = jobs.create(store, "new-client", "Onboard an invented client")
        with self.assertRaises(Refused) as caught:
            gatemod.run(store, job["id"])
        self.assertIn("no gate", caught.exception.message)
        code, payload, _ = support.run_main(["gate", job["id"]], cwd=tw.root)
        self.assertEqual(code, 2)
        self.assertTrue(payload["refused"])


# ---------------------------------------------------------------------------
# Pure helpers: reviews_required, prompt_changed, can_auto_publish, is_builder


class ReviewsRequiredTest(unittest.TestCase):
    flows = support.load_flows()

    def agent(self, cf=True, door=True, **ai):
        return {"customer_facing": cf, "test_door": {"trigger_node": "Door"} if door else None,
                "workflows": [{"key": "main", "role": "main", "id": "wf1"}, {"key": "helper", "role": "sub", "id": "wf2"}],
                "ai": {"model_nodes": ["Model"], "tools": [{"name": "find_items", "node": "find_items"}], **ai}}

    def reviews(self, changes=(), risk="green", work_type="enhancement", **agent):
        return gatemod.reviews_required(self.flows, work_type, self.agent(**agent), list(changes), risk)

    def test_always(self):
        self.assertEqual(self.reviews(), ["workflow"])

    def test_if_prompt_changed(self):
        for change in ({"kind": "prompt-file", "workflow": None}, {"kind": "tool-file", "workflow": None},
                       {"kind": "agent-declaration", "workflow": None, "detail": {"area": "ai.tools", "action": "added"}},
                       {"kind": "agent-declaration", "workflow": None, "detail": {"area": "ai.model_nodes"}},
                       {"kind": "node-added", "workflow": "main", "node": "find_items"},
                       {"kind": "node-parameters", "workflow": "main", "node": "Model"}):
            with self.subTest(change["kind"]):
                self.assertEqual(self.reviews([change]), ["workflow", "prompt"])
        self.assertEqual(self.reviews([{"kind": "node-moved", "workflow": "main", "node": "Model"}]), ["workflow"])

    def test_removed_tool_from_previous_declaration(self):
        previous = {"ai": {"tools": [{"name": "old_tool", "node": "old_tool"}]}}
        change = {"kind": "node-removed", "workflow": "main", "node": "old_tool"}
        self.assertTrue(gatemod.prompt_changed([change], self.agent(), previous))
        self.assertFalse(gatemod.prompt_changed([change], self.agent()))

    def test_if_risk_red_and_customer_facing(self):
        self.assertEqual(self.reviews(risk="red"), ["workflow", "security", "conversation"])
        self.assertEqual(self.reviews(risk="yellow"), ["workflow", "conversation"])
        self.assertEqual(self.reviews(risk="yellow", cf=False), ["workflow"])
        self.assertEqual(self.reviews(risk="green"), ["workflow"])

    def test_conversation_dropped_without_test_door(self):
        self.assertEqual(self.reviews(risk="red", door=False), ["workflow", "security"])
        self.assertEqual(self.reviews(work_type="voice", door=False), ["workflow", "prompt"])

    def test_extra_reviews_in_lens_order_without_duplicates(self):
        self.assertEqual(self.reviews([{"kind": "prompt-file"}], risk="red", work_type="new-agent"),
                         ["workflow", "prompt", "security", "conversation"])
        self.assertEqual(self.reviews(work_type="voice"), ["workflow", "prompt", "conversation"])


class CanAutoPublishTest(unittest.TestCase):
    agent = {"workflows": [{"key": "main", "role": "main"}, {"key": "helper", "role": "sub"}]}
    project = {"publish": {"auto_publish_risks": ["green", "yellow"]}}

    def check(self, passed=True, risk="green", project=None, approval="policy", exam=None, changes=()):
        exam = {"untested_behavior": False, "imported_evidence": 0, **(exam or {})}
        return gatemod.can_auto_publish(passed, risk, project or self.project, approval, exam, list(changes),
                                        self.agent)

    def test_every_condition(self):
        self.assertEqual(self.check(), (True, []))
        self.assertFalse(self.check(passed=False)[0])
        self.assertFalse(self.check(risk="red")[0])
        self.assertFalse(self.check(project={"publish": {"auto_publish_risks": []}})[0])
        self.assertFalse(self.check(approval="always")[0])
        self.assertFalse(self.check(exam={"untested_behavior": True})[0])
        self.assertFalse(self.check(exam={"imported_evidence": 2})[0])
        ok, warnings = self.check(changes=[{"workflow": "helper", "kind": "node-parameters"}])
        self.assertFalse(ok)
        self.assertIn("role sub", warnings[0])
        self.assertTrue(self.check(changes=[{"workflow": "main", "kind": "node-parameters"}])[0])

    def test_is_builder(self):
        for value, expected in (("builder", True), ("agentfactory:builder", True), ("x:builder", True),
                                ("agentfactory:tester", False), (None, False), ("", False), ("builders", False)):
            self.assertIs(gatemod.is_builder(value), expected, value)


if __name__ == "__main__":
    unittest.main()
