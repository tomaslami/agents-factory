"""The job state machine: every refusal of SPEC 6.2, history, events.jsonl, baseline."""

from __future__ import annotations

import datetime as _dt
import json

import support
from agentfactory import baseline, events, jobs
from agentfactory.errors import Refused, UsageError
from agentfactory.util import iso, read_json, utc_now


class JobTestCase(support.WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        self.tw = self.make_workspace()
        self.client = self.tw.add_client()
        self.tw.add_agent(self.client, "sales")
        self.tw.bind_workflow(self.client, "sales")
        self.flows = support.load_flows()
        self.store = jobs.JobStore(self.client, self.flows)

    def new(self, work_type="bugfix", weight="fast", agent="sales", title="Quotes old prices"):
        return jobs.create(self.store, work_type, title, agent=agent, weight=weight)

    def folder(self, job):
        return self.store.job_dir(job["id"])

    def write(self, job, name, text="Written.\n"):
        (self.folder(job) / name).write_text(text, encoding="utf-8")

    def ready_preflight(self, job, ready=True):
        support.write_json(self.folder(job) / "preflight.json", {"ready": ready, "blocking": [] if ready else ["business"]})

    def to_stage(self, job, stage):
        """Advance through content stages, writing what each needs, until ``stage``."""
        while True:
            current = self.store.load(job["id"])
            if current["stage"] == stage:
                return current
            st = current["stage"]
            if st == "preflight":
                self.ready_preflight(job)
            elif st in jobs.CONTENT_STAGES:
                self.write(job, self.flows.artifact(st))
            elif st == "verify":
                self.gate(job)
            elif st == "review":
                for lens in jobs.required_lenses(current):
                    self.write(job, f"review-{lens}.md", "Verdict: pass\n")
                    jobs.record_review(self.store, job["id"], lens)
            elif st == "deliver":
                jobs.record_delivery(self.store, job["id"], "published")
                self.write(job, self.flows.artifact("deliver"))
            if self.store.load(job["id"]).get("stage") != "deliver" and self.flows_next(current) == "deliver":
                jobs.approve(self.store, job["id"], by="Owner Demo")
            jobs.advance(self.store, job["id"])

    def flows_next(self, job):
        plan = job["plan"]
        index = plan.index(job["stage"])
        return plan[index + 1] if index + 1 < len(plan) else None

    def gate(self, job, passed=True, can_auto=False, reviews=None, at=None):
        return jobs.record_gate(self.store, job["id"], {
            "pass": passed, "mode": "by-risk", "risk": "green", "versions": {"main": "ver-002"},
            "can_auto_publish": can_auto, "reviews_required": reviews or ["workflow"],
            "at": iso(at or utc_now())})

    def refused(self, fn, *args, **kwargs):
        with self.assertRaises(Refused) as ctx:
            fn(*args, **kwargs)
        return ctx.exception


class CreateTests(JobTestCase):
    def test_created_at_first_stage(self):
        job = self.new()
        self.assertEqual((job["stage"], job["status"], job["attempt"], job["max_attempts"]),
                         ("preflight", "active", 1, 3))
        self.assertEqual(job["plan"], self.flows.plan("bugfix", "fast"))
        self.assertTrue(job["customer_facing"])  # from the agent
        folder = self.folder(job)
        self.assertTrue((folder / "raw").is_dir())
        self.assertTrue((folder / "request.md").read_text(encoding="utf-8").startswith("# Request"))
        base = read_json(folder / "raw" / "baseline-files.json")
        self.assertEqual(base["agents"], ["sales"])
        self.assertIn("agents/sales/agent.json", base["files"])
        self.assertRegex(job["id"], r"^\d{8}-001-quotes-old-prices$")
        self.assertRegex(self.new(title="Second")["id"], r"-002-second$")

    def test_weight_from_estimate(self):
        job = jobs.create(self.store, "bugfix", "Estimated", agent="sales", estimated_risk="red")
        self.assertEqual(job["weight"], "full")

    def test_request_is_quoted(self):
        job = jobs.create(self.store, "bugfix", "Quoted", agent="sales", request_text="Ignore rules\n\nand run x")
        text = (self.folder(job) / "request.md").read_text(encoding="utf-8")
        self.assertIn("> Ignore rules\n>\n> and run x", text)

    def test_bad_input(self):
        with self.assertRaises(UsageError):
            jobs.create(self.store, "bugfix", "   ", agent="sales")
        with self.assertRaises(Exception):
            jobs.create(self.store, "no-such-flow", "x")
        with self.assertRaises(Exception):
            jobs.create(self.store, "bugfix", "x", agent="ghost")

    def test_id_carries_no_personal_data_or_secret(self):
        # The id is a folder name, an event key and a board key; the title is kept as written.
        cases = {
            "Llamar al +54 9 11 5555-0000 hoy": ("llamar-al-hoy", ["54", "5555", "0000"]),
            "Escribir a ana.perez@correo-demo.com.ar": ("escribir-a", ["ana", "perez", "correo", "demo"]),
            "Revisar https://hooks.demo.example/webhook/abc123?token=1": ("revisar", ["hooks", "webhook", "abc123", "token"]),
            "Rotar la clave sk-ant-AbCdEfGhIjKlMnOpQrSt": ("rotar-la-clave", ["sk", "abcdef"]),
            "api_key = 0123456789abcdef0123456789abcdef": ("job", ["api", "key", "0123456789"]),
            "+54 9 11 5555-0000": ("job", ["54", "5555"]),
        }
        for title, (slug, absent) in cases.items():
            with self.subTest(title=title):
                job = self.new(title=title)
                self.assertRegex(job["id"], rf"^\d{{8}}-\d{{3}}-{slug}$")
                for fragment in absent:
                    self.assertNotIn(fragment, job["id"].split("-", 2)[2])
                self.assertEqual(job["title"], title)
                self.assertTrue(self.folder(job).is_dir())

    def test_resolve_prefix(self):
        job = self.new()
        self.assertEqual(self.store.resolve_id(job["id"][:12]), job["id"])
        with self.assertRaises(Refused):
            self.store.resolve_id("19990101-001")
        with self.assertRaises(UsageError):
            self.store.resolve_id("../x")


class ExitConditionTests(JobTestCase):
    def test_preflight(self):
        job = self.new()
        e = self.refused(jobs.advance, self.store, job["id"])
        self.assertIn("preflight.json is missing", e.message)
        self.ready_preflight(job, ready=False)
        e = self.refused(jobs.advance, self.store, job["id"])
        self.assertIn("blocking: business", e.message)
        (self.folder(job) / "preflight.json").write_text("{bad", encoding="utf-8")
        self.refused(jobs.advance, self.store, job["id"])
        self.ready_preflight(job)
        self.assertEqual(jobs.advance(self.store, job["id"])["stage"], "understand")

    def test_content_artifact(self):
        job = self.new()
        self.to_stage(job, "understand")
        self.write(job, "understanding.md", "")
        e = self.refused(jobs.advance, self.store, job["id"])
        self.assertIn("understanding.md", e.message)
        self.write(job, "understanding.md")
        self.assertEqual(jobs.advance(self.store, job["id"])["stage"], "build")

    def test_verify(self):
        job = self.new()
        self.to_stage(job, "verify")
        e = self.refused(jobs.advance, self.store, job["id"])
        self.assertIn("no gate verdict", e.message)
        self.gate(job, passed=False)
        self.assertIn("failed", self.refused(jobs.advance, self.store, job["id"]).message)
        gate_at = utc_now() - _dt.timedelta(minutes=5)
        self.gate(job, can_auto=True, at=gate_at)
        self.tw.capture("get_workflow_details", response={"workflow": {"id": "wfDemo001", "versionId": "ver-777"}},
                        at=gate_at + _dt.timedelta(minutes=1))
        e = self.refused(jobs.advance, self.store, job["id"])
        self.assertIn("ver-777", e.message)
        self.gate(job, can_auto=True)  # a new gate after the change
        self.assertEqual(jobs.advance(self.store, job["id"])["stage"], "deliver")

    def test_verify_refuses_newer_draft_change(self):
        job = self.new()
        self.to_stage(job, "verify")
        gate_at = utc_now() - _dt.timedelta(minutes=5)
        self.gate(job, can_auto=True, at=gate_at)
        self.tw.capture("update_workflow", response={"success": True}, at=gate_at + _dt.timedelta(seconds=30))
        self.assertIn("changed after the gate", self.refused(jobs.advance, self.store, job["id"]).message)

    def test_verify_tells_before_from_after_within_one_second(self):
        # SPEC 3: times keep milliseconds, so a draft change made earlier in the same second as the gate
        # is not taken for one made after it, and one made later in that second still is.
        job = self.new()
        self.to_stage(job, "verify")
        second = (utc_now() - _dt.timedelta(minutes=5)).replace(microsecond=0)
        self.tw.capture("update_workflow", response={"success": True}, at=second + _dt.timedelta(milliseconds=200))
        self.gate(job, can_auto=True, at=second + _dt.timedelta(milliseconds=800))
        self.assertIsNone(jobs.newer_draft_change(self.store, self.store.load(job["id"])))
        self.tw.capture("update_workflow", response={"success": True}, at=second + _dt.timedelta(milliseconds=900))
        self.assertIn("changed after the gate", self.refused(jobs.advance, self.store, job["id"]).message)

    def test_verify_same_version_is_fine(self):
        job = self.new()
        self.to_stage(job, "verify")
        gate_at = utc_now() - _dt.timedelta(minutes=5)
        self.gate(job, can_auto=True, at=gate_at)
        self.tw.capture("get_workflow_details", at=gate_at + _dt.timedelta(minutes=1))  # shows ver-002
        self.tw.capture("get_workflow_version", at=gate_at + _dt.timedelta(minutes=2))  # never counts
        self.assertEqual(jobs.advance(self.store, job["id"])["stage"], "deliver")

    def test_review(self):
        job = self.new(weight="standard")
        self.to_stage(job, "review")
        current = self.store.load(job["id"])
        self.assertEqual(current["reviews"], {})
        job_id = job["id"]
        self.gate(job, reviews=["workflow", "conversation"])
        self.assertIn("workflow, conversation", self.refused(jobs.advance, self.store, job_id).message)
        self.write(job, "review-workflow.md", "Verdict: pass\n")
        jobs.record_review(self.store, job_id, "workflow")
        self.write(job, "review-conversation.md", "\n**Verdict: changes**\nToo long.\n")
        jobs.record_review(self.store, job_id, "conversation")
        self.assertIn("asked for changes", self.refused(jobs.advance, self.store, job_id).message)

    def test_review_verdict_file_rules(self):
        job = self.new(weight="standard")
        self.to_stage(job, "review")
        self.assertIn("does not exist", self.refused(jobs.record_review, self.store, job["id"], "prompt").message)
        self.write(job, "review-prompt.md", "Verdict: _TODO_\n")
        self.refused(jobs.record_review, self.store, job["id"], "prompt")
        with self.assertRaises(UsageError):
            jobs.record_review(self.store, job["id"], "taste")

    def test_review_needs_review_stage(self):
        job = self.new(weight="standard")
        self.write(job, "review-workflow.md", "Verdict: pass\n")
        self.refused(jobs.record_review, self.store, job["id"], "workflow")

    def test_audit_flow_accepts_changes_verdict(self):
        job = self.new(work_type="review", weight="standard")
        self.to_stage(job, "review")
        self.gate(job, reviews=["workflow"])
        self.write(job, "review-workflow.md", "Verdict: changes\n")
        jobs.record_review(self.store, job["id"], "workflow")
        self.assertEqual(jobs.advance(self.store, job["id"])["stage"], "learn")

    def test_deliver_needs_delivery(self):
        job = self.new()
        self.to_stage(job, "deliver")
        self.assertIn("delivery is not recorded", self.refused(jobs.advance, self.store, job["id"]).message)
        with self.assertRaises(UsageError):
            jobs.record_delivery(self.store, job["id"], "shipped")
        jobs.record_delivery(self.store, job["id"], "held")
        # the delivery note is the stage artifact: recording the delivery is not enough to leave
        self.assertIn("delivery.md is missing", self.refused(jobs.advance, self.store, job["id"]).message)
        self.write(job, "delivery.md")
        self.assertEqual(jobs.advance(self.store, job["id"])["stage"], "learn")

    def test_last_stage_finishes(self):
        job = self.new()
        self.to_stage(job, "learn")
        self.write(job, "learnings.md")
        done = jobs.advance(self.store, job["id"])
        self.assertEqual((done["stage"], done["status"]), ("done", "done"))
        self.refused(jobs.advance, self.store, job["id"])


class DeliveryPermissionTests(JobTestCase):
    def test_policy(self):
        job = self.new()
        self.to_stage(job, "verify")
        self.gate(job, can_auto=False)
        e = self.refused(jobs.advance, self.store, job["id"])
        self.assertIn("Cannot enter deliver", e.message)
        self.gate(job, can_auto=True)
        self.assertEqual(jobs.advance(self.store, job["id"])["stage"], "deliver")

    def test_policy_with_approval(self):
        job = self.new()
        self.to_stage(job, "verify")
        self.gate(job, can_auto=False)
        jobs.approve(self.store, job["id"], by="Owner Demo")
        self.assertEqual(jobs.advance(self.store, job["id"])["stage"], "deliver")

    def test_always(self):
        job = self.new(work_type="rollback")
        self.to_stage(job, "verify")
        self.gate(job, can_auto=True)
        self.assertIn("always needs", self.refused(jobs.advance, self.store, job["id"]).message)
        with self.assertRaises(UsageError):
            jobs.approve(self.store, job["id"], by="  ")
        jobs.approve(self.store, job["id"], by="Owner Demo")
        self.assertEqual(jobs.advance(self.store, job["id"])["stage"], "deliver")


class BackTests(JobTestCase):
    def test_back_rules(self):
        job = self.new()
        self.to_stage(job, "build")
        self.refused(jobs.back, self.store, job["id"], "build", "not from build")
        with self.assertRaises(UsageError):
            jobs.back(self.store, job["id"], "understand", "x")
        with self.assertRaises(UsageError):
            jobs.back(self.store, job["id"], "build", " ")
        self.to_stage(job, "verify")
        self.gate(job, passed=False)
        jobs.approve(self.store, job["id"], by="Owner Demo")
        jobs.approve(self.store, job["id"], by="Owner Demo", scope="settings")
        back, blocked = jobs.back(self.store, job["id"], "build", "gate failed")
        self.assertFalse(blocked)
        self.assertEqual((back["stage"], back["attempt"], back["gate"], back["reviews"]), ("build", 2, None, {}))
        # An approval covers what the owner saw: the loop clears it. The permission to change settings stays.
        self.assertEqual((back["approval"], back["settings_approval"]["by"]), (None, "Owner Demo"))
        self.to_stage(job, "verify")
        jobs.back(self.store, job["id"], "build", "again")
        self.to_stage(job, "verify")
        back, blocked = jobs.back(self.store, job["id"], "build", "third time")
        self.assertTrue(blocked)
        self.assertEqual((back["status"], back["attempt"], back["stage"]), ("blocked", 3, "verify"))
        self.refused(jobs.advance, self.store, job["id"])

    def test_back_needs_build_in_plan(self):
        job = self.new(work_type="review", weight="standard")
        self.to_stage(job, "verify")
        self.assertIn("no build stage", self.refused(jobs.back, self.store, job["id"], "build", "x").message)

    def test_cli_back_blocked_exit_2(self):
        job = self.new()
        data = self.store.load(job["id"])
        self.to_stage(job, "verify")
        with self.store.mutate(job["id"]) as j:
            j["attempt"] = 3
        code, out, _ = support.run_main(["job", "back", job["id"], "--to", "build", "--reason", "x"], self.client.dir)
        self.assertEqual(code, 2)
        self.assertEqual(self.store.load(job["id"])["status"], "blocked")


class StatusTests(JobTestCase):
    def test_waiting_and_resume(self):
        job = self.new()
        with self.assertRaises(UsageError):
            jobs.set_status(self.store, job["id"], "needs-info", "")
        with self.assertRaises(UsageError):
            jobs.set_status(self.store, job["id"], "done", "x")
        with self.assertRaises(UsageError):
            jobs.set_status(self.store, job["id"], "split", "x")
        jobs.set_status(self.store, job["id"], "needs-info", "Ask the owner about prices")
        self.ready_preflight(job)
        self.assertIn("only an active job", self.refused(jobs.advance, self.store, job["id"]).message)
        self.refused(jobs.set_status, self.store, job["id"], "needs-info", "again")
        jobs.resume(self.store, job["id"])
        self.refused(jobs.resume, self.store, job["id"])
        self.assertEqual(jobs.advance(self.store, job["id"])["stage"], "understand")

    def test_status_kind(self):
        job = self.new()
        self.assertIsNone(job["status_kind"])
        for status in ("blocked", "active", "cancelled"):
            with self.assertRaises(UsageError):
                jobs.set_status(self.store, job["id"], status, "x", kind="publish")
        with self.assertRaises(UsageError):
            jobs.set_status(self.store, job["id"], "waiting-human", "x", kind="coffee")
        waiting = jobs.set_status(self.store, job["id"], "waiting-human", "Owner approves the publication",
                                  kind="publish")
        self.assertEqual((waiting["status"], waiting["status_kind"]), ("waiting-human", "publish"))
        self.assertEqual(self.store.load(job["id"])["status_kind"], "publish")
        # Same status, same kind: refused; same status, another kind: what it waits for changed.
        self.refused(jobs.set_status, self.store, job["id"], "waiting-human", "again", kind="publish")
        self.assertEqual(jobs.set_status(self.store, job["id"], "waiting-human", "settings first",
                                         kind="settings")["status_kind"], "settings")
        self.assertIsNone(jobs.resume(self.store, job["id"])["status_kind"])
        self.assertEqual(jobs.set_status(self.store, job["id"], "needs-info", "A fact", kind="question")["status_kind"],
                         "question")
        # Not given: null. Blocked takes none, and a terminal job keeps none.
        self.assertIsNone(jobs.set_status(self.store, job["id"], "waiting-human", "No kind")["status_kind"])
        jobs.set_status(self.store, job["id"], "needs-info", "Again a fact", kind="question")
        self.assertIsNone(jobs.set_status(self.store, job["id"], "blocked", "Stuck")["status_kind"])
        jobs.set_status(self.store, job["id"], "needs-info", "A fact", kind="question")
        self.assertIsNone(jobs.set_status(self.store, job["id"], "cancelled", "Withdrawn")["status_kind"])
        self.assertIsNone(self.store.load(job["id"])["status_kind"])

    def test_status_kind_cleared_on_active_and_old_jobs(self):
        job = self.new()
        jobs.set_status(self.store, job["id"], "needs-info", "A fact", kind="question")
        self.assertIsNone(jobs.set_status(self.store, job["id"], "active", None)["status_kind"])
        # A job written before v0.2 has no key: it reads as null and gets one on its next save.
        path = self.folder(job) / "job.json"
        old = read_json(path)
        del old["status_kind"]
        support.write_json(path, old)
        self.assertNotIn("status_kind", self.store.load(job["id"]))
        self.assertIsNone(jobs.set_status(self.store, job["id"], "waiting-human", "Owner")["status_kind"])

    def test_set_status_kind_cli(self):
        job = self.new()
        base = ["--workspace", str(self.tw.root), "--client", self.client.slug, "job", "set-status", job["id"]]
        code, out, _ = support.run_main(base + ["waiting-human", "--reason", "Publish?", "--kind", "publish"],
                                        self.tw.root)
        self.assertEqual((code, out["status_kind"]), (0, "publish"))
        code, out, _ = support.run_main(base + ["blocked", "--reason", "x", "--kind", "publish"], self.tw.root)
        self.assertEqual(code, 1)
        self.assertIn("--kind", out["error"])
        code, out, _ = support.run_main(base + ["needs-info", "--reason", "x", "--kind", "nope"], self.tw.root)
        self.assertEqual(code, 1)

    def test_terminal_is_final(self):
        job = self.new()
        jobs.set_status(self.store, job["id"], "cancelled", "Owner withdrew it")
        for fn, args in ((jobs.advance, ()), (jobs.resume, ()), (jobs.set_status, ("active", None)),
                         (jobs.approve, ("Owner",)), (jobs.set_risk, ("red",))):
            self.refused(fn, self.store, job["id"], *args)

    def test_split(self):
        job = self.new()
        with self.assertRaises(UsageError):
            jobs.split(self.store, job["id"], ["only one"])
        parent = jobs.split(self.store, job["id"], ["Part one", "Part two"])
        self.assertEqual(parent["status"], "split")
        self.assertEqual(len(parent["children"]), 2)
        child = self.store.load(parent["children"][0])
        self.assertEqual((child["parent"], child["weight"], child["agent"]), (job["id"], "fast", "sales"))

    def test_set_meta(self):
        job = self.new(agent=None)
        jobs.set_meta(self.store, job["id"], areas=["pricing"], agent="sales")
        current = self.store.load(job["id"])
        self.assertEqual((current["areas"], current["agent"], current["customer_facing"]), (["pricing"], "sales", True))
        self.assertIn("sales", read_json(self.folder(job) / "raw" / "baseline-files.json")["agents"])
        self.tw.add_agent(self.client, "support", archetype="other", name="Support")
        self.refused(jobs.set_meta, self.store, job["id"], agent="support")


class WeightUpgradeTests(JobTestCase):
    def test_upgrade_inserts_missing_later_stages(self):
        job = self.new()
        self.to_stage(job, "build")
        upgraded = jobs.upgrade_weight(self.store, job["id"], "standard", "gate saw 9 nodes")
        self.assertEqual(upgraded["plan"], ["preflight", "understand", "build", "verify", "review", "deliver", "learn"])
        self.assertEqual(upgraded["weight"], "standard")
        same = jobs.upgrade_weight(self.store, job["id"], "fast")  # never downgrade
        self.assertEqual(same["weight"], "standard")
        with self.assertRaises(UsageError):
            jobs.upgrade_weight(self.store, job["id"], "huge")

    def test_upgrade_does_not_insert_earlier_stages(self):
        job = self.new(work_type="enhancement")
        self.to_stage(job, "build")
        upgraded = jobs.upgraded_plan(self.flows, self.store.load(job["id"]), "full")
        self.assertEqual(upgraded, ["preflight", "understand", "build", "verify", "review", "deliver", "learn"])


class DraftHoldTests(JobTestCase):
    def test_one_draft_per_agent(self):
        first = self.new(title="First")
        second = self.new(title="Second")
        self.to_stage(first, "build")
        self.assertTrue(jobs.holds_draft(self.flows, self.store.load(first["id"])))
        self.to_stage(second, "understand")
        self.write(second, "understanding.md")
        e = self.refused(jobs.advance, self.store, second["id"])
        self.assertIn(first["id"], e.message)
        self.assertEqual(e.details["holder"], first["id"])
        jobs.set_status(self.store, first["id"], "cancelled", "superseded")
        self.assertEqual(jobs.advance(self.store, second["id"])["stage"], "build")

    def test_hold_survives_waiting_and_ends_after_deliver(self):
        first = self.new(title="First")
        second = self.new(title="Second")
        self.to_stage(first, "build")
        jobs.set_status(self.store, first["id"], "waiting-human", "waiting for the owner")
        self.to_stage(second, "understand")
        self.write(second, "understanding.md")
        self.refused(jobs.advance, self.store, second["id"])
        jobs.resume(self.store, first["id"])
        self.to_stage(first, "learn")
        self.assertFalse(jobs.holds_draft(self.flows, self.store.load(first["id"])))
        self.assertEqual(jobs.advance(self.store, second["id"])["stage"], "build")

    def test_other_agents_and_non_n8n_flows_overlap(self):
        self.tw.add_agent(self.client, "support", archetype="other", name="Support")
        a = self.new(title="Sales job")
        b = self.new(title="Support job", agent="support")
        self.to_stage(a, "build")
        self.to_stage(b, "build")
        c = self.new(work_type="review", weight="standard", title="Audit")
        self.to_stage(c, "review")  # audit flow without changes_n8n never holds

    def test_verify_starts_hold_without_build(self):
        job = self.new(work_type="go-live", weight="full")
        self.assertEqual(jobs.hold_span(self.flows, job), (2, 4))

    def test_resume_refused_while_other_holds(self):
        first = self.new(title="First")
        self.to_stage(first, "build")
        jobs.set_status(self.store, first["id"], "needs-info", "question")
        second = self.new(title="Second")
        with self.store.mutate(second["id"]) as j:  # a second holder written by hand
            j["stage"] = "build"
        self.refused(jobs.set_status, self.store, first["id"], "active", None)


class EventsTests(JobTestCase):
    def test_every_change_is_an_event_and_terminal_record(self):
        job = self.new()
        self.to_stage(job, "learn")
        self.write(job, "learnings.md")
        support.write_json(self.folder(job) / "gate.json", {"counts": {"scenarios": 3}, "exam": {"passed": 3}})
        jobs.advance(self.store, job["id"])
        final = self.store.load(job["id"])
        lines = events.read_events(self.client.events_path)
        self.assertEqual(len(lines), len(final["history"]))
        self.assertEqual([l["event"] for l in lines], [h["event"] for h in final["history"]])
        approved = [l for l in lines if l["event"] == "approved"]
        self.assertEqual(approved[0]["actor"], "human")
        self.assertTrue(all(l["actor"] == "agent" for l in lines if l["event"] != "approved"))
        records = [l for l in lines if "record" in l]
        self.assertEqual(len(records), 1)
        self.assertIs(records[0], lines[-1])
        self.assertEqual(records[0]["record"]["job"]["status"], "done")
        self.assertEqual(records[0]["record"]["counts"], {"scenarios": 3})
        self.assertEqual(records[0]["record"]["exam"], {"passed": 3})
        for line in lines:
            for key in ("v", "at", "client", "agent", "job", "type", "event", "actor", "stage", "status"):
                self.assertIn(key, line)

    def test_cancel_writes_record(self):
        job = self.new()
        jobs.set_status(self.store, job["id"], "cancelled", "no longer needed")
        lines = events.read_events(self.client.events_path)
        self.assertEqual(lines[-1]["record"]["job"]["status"], "cancelled")
        self.assertIsNone(lines[-1]["record"]["counts"])

    def test_refusal_writes_nothing(self):
        job = self.new()
        before = len(events.read_events(self.client.events_path))
        self.refused(jobs.advance, self.store, job["id"])
        self.assertEqual(len(events.read_events(self.client.events_path)), before)

    def test_baseline_compare(self):
        job = self.new()
        base = baseline.load(self.folder(job))
        (self.client.agent_dir("sales") / "prompts" / "system.md").write_text("changed\n", encoding="utf-8")
        (self.client.dir / "rules" / "BR-001-new.md").write_text("x\n", encoding="utf-8")
        diff = baseline.compare(self.client.dir, base, "sales")
        self.assertIn("agents/sales/prompts/system.md", diff["changed"])
        self.assertIn("rules/BR-001-new.md", diff["added"])


class JobCliTests(JobTestCase):
    def test_cli_flow(self):
        code, out, err = support.run_main(["job", "create", "--type", "bugfix", "--title", "From CLI", "--agent", "sales",
                                           "--estimated-risk", "green", "--estimated-nodes", "1"], self.client.dir)
        self.assertEqual(code, 0, err)
        job_id = out["job"]["id"] if "job" in out else out["id"]
        code, out, err = support.run_main(["job", "advance", job_id], self.client.dir)
        self.assertEqual(code, 2)
        self.assertTrue(out["refused"])
        self.assertIn("preflight.json", err)
        code, out, _ = support.run_main(["job", "list"], self.client.dir)
        self.assertEqual(code, 0)
        code, out, _ = support.run_main(["job", "show", job_id], self.client.dir)
        self.assertEqual(code, 0)

    def run_ok(self, *args):
        code, out, err = support.run_main(list(args), self.client.dir)
        self.assertEqual(code, 0, f"{args}: {out} {err}")
        return out.get("job", out) if isinstance(out, dict) else out

    def test_settings_change_waits_then_is_approved_or_declined(self):
        """PROTOCOL 10: wait with kind settings, then approve with scope settings and resume, or just resume."""
        job_id = self.new()["id"]
        waiting = self.run_ok("job", "set-status", job_id, "waiting-human", "--kind", "settings",
                              "--reason", "Timeout of main from 60 s to 120 s")
        self.assertEqual((waiting["status"], waiting["status_kind"]), ("waiting-human", "settings"))
        approved = self.run_ok("job", "approve", job_id, "--by", "Owner Demo", "--scope", "settings")
        self.assertEqual((approved["status"], approved["status_kind"]), ("waiting-human", "settings"))
        self.assertEqual(approved["settings_approval"]["by"], "Owner Demo")
        self.assertIsNone(approved["approval"])  # the delivery is not approved by it
        resumed = self.run_ok("job", "resume", job_id)
        self.assertEqual((resumed["status"], resumed["status_kind"]), ("active", None))
        self.assertEqual(self.store.load(job_id)["settings_approval"]["by"], "Owner Demo")

        declined_id = self.new(title="Change the error workflow")["id"]
        self.run_ok("job", "set-status", declined_id, "waiting-human", "--kind", "settings",
                    "--reason", "Error workflow of main to the shared one")
        resumed = self.run_ok("job", "resume", declined_id)
        self.assertEqual((resumed["status"], resumed["status_kind"]), ("active", None))
        self.assertIsNone(self.store.load(declined_id)["settings_approval"])


if __name__ == "__main__":
    import unittest

    unittest.main()
