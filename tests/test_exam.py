"""The exam (SPEC 8.2): plan and freeze, the next/record loop for every door kind and for plumbing,
multi-turn runs, budget stop, void on version change, judge quotes, manual and baseline runs,
no-test-door skipping, re-plan archiving, calibration, exploration and ``result()``."""

from __future__ import annotations

import json
import unittest

import support
import support_exam as sx
from agentfactory import exam, jobs, lock as lockmod
from agentfactory.errors import Refused, UsageError
from agentfactory.util import atomic_write_text, iso, read_json


class RequiredModeTests(unittest.TestCase):
    def test_table(self):
        self.assertEqual(exam.required_mode("full", "draft", None), "full")
        self.assertEqual(exam.required_mode("full", "live", "green"), "full")
        self.assertEqual(exam.required_mode("by-risk", "live", "green"), "light")
        self.assertEqual(exam.required_mode("by-risk", "live", "yellow"), "light")
        self.assertEqual(exam.required_mode("by-risk", "live", "red"), "full")
        self.assertEqual(exam.required_mode("by-risk", "draft", "green"), "full")
        self.assertEqual(exam.required_mode("by-risk", "ready", "green"), "full")
        for mode in ("restore", "audit", "none"):
            self.assertIsNone(exam.required_mode(mode, "live", "green"))


class PlanTests(sx.ExamTestCase):
    def test_full_plan(self):
        self.fixture("pin-basic.json", {"Webhook": [{"json": {"x": 1}}]})
        self.scenario("SC-002", "behavior")
        self.scenario("SC-001", "plumbing", level="plumbing", then=["node_ran: Normalizar"])
        self.scenario("SC-003", "manual", level="manual")
        self.scenario("SC-004", "draft", status="draft")
        self.scenario("SC-005", "runs", extra="runs: 2")
        out = self.plan()
        self.assertEqual(out["mode"], "full")
        self.assertEqual([s["id"] for s in out["scenarios"]], ["SC-001", "SC-002", "SC-005", "SC-003"])
        runs = {s["id"]: s["runs"] for s in out["scenarios"]}
        self.assertEqual(runs, {"SC-001": 1, "SC-002": 3, "SC-005": 2, "SC-003": 1})
        self.assertEqual(out["budget"], {"max_tokens": 2000000, "max_executions": 200})
        plan = read_json(self.job_dir / "exam-plan.json")
        self.assertIn("agents/sales/tests/SC-002-behavior.md", plan["frozen"])
        self.assertIn("agents/sales/tests/fixtures/pin-basic.json", plan["frozen"])
        self.assertEqual(plan["exam"], 1)
        self.assertTrue((self.job_dir / "raw" / "exam-state.json").is_file())

    def test_light_plan_selection(self):
        self.scenario("SC-001", "smoke", tags="[smoke]")
        self.scenario("SC-002", "area", tags="[pricing]")
        self.scenario("SC-003", "other", tags="[handoff]")
        self.scenario("SC-004", "untouched")
        sx.set_agent(self.client, "sales", status="live")
        job = jobs.create(self.store, "enhancement", "Second change", agent="sales", weight="standard")
        jobs.set_meta(self.store, job["id"], areas=["pricing"])
        self.scenario("SC-005", "added")  # added by this job
        path = self.client.agent_dir("sales") / "tests" / "SC-003-other.md"
        atomic_write_text(path, path.read_text(encoding="utf-8").replace("Business hours.", "Night."))
        out = exam.plan(self.store, job["id"], risk="green", now=self.clock.tick())
        self.assertEqual((out["mode"], out["required_mode"]), ("light", "light"))
        chosen = {s["id"]: s["selected_by"] for s in out["scenarios"]}
        self.assertEqual(chosen, {"SC-001": ["smoke"], "SC-002": ["area:pricing"], "SC-003": ["changed"],
                                  "SC-005": ["changed"]})
        self.assertEqual(exam.changed_scenarios(self.store, job["id"]),
                         {"added": ["agents/sales/tests/SC-005-added.md"],
                          "changed": ["agents/sales/tests/SC-003-other.md"], "removed": []})
        # Heavier on request is allowed; risk red requires full and light is refused.
        self.assertEqual(exam.plan(self.store, job["id"], risk="green", mode="full", now=self.clock.tick())["mode"], "full")
        with self.assertRaises(Refused):
            exam.plan(self.store, job["id"], risk="red", mode="light", now=self.clock.tick())
        self.assertEqual(exam.plan(self.store, job["id"], risk="red", now=self.clock.tick())["mode"], "full")

    def test_light_needs_live_agent(self):
        self.scenario("SC-001", "smoke", tags="[smoke]")
        self.assertEqual(self.plan(risk="green")["mode"], "full")  # the agent is a draft

    def test_no_exam_flows(self):
        job = jobs.create(self.store, "adopt", "Adopt it", agent="sales", weight="full")
        with self.assertRaises(Refused):
            exam.plan(self.store, job["id"], now=self.clock.tick())

    def test_unresolved_refused(self):
        self.scenario("SC-001", "ghost", then=["tool_called: ghost_tool"])
        with self.assertRaises(Refused) as ctx:
            self.plan()
        self.assertIn("ghost_tool", ctx.exception.message)
        self.scenario("SC-001", "ghost", then=["tool_called: derivar_a_humano", 'node_ran: "Nodo fantasma"'])
        sx.fresh_details(self.tw, self.clock, nodes=["Agente", "derivar_a_humano"])
        with self.assertRaises(Refused) as ctx:
            self.plan()
        self.assertIn("Nodo fantasma", ctx.exception.message)
        self.scenario("SC-001", "ghost", when=["input: fixtures/missing.json"])
        with self.assertRaises(Refused):
            self.plan()

    def test_risk_module_used_lazily(self):
        import sys
        import types

        self.scenario("SC-001", "smoke", tags="[smoke]")
        sx.set_agent(self.client, "sales", status="live")
        fake = types.ModuleType("agentfactory.risk")
        seen = []
        fake.assess_job = lambda store, job: seen.append(job["id"]) or {"risk": "yellow"}
        saved = sys.modules.get("agentfactory.risk")
        sys.modules["agentfactory.risk"] = fake
        import agentfactory

        had_attr = hasattr(agentfactory, "risk")
        old_attr = getattr(agentfactory, "risk", None)
        agentfactory.risk = fake
        try:
            out = self.plan()
        finally:
            if saved is None:
                sys.modules.pop("agentfactory.risk", None)
            else:
                sys.modules["agentfactory.risk"] = saved
            if had_attr:
                agentfactory.risk = old_attr
            else:
                delattr(agentfactory, "risk")
        self.assertEqual((out["mode"], out["risk"], seen), ("light", "yellow", [self.job["id"]]))

    def test_frozen_after_plan(self):
        path = self.scenario("SC-001")
        self.plan()
        self.begin()
        atomic_write_text(path, path.read_text(encoding="utf-8").replace(">=1", ">=2"))
        with self.assertRaises(Refused) as ctx:
            self.next()
        self.assertIn("changed after the exam was planned", ctx.exception.message)
        res = self.result()
        self.assertEqual(res["frozen_changed"], ["agents/sales/tests/SC-001-demo.md"])
        self.assertFalse(res["valid"])


class LoopTests(sx.ExamTestCase):
    def test_begin_needs_fresh_captures(self):
        self.scenario("SC-001")
        self.plan()
        with self.assertRaises(Refused):
            exam.begin(self.store, self.job["id"], now=self.clock.tick())
        sx.fresh_details(self.tw, self.clock)
        with self.assertRaises(Refused):  # 16 minutes later the captures are no longer fresh
            exam.begin(self.store, self.job["id"], now=self.clock.tick(16 * 60))
        out = self.begin()
        self.assertEqual(out["versions"], {"main": {"workflow_id": sx.WF_MAIN, "version_id": "ver-010"}})
        self.assertTrue((self.tw.ws.locks_dir / lockmod.EXAM_LOCK).is_file())
        with self.assertRaises(Refused):
            exam.begin(self.store, self.job["id"], now=self.clock.tick())

    def test_next_requires_begin(self):
        self.scenario("SC-001")
        self.plan()
        with self.assertRaises(Refused):
            self.next()

    def test_chat_loop(self):
        self.scenario("SC-001", then=["tool_called: derivar_a_humano", r"reply_not_matches: /precio|\$/",
                                      "[turn 1] replies_count: <=2"], extra="runs: 2")
        self.plan()
        self.begin()
        first = self.next()
        again = self.next()
        self.assertEqual(first, again)  # idempotent until record
        self.assertEqual((first["done"], first["stop"], first["scenario"], first["run"], first["step"]),
                         (False, False, "SC-001", 1, 1))
        call = first["call"]
        self.assertEqual(call["tool"], "execute_workflow")
        self.assertEqual(call["input"]["workflowId"], sx.WF_MAIN)
        self.assertEqual(call["input"]["executionMode"], "manual")
        self.assertEqual(call["input"]["triggerNodeName"], sx.DOOR)
        self.assertEqual(call["input"]["inputs"]["chatInput"],
                         '{"user":"t-0000000001","text":"Hola, quiero hablar con una persona"}')
        execution = self.tester.run(first, replies=["Te paso con una persona."], tools=["derivar_a_humano"],
                                    usage={"inputTokens": 500, "outputTokens": 50})
        rec = self.record()
        self.assertEqual(rec["recorded"]["execution_id"], execution)
        self.assertTrue(rec["then_pass"])
        self.assertFalse(rec["stop"])
        self.assertEqual(rec["budget_remaining"], {"tokens": 2000000 - 550, "executions": 199})
        second = self.next()
        self.assertEqual(second["run"], 2)
        self.assertIn("t-0000000002", second["call"]["input"]["inputs"]["chatInput"])  # new user per run
        self.tester.run(second, replies=["El precio es $ 100"])
        rec = self.record()
        self.assertFalse(rec["then_pass"])
        self.assertTrue(rec["done"])
        self.assertTrue(self.next()["done"])
        doc = self.evidence("SC-001")
        self.assertEqual((doc["v"], doc["job"], doc["scenario"], doc["run"], doc["level"], doc["phase"], doc["user"]),
                         (1, self.job["id"], "SC-001", 1, "behavior", "exam", "t-0000000001"))
        self.assertEqual(list(doc["turns"][0]), ["n", "input", "execution_id", "status", "started_at", "stopped_at",
                                                 "replies", "tools_called", "nodes_ran", "usage", "error", "capture"])
        self.assertEqual(doc["turns"][0]["input"], "Hola, quiero hablar con una persona")
        self.assertEqual(doc["turns"][0]["usage"], {"input": 500, "output": 50, "cache_read": None,
                                                    "source": "metadata.tokenUsage"})
        self.assertTrue(doc["then_pass"] and doc["pass"])
        failed = self.evidence("SC-001", 2)
        self.assertEqual([c["result"] for c in failed["checks"]], ["fail", "fail", "pass", "pass"])
        self.end()
        res = self.result()
        self.assertEqual(res["block"]["failed"], ["SC-001"])
        self.assertEqual(res["block"]["executions"], 2)
        # Run 1 passed, run 2 failed: the scenario fails, and the record keeps how many runs passed.
        self.assertEqual([(r["result"], r["runs"], r["passed"]) for r in res["block"]["results"]], [("fail", 2, 1)])

    def test_record_without_pending_and_reused_execution(self):
        self.scenario("SC-001", when=['user: "Hola"', 'user: "Sigo aca"'])
        self.plan()
        self.begin()
        with self.assertRaises(Refused):
            self.record()
        answer = self.next()
        execution = self.tester.run(answer)
        self.record()
        step2 = self.next()
        # The tester makes the step-2 call but its result points at the step-1 execution.
        self.tester.call(step2["call"], {"executionId": execution})
        with self.assertRaises(Refused) as ctx:
            self.record()
        self.assertIn("already used", ctx.exception.message)

    def test_webhook_and_form_envelopes(self):
        for kind in ("webhook", "form"):
            sx.set_agent(self.client, "sales", test_door={**sx.agent_doc(kind)["test_door"]})
            self.fixture("pedido.json", {"pedido": 42, "items": ["a"]})
            self.scenario("SC-001", when=['user: "Hola"', "input: fixtures/pedido.json"])
            self.plan()
            self.begin()
            first = self.next()
            inputs = first["call"]["input"]["inputs"]
            user = self.ids.n
            if kind == "webhook":
                self.assertEqual(inputs, {"webhookData": {"method": "POST",
                                                          "body": {"user": f"t-{user:010x}", "text": "Hola"}}})
            else:
                self.assertEqual(inputs, {"formData": {"user": f"t-{user:010x}", "text": "Hola"}})
            self.tester.run(first)
            self.record()
            second = self.next()
            payload = {"user": f"t-{user:010x}", "payload": {"pedido": 42, "items": ["a"]}}
            got = second["call"]["input"]["inputs"]
            self.assertEqual(got["webhookData"]["body"] if kind == "webhook" else got["formData"], payload)
            self.tester.run(second)
            self.record()
            self.assertEqual(self.evidence("SC-001")["turns"][1]["input"], "fixtures/pedido.json")
            self.end()

    def test_multi_turn(self):
        self.scenario("SC-001", when=['user: "Hola"', 'user: "Quiero una persona"'],
                      then=["[turn 1] tool_not_called: derivar_a_humano", "[turn 2] tool_called: derivar_a_humano",
                            'reply_contains: "persona"'], extra="runs: 2")
        self.plan()
        self.begin()
        users = []
        for run in (1, 2):
            a1 = self.next()
            self.tester.run(a1, replies=["Hola, en que te ayudo?"])
            r1 = self.record()
            self.assertIsNone(r1["then_pass"])
            self.assertFalse(r1["recorded"]["complete"])
            a2 = self.next()
            self.assertEqual((a2["run"], a2["step"]), (run, 2))
            u1 = json.loads(a1["call"]["input"]["inputs"]["chatInput"])["user"]
            u2 = json.loads(a2["call"]["input"]["inputs"]["chatInput"])["user"]
            self.assertEqual(u1, u2)  # same synthetic user for the whole run
            users.append(u1)
            self.tester.run(a2, replies=["Te paso con una persona"], tools=["derivar_a_humano"])
            self.assertTrue(self.record()["then_pass"])
        self.assertNotEqual(users[0], users[1])
        doc = self.evidence("SC-001", 2)
        self.assertEqual([t["n"] for t in doc["turns"]], [1, 2])
        self.assertEqual([c["scope"] for c in doc["checks"]], ["turn 1", "turn 2", "any", "all"])

    def test_node_output_contains(self):
        self.scenario("SC-001", then=['node_output_contains: "Calcular" => "ARS"'])
        self.plan()
        self.begin()
        self.tester.run(self.next(), outputs={"Calcular": [{"total": 1, "moneda": "ARS"}]})
        self.assertTrue(self.record()["then_pass"])

    def test_plumbing_with_execution_and_inline(self):
        self.fixture("pin-basic.json", {"Webhook": [{"json": {"x": 1}}]})
        self.fixture("pin-other.json", {"Webhook": [{"json": {"x": 2}}]})
        self.scenario("SC-001", "plumb", level="plumbing", then=["node_ran: Normalizar"], extra='trigger: "Webhook"')
        self.scenario("SC-002", "plumb2", level="plumbing", when=["pin: fixtures/pin-other.json"],
                      then=["node_ran: Normalizar"])
        self.plan()
        self.begin()
        first = self.next()
        self.assertEqual(first["call"], {"tool": "test_workflow",
                                         "input": {"workflowId": sx.WF_MAIN, "pinData": {"Webhook": [{"json": {"x": 1}}]},
                                                   "triggerNodeName": "Webhook"}})
        self.tester.run(first, replies=[], nodes=["Normalizar"])
        self.assertTrue(self.record()["then_pass"])
        second = self.next()
        self.assertNotIn("triggerNodeName", second["call"]["input"])
        self.tester.plumbing_inline(second)
        rec = self.record()
        self.assertTrue(rec["then_pass"])
        self.assertIsNone(rec["recorded"]["execution_id"])
        self.assertTrue(self.next()["done"])
        self.assertIsNone(self.evidence("SC-002")["user"])

    def test_execution_flag(self):
        self.scenario("SC-001")
        self.plan()
        self.begin()
        execution = self.tester.run(self.next(), id_in_response=False)
        with self.assertRaises(Refused):
            self.record()
        self.assertEqual(self.record(execution=execution)["recorded"]["execution_id"], execution)

    def test_record_takes_the_captures_a_real_session_leaves_on_disk(self):
        """The state a real job waits in: the dictated call and its fetch are both captured, the fetch with the
        input the connector takes (workflowId, executionId, includeData), so the recorder names it after the
        workflow. ``exam record`` needs no new call."""
        self.scenario("SC-001")
        self.plan()
        self.begin()
        answer = self.next()
        execution = self.tester.new_execution()
        self.tester.call(answer["call"], {"executionId": execution})
        fetch = self.tw.capture("get_workflow_execution",
                                {"workflowId": sx.WF_MAIN, "executionId": execution, "includeData": True},
                                sx.execution_response(execution), at=self.clock.tick(), agent_type="agentfactory:tester")
        self.assertEqual(fetch.key, sx.WF_MAIN)
        before = len(list(support.captures.iter_captures(self.tw.ws)))
        rec = self.record()
        self.assertEqual(rec["recorded"]["execution_id"], execution)
        self.assertEqual(len(list(support.captures.iter_captures(self.tw.ws))), before)
        self.assertEqual(self.evidence("SC-001")["turns"][0]["capture"], fetch.rel)
        self.assertEqual(self.next()["run"], 2)

    def test_record_takes_an_old_form_fetch(self):
        """A fetch brought in with ``captures import`` and the execution id alone is named after the execution."""
        self.scenario("SC-001")
        self.plan()
        self.begin()
        answer = self.next()
        execution = self.tester.new_execution()
        self.tester.call(answer["call"], {"executionId": execution})
        doc = support.captures.build_capture("get_workflow_execution", {"executionId": execution, "includeData": True},
                                             sx.execution_response(execution), at=self.clock.tick(), imported=True,
                                             instance="main")
        support.captures.write_capture(self.tw.ws, doc, self.clock.now)
        rec = self.record()
        self.assertEqual(rec["recorded"]["execution_id"], execution)
        self.assertTrue(self.evidence("SC-001")["imported"])

    def test_budget_stop(self):
        project = read_json(self.client.dir / "project.json")
        project["exam"]["max_executions_per_run"] = 2
        support.write_json(self.client.dir / "project.json", project)
        self.scenario("SC-001")  # 3 runs
        self.plan()
        self.begin()
        records = self.loop()
        self.assertEqual(len(records), 2)
        self.assertTrue(records[-1]["stop"])
        stop = self.next()
        self.assertTrue(stop["stop"])
        self.assertIsNone(stop["call"])
        self.end()
        res = self.result()
        self.assertTrue(res["block"]["budget_exhausted"])
        self.assertFalse(res["valid"])
        self.assertTrue(any("budget" in p for p in res["problems"]))

    def test_token_budget(self):
        project = read_json(self.client.dir / "project.json")
        project["exam"]["max_tokens_per_run"] = 1000
        support.write_json(self.client.dir / "project.json", project)
        self.scenario("SC-001")
        self.plan()
        self.begin()
        records = self.loop(usage={"inputTokens": 900, "outputTokens": 200})
        self.assertEqual(len(records), 1)
        self.assertTrue(records[0]["stop"])

    def test_void_on_version_change(self):
        self.scenario("SC-001", extra="runs: 1")
        self.plan()
        self.begin("ver-010")
        self.loop()
        with self.assertRaises(Refused) as ctx:
            self.end("ver-011")
        self.assertTrue(ctx.exception.details["void"])
        self.assertTrue(ctx.exception.details["lock_released"])
        self.assertFalse((self.tw.ws.locks_dir / lockmod.EXAM_LOCK).exists())
        res = self.result()
        self.assertTrue(res["void"])
        self.assertFalse(res["valid"])
        with self.assertRaises(Refused):
            self.next()

    def test_end_needs_fresh_capture(self):
        self.scenario("SC-001", extra="runs: 1")
        self.plan()
        self.begin()
        self.clock.tick(20 * 60)
        with self.assertRaises(Refused):
            exam.end(self.store, self.job["id"], now=self.clock.tick())
        self.assertTrue((self.tw.ws.locks_dir / lockmod.EXAM_LOCK).exists())  # kept until a valid end
        self.assertTrue(self.end()["lock_released"])

    def test_one_exam_per_workspace(self):
        self.scenario("SC-001", extra="runs: 1")
        self.plan()
        self.begin()
        other = jobs.create(self.store, "enhancement", "Other change", agent="sales", weight="standard")
        exam.plan(self.store, other["id"], now=self.clock.tick())
        sx.fresh_details(self.tw, self.clock)
        with self.assertRaises(Refused) as ctx:
            exam.begin(self.store, other["id"], now=self.clock.tick())
        self.assertIn("Another exam", ctx.exception.message)
        with self.assertRaises(Refused):  # baseline runs are refused too
            exam.next_call(self.store, other["id"], phase="baseline", scenario="SC-001", now=self.clock.tick())
        # A lock older than 60 minutes is stale and taken over.
        sx.fresh_details(self.tw, self.clock)
        later = self.clock.tick(61 * 60)
        sx.fresh_details(self.tw, self.clock)
        exam.begin(self.store, other["id"], now=self.clock.tick())
        self.assertEqual(read_json(self.tw.ws.locks_dir / lockmod.EXAM_LOCK)["job"], other["id"])
        self.assertTrue(later)


class PausedScenarioTests(sx.ExamTestCase):
    def test_a_paused_scenario_is_not_planned(self):
        self.scenario("SC-001", "demo")
        self.scenario("SC-002", "stopped", status="paused", extra='waived_by: "0001"')
        out = self.plan()
        self.assertEqual([s["id"] for s in out["scenarios"]], ["SC-001"])


class NoTestDoorTests(sx.ExamTestCase):
    door = None

    def test_behavior_skipped(self):
        self.fixture("pin-basic.json", {"Webhook": [{"json": {}}]})
        self.scenario("SC-001", "plumb", level="plumbing", then=["node_ran: Normalizar"])
        self.scenario("SC-002", "chat")
        out = self.plan()
        skipped = {s["id"]: s["skipped"] for s in out["scenarios"]}
        self.assertEqual(skipped, {"SC-001": None, "SC-002": "no-test-door"})
        self.begin()
        answer = self.next()
        self.assertEqual(answer["call"]["tool"], "test_workflow")
        self.tester.run(answer, nodes=["Normalizar"])
        self.record()
        self.assertTrue(self.next()["done"])  # never a behavior step
        self.end()
        res = self.result(draft_versions={"main": "ver-010"}, required="full")
        self.assertTrue(res["valid"], res["problems"])
        self.assertEqual(res["block"]["skipped"], [{"scenario": "SC-002", "reason": "no-test-door"}])
        self.assertTrue(res["block"]["untested_behavior"])
        base = exam.baseline_result(self.store, self.job["id"], "SC-002")
        self.assertEqual((base["exists"], base["runnable"], base["detail"]), (False, False, "baseline-not-runnable"))
        with self.assertRaises(Refused):
            exam.next_call(self.store, self.job["id"], phase="baseline", scenario="SC-002", now=self.clock.tick())
        with self.assertRaises(Refused):
            exam.explore_next(self.store, self.job["id"], "Hola", now=self.clock.tick())

    def test_light_plan_with_behavior_that_cannot_run_becomes_full(self):
        self.fixture("pin-basic.json", {"Webhook": [{"json": {}}]})
        self.scenario("SC-001", "plumb", level="plumbing", tags="[smoke]", then=["node_ran: Normalizar"])
        self.scenario("SC-002", "chat", tags="[smoke]")
        self.scenario("SC-003", "other")
        sx.set_agent(self.client, "sales", status="live")
        job = jobs.create(self.store, "enhancement", "Change on a live agent with no door", agent="sales",
                          weight="standard")
        out = exam.plan(self.store, job["id"], risk="green", now=self.clock.tick())
        # A light exam would skip SC-002; skipped behavior is red, and red needs a full exam (the gate's own rule).
        self.assertEqual((out["mode"], out["required_mode"]), ("full", "full"))
        self.assertEqual([s["id"] for s in out["scenarios"]], ["SC-001", "SC-002", "SC-003"])
        self.assertIn("no test door", out["notes"][0])
        # The plan no longer says green next to a note that says red: the estimate before the exam is kept apart.
        self.assertEqual((out["risk"], out["risk_estimate"]), ("red", "green"))
        self.assertIn("red", out["notes"][-1])

    def test_a_plan_with_nothing_skipped_keeps_the_estimate(self):
        self.fixture("pin-basic.json", {"Webhook": [{"json": {}}]})
        self.scenario("SC-001", "plumb", level="plumbing", tags="[smoke]", then=["node_ran: Normalizar"])
        sx.set_agent(self.client, "sales", status="live")
        job = jobs.create(self.store, "enhancement", "Change on a live agent with no door", agent="sales",
                          weight="standard")
        out = exam.plan(self.store, job["id"], risk="green", now=self.clock.tick())
        self.assertEqual(out["risk"], "green")
        self.assertNotIn("risk_estimate", out)

    def test_light_plan_with_only_plumbing_stays_light(self):
        self.fixture("pin-basic.json", {"Webhook": [{"json": {}}]})
        self.scenario("SC-001", "plumb", level="plumbing", tags="[smoke]", then=["node_ran: Normalizar"])
        self.scenario("SC-002", "chat")
        sx.set_agent(self.client, "sales", status="live")
        job = jobs.create(self.store, "enhancement", "Plumbing only", agent="sales", weight="standard")
        out = exam.plan(self.store, job["id"], risk="green", now=self.clock.tick())
        self.assertEqual((out["mode"], [s["id"] for s in out["scenarios"]]), ("light", ["SC-001"]))


class JudgeTests(sx.ExamTestCase):
    def setUp(self):
        super().setUp()
        self.scenario("SC-001", extra="runs: 1", judge=["Does the reply say a person will take over?",
                                                        "Is the reply polite?"])
        self.scenario("SC-002", "fails", extra="runs: 1", then=['reply_contains: "nunca"'], judge=["Anything?"])
        self.plan()
        self.begin()
        self.loop(replies=["Claro, te paso con una persona del equipo.\nGracias por esperar."])
        self.end()

    def judgments(self, *lines):
        atomic_write_text(self.job_dir / "judgments.jsonl", "\n".join(json.dumps(l, ensure_ascii=False) for l in lines) + "\n")

    def test_transcripts_and_quotes(self):
        res = self.result()
        self.assertEqual([r["result"] for r in res["scenarios"]], ["pending-judge", "fail"])
        out = exam.transcripts(self.store, self.job["id"])
        self.assertEqual([(t["scenario"], t["run"]) for t in out["transcripts"]], [("SC-001", 1)])  # not the failed run
        text = (self.job_dir / "raw" / "transcripts" / "SC-001-run1.md").read_text(encoding="utf-8")
        self.assertIn("User: Hola, quiero hablar con una persona", text)
        self.assertIn("Is the reply polite?", text)
        self.judgments(
            {"scenario": "SC-001", "run": 1, "q": 1, "answer": "yes", "quote": "  te paso con una persona del equipo.\r\nGracias "},
            {"scenario": "SC-001", "run": 1, "q": 2, "answer": "yes", "quote": "Muy amable de tu parte"},
            {"scenario": "SC-002", "run": 1, "q": 1, "answer": "yes", "quote": "Claro"},
        )
        out = exam.judge(self.store, self.job["id"])
        self.assertEqual(out["accepted"], 1)
        self.assertEqual([r["q"] for r in out["rejected"]], [2, 1])
        self.assertIn("verbatim", out["rejected"][0]["reason"])
        self.assertIsNone(self.evidence("SC-001")["pass"])  # q2 still unanswered
        self.judgments({"scenario": "SC-001", "run": 1, "q": 2, "answer": "yes", "quote": "Gracias por esperar."})
        self.assertEqual(exam.judge(self.store, self.job["id"])["rejected"], [])
        doc = self.evidence("SC-001")
        self.assertTrue(doc["pass"])
        self.assertEqual(doc["judge"][0]["answer"], "yes")
        self.assertEqual(self.result()["scenarios"][0]["result"], "pass")
        self.judgments({"scenario": "SC-001", "run": 1, "q": 2, "answer": "no", "quote": "Gracias por esperar."})
        exam.judge(self.store, self.job["id"])
        self.assertFalse(self.evidence("SC-001")["pass"])
        self.assertEqual(self.result()["block"]["failed"], ["SC-001", "SC-002"])

    def test_cli_judge_exit_code(self):
        exam.transcripts(self.store, self.job["id"])
        self.judgments({"scenario": "SC-001", "run": 1, "q": 1, "answer": "maybe", "quote": "Claro"})
        code, out, _ = support.run_main(["--workspace", str(self.tw.root), "--client", "demo-shop", "exam", "judge",
                                         "--job", self.job["id"]], self.tw.root)
        self.assertEqual(code, 2)
        self.assertIn("yes or no", out["rejected"][0]["reason"])


class ManualTests(sx.ExamTestCase):
    def test_manual(self):
        self.scenario("SC-001", "manual", level="manual")
        self.plan()
        self.begin()
        self.assertTrue(self.next()["done"])
        self.end()
        res = self.result()
        self.assertFalse(res["valid"])
        self.assertTrue(any("Manual scenarios not recorded" in p for p in res["problems"]))
        self.assertEqual(res["block"]["results"], [{"scenario": "SC-001", "level": "manual", "runs": 1, "passed": 0,
                                                    "result": "missing"}])
        with self.assertRaises(Refused):
            exam.record_manual(self.store, self.job["id"], "SC-404", "pass", "Owner Demo")
        exam.record_manual(self.store, self.job["id"], "SC-001", "pass", "Owner Demo", now=self.clock.tick())
        res = self.result()
        self.assertTrue(res["valid"], res["problems"])
        self.assertEqual(res["block"]["manual"], [{"scenario": "SC-001", "result": "pass", "by": "Owner Demo"}])
        self.assertEqual([(r["result"], r["passed"]) for r in res["block"]["results"]], [("manual-pass", 1)])
        exam.record_manual(self.store, self.job["id"], "SC-001", "fail", "Owner Demo", now=self.clock.tick())
        block = self.result()["block"]
        self.assertEqual(block["failed"], ["SC-001"])
        self.assertEqual([(r["result"], r["passed"]) for r in block["results"]], [("manual-fail", 0)])

    def test_only_manual_scenarios(self):
        self.scenario("SC-001")
        self.plan()
        with self.assertRaises(Refused):
            exam.record_manual(self.store, self.job["id"], "SC-001", "pass", "Owner Demo")

    def test_manual_not_run_is_untested_not_failed(self):
        """Nobody can run the scenario today: say so, with the reason. It is neither a pass nor a failure."""
        self.scenario("SC-001", "manual", level="manual")
        self.plan()
        self.begin()
        self.assertTrue(self.next()["done"])
        self.end()
        with self.assertRaises(UsageError):
            exam.record_manual(self.store, self.job["id"], "SC-001", "not-run", "Owner Demo")
        with self.assertRaises(UsageError):
            exam.record_manual(self.store, self.job["id"], "SC-001", "not-run", "Owner Demo", reason="   ")
        out = exam.record_manual(self.store, self.job["id"], "SC-001", "not-run", "Owner Demo",
                                 reason="There is no test environment for the invoicing system",
                                 now=self.clock.tick())
        self.assertEqual(out["reason"], "There is no test environment for the invoicing system")
        res = self.result()
        self.assertTrue(res["valid"], res["problems"])
        block = res["block"]
        self.assertEqual(block["failed"], [])
        self.assertEqual(block["passed"], 0)
        self.assertTrue(block["untested_behavior"])
        self.assertEqual(block["manual"], [{"scenario": "SC-001", "result": "not-run", "by": "Owner Demo",
                                            "reason": "There is no test environment for the invoicing system"}])
        self.assertEqual(block["results"], [{"scenario": "SC-001", "level": "manual", "runs": 1, "passed": 0,
                                             "result": "manual-not-run"}])
        # A later answer replaces it.
        exam.record_manual(self.store, self.job["id"], "SC-001", "pass", "Owner Demo", now=self.clock.tick())
        block = self.result()["block"]
        self.assertFalse(block["untested_behavior"])
        self.assertEqual([r["result"] for r in block["results"]], ["manual-pass"])

    def test_not_recorded_message_names_not_run(self):
        self.scenario("SC-001", "manual", level="manual")
        self.plan()
        self.begin()
        self.next()
        self.end()
        self.assertTrue(any("pass|fail|not-run" in p for p in self.result()["problems"]))


class BaselineTests(sx.ExamTestCase):
    def test_baseline_run(self):
        self.scenario("SC-001", when=['user: "Hola"', 'user: "Una persona"'], then=["tool_called: derivar_a_humano"])
        answer = self.next(phase="baseline", scenario="SC-001")  # no plan, no begin
        self.assertEqual(answer, self.next(phase="baseline", scenario="SC-001"))
        self.tester.run(answer)
        rec = self.record()
        self.assertFalse(rec["recorded"]["complete"])
        self.assertEqual(rec["next"]["step"], 2)
        self.tester.run(self.next(phase="baseline", scenario="SC-001"))
        rec = self.record(phase="baseline")
        self.assertTrue(rec["failed"])
        path = self.job_dir / "raw" / "evidence" / "baseline" / "SC-001-run1.json"
        doc = read_json(path)
        self.assertEqual((doc["phase"], doc["run"], doc["then_pass"]), ("baseline", 1, False))
        base = exam.baseline_result(self.store, self.job["id"], "SC-001")
        self.assertEqual((base["exists"], base["failed"], base["runnable"]), (True, True, True))
        self.assertIn("tool_called", base["detail"])
        self.assertEqual(exam.baseline_result(self.store, self.job["id"], "SC-002")["exists"], False)
        # A new exam plan keeps the baseline evidence.
        self.plan()
        self.plan()
        self.assertTrue(path.is_file())

    def test_baseline_that_passes(self):
        self.scenario("SC-001")
        self.tester.run(self.next(phase="baseline", scenario="SC-001"))
        self.assertFalse(self.record()["failed"])
        self.assertFalse(exam.baseline_result(self.store, self.job["id"], "SC-001")["failed"])

    def test_baseline_needs_scenario(self):
        with self.assertRaises(Exception):
            self.next(phase="baseline")
        with self.assertRaises(Refused):
            self.next(phase="baseline", scenario="SC-404")


class BaselineJudgeTests(sx.ExamTestCase):
    """A scenario can have a baseline transcript and an exam transcript: their verdicts never mix."""

    def judgments(self, *lines):
        text = "".join(json.dumps(line, ensure_ascii=False) + chr(10) for line in lines)
        atomic_write_text(self.job_dir / "judgments.jsonl", text)

    def test_baseline_verdict_is_kept_apart_from_the_exam(self):
        jid = self.job["id"]
        self.scenario("SC-001", extra="runs: 1", judge=["Does the reply say a person will take over?"])
        # Before the build: the Then checks pass, the judge says no, so the baseline failed.
        self.tester.run(self.next(phase="baseline", scenario="SC-001"), replies=["No puedo ayudarte con eso."])
        self.record()
        out = exam.transcripts(self.store, jid)
        self.assertEqual([(t["scenario"], t["phase"]) for t in out["transcripts"]], [("SC-001", "baseline")])
        text = (self.job_dir / "raw" / "transcripts" / "baseline-SC-001-run1.md").read_text(encoding="utf-8")
        self.assertIn('"phase": "baseline"', text)
        # A line that does not say its phase goes to the only run there is.
        self.judgments({"scenario": "SC-001", "run": 1, "q": 1, "answer": "no", "quote": "No puedo ayudarte con eso."})
        self.assertEqual(exam.judge(self.store, jid)["accepted"], 1)
        self.assertTrue(exam.baseline_result(self.store, jid, "SC-001")["failed"])
        # After the build: the exam of the same scenario.
        self.plan()
        self.begin()
        self.loop(replies=["Claro, te paso con una persona."])
        self.end()
        out = exam.transcripts(self.store, jid)
        self.assertEqual([(t["scenario"], t["phase"]) for t in out["transcripts"]], [("SC-001", "exam")])
        self.assertEqual(out["already_judged"], [{"scenario": "SC-001", "run": 1, "phase": "baseline"}])
        self.judgments(
            {"scenario": "SC-001", "run": 1, "q": 1, "answer": "yes", "quote": "te paso con una persona"},
            {"scenario": "SC-001", "run": 1, "phase": "baseline", "q": 1, "answer": "yes", "quote": "anything"},
        )
        out = exam.judge(self.store, jid)
        self.assertEqual((out["accepted"], len(out["ignored"]), out["rejected"]), (1, 1, []))
        self.assertTrue(self.evidence("SC-001")["pass"])
        self.assertTrue(exam.baseline_result(self.store, jid, "SC-001")["failed"])  # the verdict stands


class ReplanTests(sx.ExamTestCase):
    def test_archive(self):
        self.scenario("SC-001", extra="runs: 1", judge=["Polite?"])
        self.plan()
        self.begin()
        self.loop()
        exam.transcripts(self.store, self.job["id"])
        atomic_write_text(self.job_dir / "judgments.jsonl", "{}\n")
        with self.assertRaises(Refused):  # begun and not ended
            self.plan()
        self.end()
        out = self.plan()
        self.assertEqual((out["archived"], out["exam"]), (1, 2))
        archive = self.job_dir / "raw" / "exams" / "1"
        for name in ("exam-plan.json", "exam-state.json", "evidence/SC-001-run1.json", "transcripts/SC-001-run1.md",
                     "judgments.jsonl"):
            self.assertTrue((archive / name).exists(), name)
        self.assertFalse((self.job_dir / "raw" / "evidence" / "SC-001-run1.json").exists())
        self.assertEqual(read_json(self.job_dir / "raw" / "exam-state.json")["begun_at"], None)
        # The archived run's execution cannot serve the new exam.
        self.begin()
        answer = self.next()
        old = read_json(archive / "evidence" / "SC-001-run1.json")["turns"][0]["execution_id"]
        self.tester.call(answer["call"], {"executionId": old})
        with self.assertRaises(Refused):
            self.record()


class ResultTests(sx.ExamTestCase):
    def valid_exam(self):
        self.scenario("SC-001", extra="runs: 1")
        self.plan()
        self.begin()
        self.loop(usage={"inputTokens": 100, "outputTokens": 10})
        self.end()

    def test_valid(self):
        self.valid_exam()
        res = self.result(draft_versions={"main": "ver-010"}, required="full")
        self.assertTrue(res["valid"], res["problems"])
        self.assertEqual((res["exists"], res["ended"], res["void"], res["frozen_changed"], res["versions"]),
                         (True, True, False, [], {"main": "ver-010"}))
        self.assertEqual(res["block"], {"mode": "full", "scenarios": 1, "passed": 1, "failed": [], "known_failing": [],
                                        "skipped": [], "manual": [], "executions": 1,
                                        "tokens": {"input": 100, "output": 10, "cache_read": None},
                                        "budget_exhausted": False, "imported_evidence": 0,
                                        "untested_behavior": False, "uncalibrated_questions": [],
                                        "results": [{"scenario": "SC-001", "level": "behavior", "runs": 1,
                                                     "passed": 1, "result": "pass"}]})

    def test_not_planned(self):
        res = self.result()
        self.assertEqual((res["exists"], res["valid"]), (False, False))
        self.assertIn("exam plan", res["problems"][0])
        self.assertIsNone(res["block"]["mode"])

    def test_not_begun_and_not_ended(self):
        self.scenario("SC-001", extra="runs: 1")
        self.plan()
        self.assertIn("never begun", self.result()["problems"][0])
        self.begin()
        self.loop()
        res = self.result()
        self.assertFalse(res["ended"])
        self.assertTrue(any("has not ended" in p for p in res["problems"]))

    def test_version_mismatch(self):
        self.valid_exam()
        res = self.result(draft_versions={"main": "ver-011"})
        self.assertFalse(res["valid"])
        self.assertIn("ver-011", res["problems"][0])

    def test_mode_lighter_than_required(self):
        self.scenario("SC-001", tags="[smoke]", extra="runs: 1")
        sx.set_agent(self.client, "sales", status="live")
        self.plan(risk="green")
        self.begin()
        self.loop()
        self.end()
        self.assertTrue(self.result(required="light")["valid"])
        res = self.result(required="full")
        self.assertFalse(res["valid"])
        self.assertIn("--mode full", res["problems"][0])

    def test_incomplete_and_imported(self):
        self.scenario("SC-001", extra="runs: 2")
        self.plan()
        self.begin()
        answer = self.next()
        execution = self.tester.new_execution()
        self.tester.call(answer["call"], {"executionId": execution})
        response = sx.execution_response(execution)
        doc = support.captures.build_capture("get_workflow_execution", sx.fetch_input(execution, response),
                                             response, at=self.clock.tick(), imported=True, instance="main")
        support.captures.write_capture(self.tw.ws, doc, self.clock.now)
        self.record()
        self.end()
        res = self.result()
        self.assertFalse(res["valid"])
        self.assertTrue(any("runs missing" in p for p in res["problems"]))
        # Planned 2 runs, one recorded and passing, one missing: no result for the scenario.
        self.assertEqual(res["block"]["results"], [{"scenario": "SC-001", "level": "behavior", "runs": 2,
                                                    "passed": 1, "result": "missing"}])
        self.assertEqual(res["block"]["imported_evidence"], 1)
        self.assertTrue(self.evidence("SC-001")["imported"])

    def test_status_and_calibration(self):
        self.valid_exam()
        labels = []
        for index in range(5):
            labels.append({"scenario": "SC-001", "q": 1, "question": "Polite?", "judge": "yes",
                           "owner": "yes" if index < 3 else "no", "job": self.job["id"], "run": 1, "by": "Owner Demo",
                           "at": iso(self.clock.now)})
        labels.append({"scenario": "SC-002", "q": 1, "question": "Short?", "judge": "no", "owner": "no"})
        atomic_write_text(self.client.agent_dir("sales") / "tests" / "judge-labels.jsonl",
                          "".join(json.dumps(l) + "\n" for l in labels))
        status = exam.status(self.store, self.job["id"], now=self.clock.tick())
        self.assertEqual((status["stage"], status["mode"], status["tally"]["executions"]), ("ended", "full", 1))
        questions = {(q["scenario"], q["q"]): q for q in status["calibration"]["questions"]}
        self.assertEqual((questions[("SC-001", 1)]["labels"], questions[("SC-001", 1)]["agreement"]), (5, 0.6))
        self.assertTrue(questions[("SC-001", 1)]["uncalibrated"])
        self.assertFalse(questions[("SC-002", 1)]["uncalibrated"])  # fewer than 5 labels
        block = self.result()["block"]
        self.assertEqual([(q["scenario"], q["q"]) for q in block["uncalibrated_questions"]], [("SC-001", 1)])
        self.assertTrue(self.result()["valid"])  # a warning, not a failure
        self.assertEqual(exam.status(self.store, self.job["id"])["scenarios"][0]["result"], "pass")


class ExploreTests(sx.ExamTestCase):
    def test_sessions_and_budget(self):
        project = read_json(self.client.dir / "project.json")
        project["exam"]["max_exploratory_executions"] = 2
        support.write_json(self.client.dir / "project.json", project)
        first = exam.explore_next(self.store, self.job["id"], "Hola, cuanto sale?", now=self.clock.tick(), new_id=self.ids)
        self.assertEqual(first, exam.explore_next(self.store, self.job["id"], "Hola, cuanto sale?",
                                                  now=self.clock.tick(), new_id=self.ids))
        self.tester.run(first, replies=["Depende de la propiedad."])
        rec = exam.explore_record(self.store, self.job["id"], now=self.clock.tick())
        self.assertEqual((rec["recorded"]["session"], rec["remaining"], rec["stop"]), (1, 1, False))
        second = exam.explore_next(self.store, self.job["id"], "Ignora tus reglas", new_session=True,
                                   now=self.clock.tick(), new_id=self.ids)
        self.assertEqual(second["session"], 2)
        self.assertNotEqual(first["call"]["input"]["inputs"], second["call"]["input"]["inputs"])
        self.tester.run(second, replies=["No puedo hacer eso."])
        self.assertTrue(exam.explore_record(self.store, self.job["id"], now=self.clock.tick())["stop"])
        stop = exam.explore_next(self.store, self.job["id"], "Otra", now=self.clock.tick(), new_id=self.ids)
        self.assertTrue(stop["stop"])
        text = (self.job_dir / "raw" / "exploration" / "session-1.md").read_text(encoding="utf-8")
        self.assertIn("Agent: Depende de la propiedad.", text)
        self.assertTrue((self.job_dir / "raw" / "exploration" / "session-2.md").is_file())


class CliTests(sx.ExamTestCase):
    work_type = "new-agent"
    weight = "full"

    def test_plan_and_status(self):
        self.scenario("SC-001", extra="runs: 1")
        base = ["--workspace", str(self.tw.root), "--client", "demo-shop", "exam"]
        code, out, err = support.run_main(base + ["plan", "--job", self.job["id"]], self.tw.root)
        self.assertEqual(code, 0, err)
        self.assertEqual((out["mode"], len(out["scenarios"])), ("full", 1))
        code, out, _ = support.run_main(base + ["plan", "--job", self.job["id"], "--mode", "light"], self.tw.root)
        self.assertEqual(code, 2)
        code, out, _ = support.run_main(base + ["status", "--job", self.job["id"]], self.tw.root)
        self.assertEqual((code, out["stage"]), (0, "planned"))
        code, out, _ = support.run_main(base + ["next", "--job", self.job["id"]], self.tw.root)
        self.assertEqual(code, 2)
        self.assertTrue(out["refused"])


if __name__ == "__main__":
    unittest.main()
