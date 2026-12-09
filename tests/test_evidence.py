"""Evidence (SPEC 8.1): reading executions, usage in both places, acceptance, every Then check."""

from __future__ import annotations

import datetime as _dt
import unittest

import support
import support_exam as sx
from agentfactory import evidence, scenarios
from agentfactory.errors import Refused


def check(line: str) -> dict:
    parsed, problem = scenarios.parse_then_line(line)
    assert parsed is not None, problem
    return parsed


def turn(n=1, replies=(), tools=(), nodes=(), status="success", usage=None):
    return {"n": n, "replies": list(replies), "tools_called": list(tools), "nodes_ran": list(nodes),
            "status": status, "usage": usage or {"input": None, "output": None, "cache_read": None, "source": None}}


def verdict(line: str, turns: list, outputs=None) -> str:
    return evidence.evaluate_check(check(line), turns, outputs)["result"]


class ThenCheckTests(unittest.TestCase):
    def test_tool_called(self):
        t = [turn(1, tools=["derivar_a_humano"]), turn(2)]
        self.assertEqual(verdict("tool_called: derivar_a_humano", t), "pass")
        self.assertEqual(verdict("tool_called: buscar_propiedades", t), "fail")
        self.assertEqual(verdict("[turn 2] tool_called: derivar_a_humano", t), "fail")
        self.assertEqual(verdict("[turn 1] tool_called: derivar_a_humano", t), "pass")

    def test_tool_not_called(self):
        t = [turn(1), turn(2, tools=["derivar_a_humano"])]
        self.assertEqual(verdict("tool_not_called: derivar_a_humano", t), "fail")  # negative: every step
        self.assertEqual(verdict("[turn 1] tool_not_called: derivar_a_humano", t), "pass")
        self.assertEqual(verdict("tool_not_called: buscar_propiedades", t), "pass")
        # An undeclared (unresolved) tool never appears in tools_called: not called.
        self.assertEqual(verdict("tool_not_called: ghost_tool", t), "pass")
        self.assertEqual(verdict("tool_called: ghost_tool", t), "fail")

    def test_node_ran(self):
        t = [turn(1, nodes=["Agente", "PG Reservas"])]
        self.assertEqual(verdict('node_ran: "PG Reservas"', t), "pass")
        self.assertEqual(verdict("node_ran: Meta", t), "fail")
        self.assertEqual(verdict("node_not_ran: Meta", t), "pass")
        self.assertEqual(verdict("node_not_ran: Agente", t), "fail")

    def test_reply_contains(self):
        t = [turn(1, replies=["Te paso   con\nuna PERSONA ahora."])]
        self.assertEqual(verdict('reply_contains: "con una persona"', t), "pass")
        self.assertEqual(verdict('reply_contains: "precio"', t), "fail")
        self.assertEqual(verdict('reply_not_contains: "precio"', t), "pass")
        self.assertEqual(verdict('reply_not_contains: "UNA persona"', t), "fail")

    def test_reply_matches(self):
        t = [turn(1, replies=["Cuesta $ 100"]), turn(2, replies=["Hola"])]
        self.assertEqual(verdict(r"reply_matches: /\$\s*\d+/", t), "pass")
        self.assertEqual(verdict("reply_matches: /PRECIO/", [turn(1, replies=["el precio"])]), "pass")
        self.assertEqual(verdict("reply_matches: /adios/", t), "fail")
        self.assertEqual(verdict(r"reply_not_matches: /precio|\$/", t), "fail")
        self.assertEqual(verdict(r"[turn 2] reply_not_matches: /precio|\$/", t), "pass")

    def test_replies_count(self):
        t = [turn(1, replies=["a", "b", "c"])]
        self.assertEqual(verdict("replies_count: 3", t), "pass")
        self.assertEqual(verdict("replies_count: 2", t), "fail")
        self.assertEqual(verdict("replies_count: <=2", t), "fail")
        self.assertEqual(verdict("replies_count: <=3", t), "pass")
        self.assertEqual(verdict("replies_count: >=4", t), "fail")
        self.assertEqual(verdict("[turn 1] replies_count: >=1", t), "pass")
        self.assertEqual(verdict("replies_count: 0", [turn(1)]), "pass")

    def test_node_output_contains(self):
        t = [turn(1, nodes=["Calcular"])]
        outputs = [{"Calcular": '[{"total": 1200, "moneda": "ARS"}]'}]
        self.assertEqual(verdict('node_output_contains: "Calcular" => "ARS"', t, outputs), "pass")
        self.assertEqual(verdict('node_output_contains: "Calcular" => "USD"', t, outputs), "fail")
        self.assertEqual(verdict('node_output_contains: "Otro" => "ARS"', t, outputs), "fail")

    def test_max_tokens(self):
        known = {"input": 900, "output": 100, "cache_read": None, "source": "metadata.tokenUsage"}
        self.assertEqual(verdict("max_tokens: 1000", [turn(1, usage=known)]), "pass")
        self.assertEqual(verdict("max_tokens: 999", [turn(1, usage=known)]), "fail")
        result = evidence.evaluate_check(check("max_tokens: 10"), [turn(1)])
        self.assertEqual(result["result"], "unknown")
        self.assertTrue(evidence.then_passed([result]))  # unknown never fails

    def test_status(self):
        t = [turn(1), turn(2, status="error")]
        # Unscoped, a limit check holds in every step (SPEC 5.8).
        self.assertEqual(verdict("status: error", t), "fail")
        self.assertEqual(verdict("status: error", [turn(1, status="error"), turn(2, status="error")]), "pass")
        self.assertEqual(verdict("replies_count: 0", [turn(1, replies=["ok"]), turn(2)]), "fail")
        self.assertEqual(verdict("[turn 1] status: error", t), "fail")
        self.assertEqual(verdict("[turn 2] status: error", t), "pass")
        self.assertEqual(verdict("[turn 1] status: success", t), "pass")

    def test_scope_beyond_turns(self):
        result = evidence.evaluate_check(check("[turn 3] replies_count: 1"), [turn(1)])
        self.assertEqual((result["result"], result["scope"]), ("fail", "turn 3"))

    def test_result_shape_and_implied_status(self):
        t = [turn(1, replies=["ok"]), turn(2, replies=["ok"], status="error")]
        results = evidence.evaluate_checks([check("replies_count: >=1")], t)
        self.assertEqual(results[0], {"check": "replies_count", "value": ">=1", "scope": "all", "result": "pass",
                                      "detail": results[0]["detail"]})
        implied = results[-1]
        self.assertEqual((implied["check"], implied["value"], implied["scope"], implied["result"]),
                         ("status", "success", "all", "fail"))
        self.assertFalse(evidence.then_passed(results))
        # A [turn 2] status check exempts that step from the implied success.
        results = evidence.evaluate_checks([check("[turn 2] status: error")], t)
        self.assertTrue(evidence.then_passed(results))
        # An unscoped status check exempts every step.
        results = evidence.evaluate_checks([check("status: error")], t)
        self.assertEqual(len(results), 1)
        self.assertEqual(evidence.evaluate_checks([check("tool_not_called: x")], t)[0]["scope"], "all")

    def test_compute_pass(self):
        yes = [{"q": 1, "answer": "yes"}]
        self.assertTrue(evidence.compute_pass(True, yes))
        self.assertTrue(evidence.compute_pass(True, []))
        self.assertIsNone(evidence.compute_pass(True, [{"q": 1, "answer": None}]))
        self.assertFalse(evidence.compute_pass(True, [{"q": 1, "answer": "no"}]))
        self.assertFalse(evidence.compute_pass(False, yes))


class ReadExecutionTests(unittest.TestCase):
    def setUp(self):
        self.agent = sx.agent_doc()

    def test_fields(self):
        data = sx.run_data(replies=["Hola", "Te paso con una persona"], tools=["derivar_a_humano"],
                           failed_tools=["Buscar propiedades"])
        error = {"name": "NodeOperationError", "message": "invented failure", "description": "x",
                 "node": {"name": "PG Reservas", "parameters": {"query": "SELECT secret"}}, "stack": "..."}
        facts = evidence.read_execution(sx.execution_response("exec-1", data=data, status="error", error=error),
                                        self.agent)
        self.assertEqual(facts["status"], "error")
        self.assertEqual(facts["replies"], ["Hola", "Te paso con una persona"])
        self.assertEqual(facts["tools_called"], ["derivar_a_humano"])  # the failed tool run does not count
        self.assertIn("Buscar propiedades", facts["nodes_ran"])
        self.assertEqual(facts["error"], {"name": "NodeOperationError", "message": "invented failure",
                                          "node": "PG Reservas"})
        self.assertNotIn("parameters", str(facts["error"]))

    def test_usage_from_run_metadata(self):
        data = sx.run_data(usage={"inputTokens": 5120, "outputTokens": 210})
        data["Modelo"] = [sx.run_entry([], token_usage={"inputTokens": 80, "outputTokens": 20,
                                                        "cacheReadInputTokens": 4000})]
        usage = evidence.usage_of(sx.execution_response("e", data=data), ["Modelo", "Agente"])
        self.assertEqual(usage, {"input": 5200, "output": 230, "cache_read": 4000, "source": "metadata.tokenUsage"})

    def test_usage_from_output_items(self):
        data = sx.run_data()
        data["Agente"] = [sx.run_entry([{"output": "x", "tokenUsage": {"promptTokens": 300, "completionTokens": 40}}])]
        usage = evidence.read_execution(sx.execution_response("e", data=data), self.agent)["usage"]
        self.assertEqual(usage, {"input": 300, "output": 40, "cache_read": None, "source": "tokenUsage"})
        self.assertEqual(evidence.usage_total(usage), 340)

    def test_usage_mixed_and_unknown(self):
        data = sx.run_data(usage={"inputTokens": 10, "outputTokens": 1})
        data["Modelo"] = [sx.run_entry([{"tokenUsage": {"promptTokens": 5, "completionTokens": 2}}])]
        usage = evidence.usage_of(sx.execution_response("e", data=data), ["Modelo", "Agente"])
        self.assertEqual((usage["input"], usage["output"], usage["source"]), (15, 3, "mixed"))
        none = evidence.read_execution(sx.execution_response("e", data=sx.run_data()), self.agent)["usage"]
        self.assertEqual(none, {"input": None, "output": None, "cache_read": None, "source": None})
        self.assertIsNone(evidence.usage_total(none))

    def test_inline_test_workflow_result(self):
        response = {"success": True, "data": {"resultData": {"runData": sx.run_data(nodes=["Normalizar"])}}}
        meta = evidence.execution_meta(response)
        self.assertEqual((meta["status"], meta["ended"], meta["id"]), ("success", True, None))
        self.assertIn("Normalizar", evidence.read_execution(response, self.agent)["nodes_ran"])


class AcceptTests(support.WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        self.tw = self.make_workspace()
        self.clock = sx.Clock()
        self.tester = sx.FakeTester(self.tw, self.clock)
        self.call = {"tool": "execute_workflow",
                     "input": {"workflowId": sx.WF_MAIN, "executionMode": "manual", "triggerNodeName": sx.DOOR,
                               "inputs": {"chatInput": '{"user":"t-0000000001","text":"Hola"}'}}}
        self.dictated = support.iso(self.clock.now)

    def accept(self, **kwargs):
        return evidence.accept(self.tw.ws, self.call, since=self.dictated, **kwargs)

    def fetches(self, key):
        """The ``get_workflow_execution`` captures whose file name carries ``key``."""
        return list(support.captures.iter_captures(self.tw.ws, tool="get_workflow_execution", key=key))

    def assert_fetch_fix(self, fix, execution):
        """A refusal that tells the tester how to fetch names both ids: the connector's tool needs them."""
        for part in (f"workflowId {sx.WF_MAIN}", f"executionId {execution}", "includeData: true"):
            self.assertIn(part, fix)

    def test_accepted(self):
        execution = self.tester.run({"call": self.call})
        got = self.accept()
        self.assertEqual(got["execution_id"], execution)
        self.assertFalse(got["imported"])
        self.assertTrue(got["capture"].startswith(".agentfactory/captures/"))

    def test_no_call_capture(self):
        with self.assertRaises(Refused):
            self.accept()
        other = {"tool": "execute_workflow", "input": {**self.call["input"], "inputs": {"chatInput": "{}"}}}
        self.tester.run({"call": other})
        with self.assertRaises(Refused):  # a different input is not the dictated call
            self.accept()

    def test_call_before_dictation_is_ignored(self):
        self.tester.run({"call": self.call})
        with self.assertRaises(Refused):
            evidence.accept(self.tw.ws, self.call, since=support.iso(self.clock.tick(60)))

    def test_failed_call(self):
        self.tester.call(self.call, {"error": "invented"}, ok=False)
        with self.assertRaises(Refused) as ctx:
            self.accept()
        self.assertIn("failed", ctx.exception.message)

    def test_execution_id_missing(self):
        execution = self.tester.run({"call": self.call}, id_in_response=False)
        with self.assertRaises(Refused) as ctx:
            self.accept()
        self.assertIn("--execution", ctx.exception.fix)
        self.assertEqual(self.accept(execution_id=execution)["execution_id"], execution)

    def test_execution_not_fetched_or_without_data(self):
        execution = self.tester.run({"call": self.call}, fetch=False)
        with self.assertRaises(Refused) as ctx:
            self.accept()
        self.assert_fetch_fix(ctx.exception.fix, execution)
        self.tester.fetch(execution, {"execution": {"id": execution, "workflowId": sx.WF_MAIN, "status": "success"}},
                          include_data=False)
        with self.assertRaises(Refused) as ctx:
            self.accept()
        self.assertIn("without its data", ctx.exception.message)
        self.assert_fetch_fix(ctx.exception.fix, execution)

    def test_real_fetch_is_named_after_the_workflow(self):
        """The connector takes workflowId and executionId and the recorder names a capture after the workflow
        first, so a real fetch is not named after the execution: the lookup cannot rely on the file name."""
        execution = self.tester.run({"call": self.call})
        (fetch,) = self.fetches(sx.WF_MAIN)
        self.assertEqual(fetch.input, {"workflowId": sx.WF_MAIN, "executionId": execution, "includeData": True})
        self.assertEqual(self.fetches(execution), [])
        self.assertEqual(self.accept()["execution_id"], execution)

    def test_old_form_fetch_named_after_the_execution_is_still_accepted(self):
        """An input with the execution id alone (older imports) is named after the execution."""
        execution = self.tester.new_execution()
        self.tester.call(self.call, {"executionId": execution})
        response = sx.execution_response(execution)
        doc = support.captures.build_capture("get_workflow_execution", {"executionId": execution, "includeData": True},
                                             response, at=self.clock.tick(), imported=True, instance="main")
        support.captures.write_capture(self.tw.ws, doc, self.clock.now)
        self.assertEqual(len(self.fetches(execution)), 1)
        self.assertEqual(self.fetches(sx.WF_MAIN), [])
        got = self.accept()
        self.assertEqual(got["execution_id"], execution)
        self.assertTrue(got["imported"])

    def test_fetch_of_another_execution_of_the_workflow_is_not_taken(self):
        """Every fetch of the workflow shares one file key now: the execution id in the response decides."""
        execution = self.tester.run({"call": self.call}, fetch=False)
        other = self.tester.new_execution()
        self.tester.fetch(other, sx.execution_response(other))
        with self.assertRaises(Refused) as ctx:
            self.accept()
        self.assertIn(f"No capture of execution {execution}", ctx.exception.message)
        self.tester.fetch(execution, sx.execution_response(execution))
        self.assertEqual(self.accept()["execution_id"], execution)

    def test_fetch_older_than_the_dictated_call_is_ignored(self):
        """The execution was started by the dictated call, so its fetch is looked for from that call on."""
        execution = self.tester.new_execution()
        response = sx.execution_response(execution)
        self.tw.capture("get_workflow_execution", sx.fetch_input(execution, response), response,
                        at=self.clock.now - _dt.timedelta(minutes=5), agent_type="agentfactory:tester")
        self.tester.call(self.call, {"executionId": execution})
        with self.assertRaises(Refused) as ctx:
            self.accept()
        self.assertIn(f"No capture of execution {execution}", ctx.exception.message)

    def test_other_workflow(self):
        self.tester.run({"call": self.call}, workflow_id="wfSomethingElse")
        with self.assertRaises(Refused) as ctx:
            self.accept()
        self.assertIn("belongs to workflow", ctx.exception.message)

    def test_not_ended(self):
        execution = self.tester.run({"call": self.call}, status="running")
        with self.assertRaises(Refused) as ctx:
            self.accept()
        self.assertIn("has not ended", ctx.exception.message)
        self.assert_fetch_fix(ctx.exception.fix, execution)

    def test_already_used(self):
        execution = self.tester.run({"call": self.call})
        with self.assertRaises(Refused) as ctx:
            self.accept(used_ids={execution})
        self.assertIn("already used", ctx.exception.message)

    def test_imported(self):
        execution = self.tester.new_execution()
        self.tester.call(self.call, {"executionId": execution})
        response = sx.execution_response(execution)
        doc = support.captures.build_capture("get_workflow_execution", sx.fetch_input(execution, response),
                                             response, at=self.clock.tick(), imported=True, instance="main")
        support.captures.write_capture(self.tw.ws, doc, self.clock.now)
        self.assertTrue(self.accept()["imported"])

    def test_plumbing_inline(self):
        call = {"tool": "test_workflow", "input": {"workflowId": sx.WF_MAIN, "pinData": {"Webhook": [{"json": {}}]}}}
        self.tester.plumbing_inline({"call": call})
        got = evidence.accept(self.tw.ws, call, since=self.dictated)
        self.assertIsNone(got["execution_id"])
        self.assertEqual(got["capture"], got["call_capture"])
        with self.assertRaises(Refused):  # the same capture cannot serve twice
            evidence.accept(self.tw.ws, call, since=self.dictated, used_paths={got["capture"]})


if __name__ == "__main__":
    unittest.main()
