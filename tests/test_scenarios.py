"""Scenario parsing, the whole Then grammar, and scenarios check (errors vs unresolved)."""

from __future__ import annotations

import json
import unittest

import support
from agentfactory import scenarios


def scenario(level="behavior", status="draft", when='- user: "Hello"', then="- replies_count: >=1", judge="",
             extra="", sid="SC-001"):
    judge_part = f"\n## Judge\n{judge}\n" if judge is not None else ""
    return (f"---\nid: {sid}\ntitle: Demo scenario\nrules: []\ntags: [demo]\nlevel: {level}\nstatus: {status}\n{extra}---\n"
            f"## Given\nA customer.\n\n## When\n{when}\n\n## Then\n{then}\n{judge_part}")


class ThenGrammarTests(unittest.TestCase):
    def ok(self, text):
        check, error = scenarios.parse_then_line(text)
        self.assertIsNone(error, text)
        return check

    def bad(self, text):
        check, error = scenarios.parse_then_line(text)
        self.assertIsNone(check, text)
        self.assertTrue(error)

    def test_names(self):
        c = self.ok("tool_called: handoff")
        self.assertEqual((c["parsed"], c["scope"], c["polarity"]), ({"name": "handoff"}, "any", "positive"))
        c = self.ok('tool_not_called: "Create Order"')
        self.assertEqual((c["parsed"]["name"], c["scope"], c["polarity"]), ("Create Order", "all", "negative"))
        self.ok("node_ran: Send Reply")
        self.ok('node_not_ran: "Send Reply"')
        self.bad('tool_called: "x" extra')
        self.bad('tool_called: ""')

    def test_texts(self):
        c = self.ok('reply_contains: "a \\"quoted\\" word"')
        self.assertEqual(c["parsed"]["text"], 'a "quoted" word')
        self.ok('reply_not_contains: "free shipping"')
        self.bad("reply_contains: unquoted")
        self.bad('reply_contains: ""')

    def test_regex(self):
        self.assertEqual(self.ok("reply_matches: /price \\d+/")["parsed"]["pattern"], "price \\d+")
        self.ok("reply_not_matches: /guarantee/i")
        self.bad("reply_matches: no slashes")
        self.bad("reply_matches: /x/g")
        self.bad("reply_matches: /(/")
        self.bad("reply_matches: //")

    def test_counts_ints_status(self):
        self.assertEqual(self.ok("replies_count: 2")["parsed"], {"op": "==", "n": 2})
        self.assertEqual(self.ok("replies_count: <=2")["parsed"], {"op": "<=", "n": 2})
        self.assertEqual(self.ok("replies_count: >= 1")["parsed"], {"op": ">=", "n": 1})
        self.assertEqual(self.ok("replies_count: =3")["parsed"], {"op": "==", "n": 3})
        self.bad("replies_count: many")
        self.assertEqual(self.ok("max_tokens: 4000")["parsed"], {"n": 4000})
        self.bad("max_tokens: 4k")
        self.assertEqual(self.ok("status: error")["parsed"], {"status": "error"})
        self.bad("status: maybe")

    def test_node_output(self):
        c = self.ok('node_output_contains: "Lookup Price" => "USD"')
        self.assertEqual(c["parsed"], {"node": "Lookup Price", "text": "USD"})
        self.bad('node_output_contains: "Lookup Price" "USD"')
        self.bad('node_output_contains: Lookup => "USD"')

    def test_turn_scope_and_unknown(self):
        c = self.ok("[turn 2] reply_contains: \"hi\"")
        self.assertEqual((c["turn"], c["scope"]), (2, "turn"))
        self.bad("[turn 0] replies_count: 1")
        self.bad("unknown_check: 1")
        self.bad("just text")
        self.bad("replies_count:")


class ParseTests(unittest.TestCase):
    def test_full_scenario(self):
        sc = scenarios.parse_text(scenario(when='- user: "Hi"\n- user: "Price?"', then='- [turn 2] reply_contains: "USD"',
                                           judge="- Is it polite?", extra="runs: 5\nbase: admits-unknown\n"),
                                  "SC-001-demo.md")
        self.assertEqual(sc["errors"], [])
        self.assertEqual([s["value"] for s in sc["when"]], ["Hi", "Price?"])
        self.assertEqual(sc["when"][1]["n"], 2)
        self.assertEqual(sc["then"][0]["turn"], 2)
        self.assertEqual(sc["judge"][0]["question"], "Is it polite?")
        self.assertEqual((sc["runs"], sc["base"]), (5, "admits-unknown"))
        self.assertEqual(sc["then"][0]["line"], 19)  # line numbers count from the file's first line

    def test_comments_are_stripped(self):
        text = scenario(when='<!-- - user: "guidance" -->\n- user: "Hi"', then="<!-- free text -->\n- replies_count: 1")
        sc = scenarios.parse_text(text, "SC-001-demo.md")
        self.assertEqual(sc["errors"], [])
        self.assertEqual(len(sc["when"]), 1)

    def test_format_errors(self):
        cases = {
            "SC-1-bad.md": scenario(),
            "SC-002-x.md": scenario(),  # id does not match
        }
        for name, text in cases.items():
            self.assertTrue(scenarios.parse_text(text, name)["errors"], name)
        self.assertTrue(scenarios.parse_text("no frontmatter", "SC-001-x.md")["errors"])
        self.assertTrue(scenarios.parse_text("---\nid: [\n---\n", "SC-001-x.md")["errors"])
        self.assertTrue(scenarios.parse_text(scenario(level="exotic"), "SC-001-x.md")["errors"])
        self.assertTrue(scenarios.parse_text(scenario(status="done"), "SC-001-x.md")["errors"])
        self.assertTrue(scenarios.parse_text(scenario(extra="rules: [R1]\n").replace("rules: []\n", ""), "SC-001-x.md")["errors"])
        self.assertTrue(scenarios.parse_text(scenario(extra="runs: 0\n"), "SC-001-x.md")["errors"])
        self.assertTrue(scenarios.parse_text(scenario(when="free text line"), "SC-001-x.md")["errors"])
        self.assertTrue(scenarios.parse_text(scenario(when="- input: ../secret.json"), "SC-001-x.md")["errors"])
        self.assertTrue(scenarios.parse_text(scenario(then='- [turn 3] replies_count: 1'), "SC-001-x.md")["errors"])

    def test_levels(self):
        plumbing = scenario(level="plumbing", when="- pin: fixtures/a.json", then="- status: success", judge=None)
        self.assertEqual(scenarios.parse_text(plumbing, "SC-001-x.md")["errors"], [])
        bad = scenario(level="plumbing", when='- user: "Hi"', then="- status: success", judge="- A question?")
        messages = " ".join(e["message"] for e in scenarios.parse_text(bad, "SC-001-x.md")["errors"])
        self.assertIn("pin", messages)
        self.assertIn("Judge", messages)
        self.assertTrue(scenarios.parse_text(scenario(when="- pin: fixtures/a.json"), "SC-001-x.md")["errors"])

    def test_manual_scenario_judge_optional(self):
        manual = scenario(level="manual", status="active", when='- input: fixtures/call.json', then="", judge=None)
        self.assertEqual(scenarios.parse_text(manual, "SC-001-x.md")["errors"], [])

    def test_active_requirements(self):
        self.assertTrue(scenarios.parse_text(scenario(status="active", then="", judge=""), "SC-001-x.md")["errors"])
        self.assertTrue(scenarios.parse_text(scenario(status="active", when='- user: "_TODO_"'), "SC-001-x.md")["errors"])
        self.assertEqual(scenarios.parse_text(scenario(status="active", then="", judge="- Polite?"), "SC-001-x.md")["errors"], [])
        self.assertEqual(scenarios.parse_text(scenario(status="draft", when='- user: "_TODO_"'), "SC-001-x.md")["errors"], [])


class CheckAgentTests(support.WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        self.tw = self.make_workspace()
        self.client = self.tw.add_client()
        self.tw.add_agent(self.client, "sales")
        self.base = ["handoff-on-request", "admits-unknown"]

    def check(self, known_nodes=None):
        from agentfactory.agents import load_agent

        agent = load_agent(self.client.dir, "sales")
        return scenarios.check_agent(self.client.dir, "sales", agent, self.base, known_nodes)

    def activate_base(self):
        for name in ("SC-001-handoff-on-request.md", "SC-002-admits-unknown.md"):
            path = self.client.agent_dir("sales") / "tests" / name
            path.write_text(path.read_text(encoding="utf-8").replace("status: draft", "status: active"), encoding="utf-8")

    def test_templates_ignored_and_base_coverage_counts_active_only(self):
        result = self.check()
        self.assertEqual(result["scenarios"], 2)  # SC-000 ignored
        self.assertFalse(result["valid"])
        self.assertEqual(result["base_missing"], self.base)
        self.activate_base()
        result = self.check()
        self.assertTrue(result["valid"], result["errors"])

    def test_waived_by_existing_decision_covers_base(self):
        self.activate_base()
        path = self.client.agent_dir("sales") / "tests" / "SC-002-admits-unknown.md"
        text = path.read_text(encoding="utf-8").replace("status: active", "status: draft\nwaived_by: \"0001\"")
        path.write_text(text, encoding="utf-8")
        result = self.check()
        self.assertIn("admits-unknown", result["base_missing"])
        self.assertTrue(any("0001" in e["message"] for e in result["errors"]))
        self.tw.add_decision(self.client, 1)
        result = self.check()
        self.assertTrue(result["valid"], result["errors"])

    def test_known_base_debt_is_not_an_error(self):
        """An adopted agent whose base scenarios are already recorded as debt must not fail every later job."""
        self.assertFalse(self.check()["valid"])
        self.tw.write_scenario(self.client, "sales", "../debt.json", json.dumps(
            {"schema_version": 1, "findings": [{"rule": "base-scenarios-present", "workflow": None, "node": None,
                                                "since": "2026-12-01", "job": "20261201-001-adopt"}]}))
        result = self.check()
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["base_missing"], self.base)
        self.assertEqual(len(result["known"]), 2)
        self.assertTrue(all("known debt" in k["message"] for k in result["known"]))
        code, out, _ = support.run_main(["scenarios", "check", "--agent", "sales"], self.client.dir)
        self.assertEqual(code, 0, out)

    def test_rule_links_are_errors(self):
        self.activate_base()
        self.tw.write_scenario(self.client, "sales", "SC-003-rule.md",
                               scenario(sid="SC-003").replace("rules: []", "rules: [BR-007]"))
        self.assertFalse(self.check()["valid"])
        self.tw.add_rule(self.client, 7)
        self.assertTrue(self.check()["valid"])

    def test_unresolved_never_errors(self):
        self.activate_base()
        text = scenario(sid="SC-003", status="active", when="- input: fixtures/missing.json",
                        then='- tool_called: lookup_price\n- node_ran: "Ghost Node"\n- node_output_contains: "AI Agent" => "x"')
        self.tw.write_scenario(self.client, "sales", "SC-003-unresolved.md", text)
        result = self.check(known_nodes={"AI Agent", "Send Reply"})
        self.assertTrue(result["valid"], result["errors"])
        names = sorted((u["check"], u["name"]) for u in result["unresolved"])
        self.assertEqual(names, [("input", "fixtures/missing.json"), ("node_ran", "Ghost Node"),
                                 ("tool_called", "lookup_price")])
        self.assertTrue(all(u["scenario"] == "SC-003" for u in result["unresolved"]))
        self.assertEqual(len(self.check()["unresolved"]), 2)  # node names unchecked without a capture

    def test_unresolved_function_and_fixture_json(self):
        folder = self.client.agent_dir("sales")
        (folder / "tests" / "fixtures" / "call.json").write_text("{not json", encoding="utf-8")
        sc = scenarios.parse_text(scenario(sid="SC-003", when="- input: fixtures/call.json",
                                           then="- tool_called: lookup_price"), "SC-003-x.md")
        agent = {"ai": {"tools": [{"name": "lookup_price"}]}}
        self.assertEqual(scenarios.unresolved(sc, folder, agent), [])
        self.tw.write_scenario(self.client, "sales", "SC-003-x.md", scenario(sid="SC-003", when="- input: fixtures/call.json"))
        self.activate_base()
        self.assertFalse(self.check()["valid"])  # invalid fixture JSON is an error

    def test_known_node_names_from_capture(self):
        self.tw.bind_workflow(self.client, "sales")
        from agentfactory.agents import load_agent

        self.assertIsNone(scenarios.known_node_names(self.tw.ws, load_agent(self.client.dir, "sales")))
        self.tw.capture("get_workflow_details")
        names = scenarios.known_node_names(self.tw.ws, load_agent(self.client.dir, "sales"))
        self.assertEqual(names, {"Chat Trigger", "AI Agent", "Send Reply"})

    def test_cli_exit_codes(self):
        code, out, _ = support.run_main(["scenarios", "check", "--agent", "sales"], self.client.dir)
        self.assertEqual(code, 2)
        self.activate_base()
        self.tw.write_scenario(self.client, "sales", "SC-003-x.md",
                               scenario(sid="SC-003", then="- tool_called: undeclared_tool"))
        code, out, _ = support.run_main(["scenarios", "check", "--agent", "sales"], self.client.dir)
        self.assertEqual(code, 0, out)
        self.assertEqual(len(out["unresolved"]), 1)
        code, out, _ = support.run_main(["scenarios", "list", "--agent", "sales"], self.client.dir)
        self.assertEqual(code, 0)


class PauseTests(support.WorkspaceTestCase):
    """Pausing a scenario is the owner's accepted decision about what is no longer watched (SPEC 5.8)."""

    def setUp(self):
        super().setUp()
        self.tw = self.make_workspace()
        self.client = self.tw.add_client()
        self.tw.add_agent(self.client, "sales")
        self.tw.write_scenario(self.client, "sales", "SC-003-extra.md", scenario(sid="SC-003", status="active"))
        self.path = self.client.agent_dir("sales") / "tests" / "SC-003-extra.md"

    def cli(self, *args):
        return support.run_main(["scenarios", *args, "--agent", "sales"], self.client.dir)

    def status(self):
        return scenarios.parse_file(self.path)

    def test_pause_needs_an_accepted_decision(self):
        code, out, _ = self.cli("pause", "--scenario", "SC-003", "--decision", "0001")
        self.assertEqual(code, 2)
        self.assertIn("0001", out["reason"])
        self.tw.add_decision(self.client, 1, status="proposed")
        code, out, _ = self.cli("pause", "--scenario", "SC-003", "--decision", "0001")
        self.assertEqual(code, 2)
        self.assertIn("accepted", out["reason"])
        self.assertEqual(self.status()["status"], "active")

    def test_pause_and_resume(self):
        self.tw.add_decision(self.client, 1)
        code, out, _ = self.cli("pause", "--scenario", "SC-003", "--decision", "1")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["file"], "agents/sales/tests/SC-003-extra.md")
        sc = self.status()
        self.assertEqual((sc["status"], sc["waived_by"], sc["errors"]), ("paused", "0001", []))
        code, out, _ = self.cli("list")
        self.assertEqual([s["status"] for s in out["scenarios"] if s["id"] == "SC-003"], ["paused"])
        code, out, _ = self.cli("pause", "--scenario", "SC-003", "--decision", "0001")
        self.assertEqual(code, 2)  # already paused
        code, out, _ = self.cli("resume", "--scenario", "SC-003")
        self.assertEqual(code, 0, out)
        sc = self.status()
        self.assertEqual((sc["status"], sc["waived_by"], sc["errors"]), ("active", None, []))
        code, out, _ = self.cli("resume", "--scenario", "SC-003")
        self.assertEqual(code, 2)  # not paused

    def test_refusals(self):
        self.tw.add_decision(self.client, 1)
        code, out, _ = self.cli("pause", "--scenario", "SC-404", "--decision", "0001")
        self.assertEqual(code, 2)
        self.assertIn("SC-404", out["reason"])
        self.path.write_text(self.path.read_text(encoding="utf-8").replace("status: active", "status: retired"),
                             encoding="utf-8")
        code, out, _ = self.cli("pause", "--scenario", "SC-003", "--decision", "0001")
        self.assertEqual(code, 2)
        self.assertIn("retired", out["reason"])
        self.path.write_text(self.path.read_text(encoding="utf-8").replace("status: retired", "status: active"),
                             encoding="utf-8")
        # An exam that has begun and not ended: planning again would change what it is judging.
        state = self.client.jobs_dir / "20261209-001-other" / "raw" / "exam-state.json"
        state.parent.mkdir(parents=True)
        state.write_text(json.dumps({"begun_at": "2026-12-09T10:00:00Z", "ended_at": None, "void": False}),
                         encoding="utf-8")
        code, out, _ = self.cli("pause", "--scenario", "SC-003", "--decision", "0001")
        self.assertEqual(code, 2)
        self.assertIn("20261209-001-other", out["reason"])
        self.assertEqual(self.status()["status"], "active")
        state.write_text(json.dumps({"begun_at": "2026-12-09T10:00:00Z", "ended_at": "2026-12-09T10:30:00Z"}),
                         encoding="utf-8")
        code, out, _ = self.cli("pause", "--scenario", "SC-003", "--decision", "0001")
        self.assertEqual(code, 0, out)

    def test_paused_without_a_decision_is_an_error(self):
        sc = scenarios.parse_text(scenario(status="paused"), "SC-001-x.md")
        self.assertTrue(any("waived_by" in e["message"] for e in sc["errors"]))
        sc = scenarios.parse_text(scenario(status="paused", extra='waived_by: "0001"\n'), "SC-001-x.md")
        self.assertEqual(sc["errors"], [])

    def test_a_paused_base_scenario_counts_as_waived(self):
        base = ["handoff-on-request"]
        for name in ("SC-001-handoff-on-request.md", "SC-002-admits-unknown.md"):
            path = self.client.agent_dir("sales") / "tests" / name
            path.write_text(path.read_text(encoding="utf-8").replace("status: draft", "status: active"), encoding="utf-8")
        self.tw.add_decision(self.client, 1)
        code, out, _ = self.cli("pause", "--scenario", "SC-001", "--decision", "0001")
        self.assertEqual(code, 0, out)
        from agentfactory.agents import load_agent

        result = scenarios.check_agent(self.client.dir, "sales", load_agent(self.client.dir, "sales"), base)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual(result["base_missing"], [])


if __name__ == "__main__":
    unittest.main()
