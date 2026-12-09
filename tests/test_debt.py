"""Debt (SPEC 8.5): known versus new, building from findings, shrinking, sync only in audit flows."""

from __future__ import annotations

import datetime as _dt

import support
import support_lint as sl
from support_exam import scenario_text
from agentfactory import debt, lint
from agentfactory.errors import Refused
from agentfactory.util import atomic_write_json, read_json


def finding(rule, ok=False, severity="error", workflow="main", node=None):
    return {"rule": rule, "workflow": workflow, "node": node, "severity": severity, "pass": ok, "known": False,
            "detail": "" if ok else "Invented failure."}


class DebtCase(support.WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        self.fx = sl.LintFixture(self)

    def set_debt(self, *entries):
        atomic_write_json(self.fx.agent_dir / "debt.json", {"schema_version": 1, "findings": list(entries)})

    def entries(self):
        return read_json(self.fx.agent_dir / "debt.json")["findings"]


class KnownTests(DebtCase):
    def test_known_versus_new(self):
        known_debt = {"findings": [{"rule": "caller-policy", "workflow": "main", "node": None},
                                   {"rule": "no-disabled-nodes", "workflow": "main", "node": "Error Reply"},
                                   {"rule": "external-calls-handled", "workflow": "main", "node": "Meta: Send Text"}]}
        findings = [finding("caller-policy"), finding("error-workflow"),
                    finding("external-calls-handled", node="Meta: Send Text"),
                    finding("external-calls-handled", node="Other Call"),
                    finding("no-disabled-nodes", severity="warning", node="Error Reply"),
                    finding("manual-runs-saved", ok=True)]
        marked = debt.mark_known(findings, known_debt)
        self.assertEqual([f["known"] for f in marked], [True, False, True, False, False, False])
        self.assertFalse(any(f["known"] for f in findings), "mark_known must not change its input")

    def test_known_on_real_lint_findings(self):
        export = sl.good_export()
        export["settings"]["callerPolicy"] = "any"
        export["settings"].pop("errorWorkflow")
        findings = lint.run_agent(self.fx.client, "sales", {"main": export}, support.TEMPLATES)
        marked = debt.mark_known(findings, {"findings": [{"rule": "caller-policy", "workflow": "main", "node": None}]})
        failing = {f["rule"]: f["known"] for f in marked if not f["pass"]}
        self.assertEqual(failing, {"caller-policy": True, "error-workflow": False})


class FromFindingsTests(DebtCase):
    def test_only_failing_errors_become_debt(self):
        findings = [finding("caller-policy"), finding("overview-note", severity="warning"),
                    finding("manual-runs-saved", ok=True), finding("no-secrets", node="Meta: Send Text"),
                    finding("no-secrets", node="Meta: Send Text")]
        doc = debt.from_findings(findings, "20261208-001-review-sales", _dt.date(2026, 12, 8))
        self.assertEqual(doc["schema_version"], 1)
        self.assertEqual(doc["findings"], [
            {"rule": "caller-policy", "workflow": "main", "node": None, "since": "2026-12-08",
             "job": "20261208-001-review-sales"},
            {"rule": "no-secrets", "workflow": "main", "node": "Meta: Send Text", "since": "2026-12-08",
             "job": "20261208-001-review-sales"}])

    def test_existing_entries_keep_since_and_job(self):
        existing = {"findings": [{"rule": "caller-policy", "workflow": "main", "node": None,
                                  "since": "2026-11-01", "job": "20261101-001-adopt-sales"}]}
        doc = debt.from_findings([finding("caller-policy"), finding("error-workflow")], "20261208-002-review-sales",
                                 "2026-12-08", existing)
        self.assertEqual([(e["rule"], e["since"], e["job"]) for e in doc["findings"]],
                         [("caller-policy", "2026-11-01", "20261101-001-adopt-sales"),
                          ("error-workflow", "2026-12-08", "20261208-002-review-sales")])

    def test_write_round_trip(self):
        doc = debt.from_findings([finding("caller-policy")], "job-x", "2026-12-08")
        debt.write(self.fx.client.dir, "sales", doc)
        self.assertEqual(debt.load(self.fx.client.dir, "sales"), doc)


class ShrinkTests(DebtCase):
    def test_removes_entries_whose_rule_now_passes_and_never_adds(self):
        self.set_debt({"rule": "caller-policy", "workflow": "main", "node": None, "since": "2026-11-01", "job": "a"},
                      {"rule": "no-secrets", "workflow": "main", "node": "Meta: Send Text", "since": "2026-11-01",
                       "job": "a"},
                      {"rule": "agent-has-error-path", "workflow": "main", "node": "Sales Agent",
                       "since": "2026-11-01", "job": "a"})
        findings = [finding("caller-policy", ok=True), finding("no-secrets", node="Meta: Send Text"),
                    finding("error-workflow"),
                    finding("agent-has-error-path", severity="warning", node="Sales Agent")]
        removed = debt.shrink(self.fx.client.dir, "sales", findings)
        self.assertEqual([e["rule"] for e in removed], ["caller-policy"])
        self.assertEqual([e["rule"] for e in self.entries()], ["no-secrets", "agent-has-error-path"])

    def test_empty_findings_remove_nothing(self):
        self.set_debt({"rule": "caller-policy", "workflow": "main", "node": None, "since": "2026-11-01", "job": "a"})
        self.assertEqual(debt.shrink(self.fx.client.dir, "sales", []), [])
        self.assertEqual(len(self.entries()), 1)

    def test_nothing_to_remove_leaves_the_file_alone(self):
        self.set_debt({"rule": "caller-policy", "workflow": "main", "node": None, "since": "2026-11-01", "job": "a"})
        before = (self.fx.agent_dir / "debt.json").read_bytes()
        self.assertEqual(debt.shrink(self.fx.client.dir, "sales", [finding("caller-policy")]), [])
        self.assertEqual((self.fx.agent_dir / "debt.json").read_bytes(), before)


class SyncTests(DebtCase):
    def gate(self, job, structure, mode="audit"):
        atomic_write_json(self.fx.store.job_dir(job["id"]) / "gate.json",
                          {"pass": True, "mode": mode, "risk": "unknown", "structure": structure})

    def test_sync_in_an_audit_flow_sets_debt_to_failing_errors(self):
        self.set_debt({"rule": "caller-policy", "workflow": "main", "node": None, "since": "2026-11-01", "job": "old"},
                      {"rule": "execution-timeout", "workflow": "main", "node": None, "since": "2026-11-01",
                       "job": "old"})
        job = self.fx.new_job("review", weight=None)
        self.gate(job, [finding("caller-policy"), finding("error-workflow"), finding("overview-note", severity="warning"),
                        finding("no-secrets", ok=True)])
        code, out, _ = support.run_main(["debt", "sync", "--job", job["id"]], self.fx.tw.root)
        self.assertEqual(code, 0, out)
        self.assertEqual((out["added"], out["removed"], out["kept"]), (1, 1, 1))
        entries = self.entries()
        self.assertEqual([(e["rule"], e["job"]) for e in entries],
                         [("caller-policy", "old"), ("error-workflow", job["id"])])

    def test_sync_refused_outside_audit_flows(self):
        job = self.fx.new_job("bugfix")
        self.gate(job, [finding("caller-policy")], mode="light")
        with self.assertRaises(Refused) as ctx:
            debt.sync_job(self.fx.store, job["id"])
        self.assertIn("audit", ctx.exception.message)
        code, out, _ = support.run_main(["debt", "sync", "--job", job["id"]], self.fx.tw.root)
        self.assertEqual(code, 2)
        self.assertEqual(self.entries(), [])

    def test_sync_refused_before_the_gate(self):
        job = self.fx.new_job("review", weight=None)
        with self.assertRaises(Refused) as ctx:
            debt.sync_job(self.fx.store, job["id"])
        self.assertIn(f"agentfactory gate {job['id']}", ctx.exception.fix)

    def test_sync_refused_for_a_gate_of_another_mode(self):
        job = self.fx.new_job("review", weight=None)
        self.gate(job, [finding("caller-policy")], mode="full")
        with self.assertRaises(Refused):
            debt.sync_job(self.fx.store, job["id"])


class ScenarioDebtTests(support.WorkspaceTestCase):
    """Known-failing scenarios (SPEC 8.5): only the CLI writes them, only under an accepted decision."""

    def setUp(self):
        super().setUp()
        self.tw = self.make_workspace()
        self.client = self.tw.add_client()
        self.tw.add_agent(self.client, "sales")
        self.tw.write_scenario(self.client, "sales", "SC-003-extra.md", scenario_text("SC-003"))
        self.tw.write_scenario(self.client, "sales", "SC-004-draft.md", scenario_text("SC-004", status="draft"))
        self.folder = self.client.agent_dir("sales")

    def cli(self, *args):
        return support.run_main(["debt", *args], self.client.dir)

    def scenarios(self):
        return read_json(self.folder / "debt.json").get("scenarios")

    def test_mark_and_unmark(self):
        self.tw.add_decision(self.client, 2)
        code, out, _ = self.cli("mark-scenario", "--agent", "sales", "--scenario", "SC-003", "--decision", "2",
                                "--reason", "Does not resist injection yet; fix queued")
        self.assertEqual(code, 0, out)
        entries = self.scenarios()
        self.assertEqual([(e["scenario"], e["decision"]) for e in entries], [("SC-003", "0002")])
        self.assertEqual(entries[0]["reason"], "Does not resist injection yet; fix queued")
        self.assertRegex(entries[0]["since"], r"^\d{4}-\d{2}-\d{2}$")
        code, out, _ = self.cli("mark-scenario", "--agent", "sales", "--scenario", "SC-003", "--decision", "0002",
                                "--reason", "again")
        self.assertEqual(code, 2)  # already marked
        code, out, _ = self.cli("unmark-scenario", "--agent", "sales", "--scenario", "SC-003")
        self.assertEqual(code, 0, out)
        self.assertNotIn("scenarios", read_json(self.folder / "debt.json"))
        code, out, _ = self.cli("unmark-scenario", "--agent", "sales", "--scenario", "SC-003")
        self.assertEqual(code, 2)

    def test_refusals(self):
        args = ["mark-scenario", "--agent", "sales", "--decision", "0002", "--reason", "Fix queued"]
        code, out, _ = self.cli(*args, "--scenario", "SC-003")
        self.assertEqual(code, 2)  # no such decision
        self.tw.add_decision(self.client, 2, status="proposed")
        self.assertEqual(self.cli(*args, "--scenario", "SC-003")[0], 2)  # not accepted
        self.tw.add_decision(self.client, 2)
        self.assertEqual(self.cli(*args, "--scenario", "SC-404")[0], 2)  # no such scenario
        self.assertEqual(self.cli(*args, "--scenario", "SC-004")[0], 2)  # a draft never runs
        self.assertEqual(self.cli("mark-scenario", "--agent", "sales", "--scenario", "SC-003", "--decision", "0002",
                                  "--reason", "   ")[0], 2)
        self.assertNotIn("scenarios", read_json(self.folder / "debt.json"))

    def test_other_writers_keep_the_marks(self):
        self.tw.add_decision(self.client, 2)
        debt.mark_scenario(self.client.dir, "sales", "SC-003", "0002", "Fix queued", day="2026-12-09")
        existing = debt.load(self.client.dir, "sales")
        document = debt.from_findings([finding("caller-policy")], "20261209-001-x", day="2026-12-09", existing=existing)
        self.assertEqual([e["scenario"] for e in document["scenarios"]], ["SC-003"])
        debt.write(self.client.dir, "sales", document)
        self.assertEqual([e["scenario"] for e in self.scenarios()], ["SC-003"])
        # Removing a structure entry that now passes does not drop the mark.
        debt.shrink(self.client.dir, "sales", [finding("caller-policy", ok=True)])
        self.assertEqual([e["scenario"] for e in self.scenarios()], ["SC-003"])
        self.assertEqual(read_json(self.folder / "debt.json")["findings"], [])

    def test_shrink_removes_a_mark_whose_scenario_passed(self):
        self.tw.add_decision(self.client, 2)
        debt.mark_scenario(self.client.dir, "sales", "SC-003", "0002", "Fix queued", day="2026-12-09")
        removed = debt.shrink(self.client.dir, "sales", [], results=[{"scenario": "SC-003", "result": "fail"}])
        self.assertEqual(removed, [])
        removed = debt.shrink(self.client.dir, "sales", [], results=[{"scenario": "SC-003", "result": "pass"}])
        self.assertEqual([e["scenario"] for e in removed], ["SC-003"])
        self.assertNotIn("scenarios", read_json(self.folder / "debt.json"))
