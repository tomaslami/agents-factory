"""The structure check (SPEC 8.4): every rule with a passing and a failing fixture, scope gating, run_job, CLI."""

from __future__ import annotations

import support
import support_lint as sl
from agentfactory import lint
from agentfactory.errors import Refused
from agentfactory.util import atomic_write_json, atomic_write_text


class LintCase(support.WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        self.fx = sl.LintFixture(self)

    def lint(self, export=None, extra=None):
        exports = {"main": export if export is not None else sl.good_export()}
        exports.update(extra or {})
        return lint.run_agent(self.fx.client, self.fx.slug, exports, support.TEMPLATES)

    @staticmethod
    def of(findings, rule, workflow="any"):
        return [f for f in findings if f["rule"] == rule and (workflow == "any" or f["workflow"] == workflow)]

    def assert_passes(self, findings, rule):
        items = self.of(findings, rule)
        self.assertTrue(items, f"{rule}: no finding")
        self.assertTrue(all(f["pass"] for f in items), f"{rule}: {[f for f in items if not f['pass']]}")

    def assert_fails(self, findings, rule, severity="error", node="any", workflow="any"):
        failing = [f for f in self.of(findings, rule, workflow) if not f["pass"]]
        self.assertTrue(failing, f"{rule}: expected a failing finding")
        if node != "any":
            self.assertIn(node, [f["node"] for f in failing], f"{rule}: {failing}")
        for f in failing:
            self.assertEqual(f["severity"], severity, f)
            self.assertFalse(f["known"])
            self.assertTrue(f["detail"])
        return failing


# Each case: rule -> (mutate(export, fixture), expected severity, expected failing node).
def _set(path, value):
    def apply(export, fx):
        target = sl.node(export, path[0])
        for part in path[1:-1]:
            target = target[part]
        target[path[-1]] = value
    return apply


def _settings(key, value=None, delete=False):
    def apply(export, fx):
        if delete:
            export["settings"].pop(key, None)
        else:
            export["settings"][key] = value
    return apply


def _schedule(*items, node_type="n8n-nodes-base.scheduleTrigger", **extra):
    """A mutation that adds a schedule trigger with these ``rule.interval`` items (the connector's shape)."""
    def apply(export, fx):
        parameters = {"rule": {"interval": list(items)}} if items else {}
        parameters.update(extra)
        sl.add_node(export, "Every Morning", node_type, -200, 0, parameters=parameters)
        export["settings"].pop("timezone", None)
    return apply


def _daily_at_nine(export, fx):
    _schedule({"field": "days", "daysInterval": 1, "triggerAtHour": 9})(export, fx)


def _secret(export, fx):
    sl.node(export, "Meta: Send Text")["parameters"]["headerValue"] = sl.fake_bearer()


def _leftward(export, fx):
    sl.node(export, "Test: Capture Outbound")["position"] = [100, -100]
    sl.node(export, "Meta: Send Text")["position"] = [100, 100]


def _prompt_file(export, fx):
    atomic_write_text(fx.agent_dir / "prompts" / "system.md", sl.SYSTEM_PROMPT + "\nA line the export lacks.\n")


def _expression_prompt(export, fx):
    sl.node(export, "Sales Agent")["parameters"]["options"]["systemMessage"] = "=" + sl.SYSTEM_PROMPT
    atomic_write_text(fx.agent_dir / "prompts" / "system.md", "=" + sl.SYSTEM_PROMPT + "\n")


def _undeclared_tool(export, fx):
    sl.add_node(export, "lookup_orders", "@n8n/n8n-nodes-langchain.toolCode", 1100, 300,
                parameters={"description": "Invented order lookup that nobody declared in agent.json."})
    sl.connect(export, "lookup_orders", "Sales Agent", "ai_tool")


def _tool_name(export, fx):
    fx.edit_agent(lambda a: a["ai"]["tools"][0].update(name="FindProducts"))


def _irreversible(export, fx):
    fx.edit_agent(lambda a: a["ai"]["tools"][0].update(effect="irreversible", approval=None))


def _unbounded(export, fx):
    sl.node(export, "Sales Agent")["parameters"]["options"]["maxIterations"] = 50


def _no_error_path(export, fx):
    sl.node(export, "Sales Agent").pop("onError")


def _fixed_session(export, fx):
    sl.node(export, "Chat Memory")["parameters"]["sessionKey"] = "shared-session"


def _bypass_verify(export, fx):
    sl.connect(export, "WhatsApp Webhook", "Already Processed?")


def _bypass_dedup(export, fx):
    sl.connect(export, "Verify Signature", "Config: Client")


def _tenant_copy(export, fx):
    sl.node(export, "Meta: Send Text")["parameters"]["tenantHeader"] = sl.TENANT


def _no_protection(export, fx):
    fx.edit_agent(lambda a: a["test_door"].update(protection=""))


def _wrong_gate(export, fx):
    fx.edit_agent(lambda a: a["test_door"]["gates"][0].update(test_output=1))


def _draft_base(export, fx):
    fx.activate_base_scenarios("draft")


CASES = {
    "no-secrets": (_secret, "error", "Meta: Send Text"),
    "error-workflow": (_settings("errorWorkflow", delete=True), "error", None),
    "caller-policy": (_settings("callerPolicy", "any"), "error", None),
    "manual-runs-saved": (_settings("saveManualExecutions", False), "error", None),
    "external-calls-handled": (_set(["Meta: Send Text", "retryOnFail"], False), "error", "Meta: Send Text"),
    "no-default-names": (lambda e, fx: sl.rename_node(e, "Error Reply", "Edit Fields"), "warning", "Edit Fields"),
    "overview-note": (_set(["Overview", "parameters", "content"], "Too short."), "warning", None),
    "sections-documented": (lambda e, fx: sl.remove_node(e, "Section: Intake"), "warning", None),
    "left-to-right": (_leftward, "warning", None),
    "no-disabled-nodes": (_set(["Error Reply", "disabled"], True), "warning", "Error Reply"),
    "execution-timeout": (_settings("executionTimeout", -1), "warning", None),
    "schedule-timezone": (_daily_at_nine, "warning", None),
    "prompts-match-files": (_prompt_file, "error", "Sales Agent"),
    "static-system-prompt": (_expression_prompt, "error", "Sales Agent"),
    "tools-declared": (_undeclared_tool, "error", "lookup_orders"),
    "tools-described": (_tool_name, "error", "find_products"),
    "irreversible-tools-gated": (_irreversible, "error", "find_products"),
    "agent-bounded": (_unbounded, "error", "Sales Agent"),
    "agent-has-error-path": (_no_error_path, "error", "Sales Agent"),
    "memory-declared": (_fixed_session, "warning", "Chat Memory"),
    "webhook-verified": (_bypass_verify, "error", "Verify Signature"),
    "deduplicated": (_bypass_dedup, "error", "Already Processed?"),
    "tenant-single-source": (_tenant_copy, "error", "Config: Client"),
    "test-door-present": (_no_protection, "error", "Test Door"),
    "test-door-isolates": (_wrong_gate, "error", "Test Door"),
    "base-scenarios-present": (_draft_base, "error", None),
}


class EveryRuleTests(LintCase):
    def test_cases_cover_the_registry(self):
        self.assertEqual(list(CASES), list(lint.RULES))

    def test_good_export_passes_every_rule(self):
        findings = self.lint()
        self.assertEqual({f["rule"] for f in findings}, set(lint.RULES))
        self.assertEqual([f for f in findings if not f["pass"]], [])

    def test_each_rule_fails_on_its_mutation(self):
        for rule, (mutate, severity, node) in CASES.items():
            with self.subTest(rule=rule):
                self.tearDown()
                self.setUp()
                export = sl.good_export()
                mutate(export, self.fx)
                findings = self.lint(export)
                self.assert_fails(findings, rule, severity, node)

    def test_findings_are_unique_and_shaped_like_gate_structure(self):
        findings = self.lint()
        keys = [(f["rule"], f["workflow"], f["node"]) for f in findings]
        self.assertEqual(len(keys), len(set(keys)))
        for f in findings:
            self.assertEqual(set(f), {"rule", "workflow", "node", "severity", "pass", "known", "detail"})
        self.assertEqual([f["rule"] for f in findings],
                         sorted((f["rule"] for f in findings), key=list(lint.RULES).index))

    def test_registry_severities_as_written(self):
        self.assertEqual(lint.RULES["external-calls-handled"], {"scope": "all", "severity": "error (cf) / warning"})
        self.assertEqual(lint.RULES["agent-has-error-path"]["severity"], "error (cf) / warning")
        self.assertEqual(lint.RULES["webhook-verified"]["scope"], "hook + cf")
        self.assertEqual(len(lint.RULES), 26)


class ScheduleTimezoneTests(LintCase):
    """``schedule-timezone``: only a trigger that fires at clock times needs the workflow's time zone."""

    def verdict(self, mutate, zone=None):
        export = sl.good_export()
        mutate(export, self.fx)
        if zone:
            export["settings"]["timezone"] = zone
        return [f for f in self.lint(export) if f["rule"] == "schedule-timezone"]

    def assert_needs_zone(self, mutate):
        found = self.verdict(mutate)
        self.assertEqual([(f["pass"], f["severity"], f["node"]) for f in found], [(False, "warning", None)])
        self.assertIn("Every Morning", found[0]["detail"])
        self.assertEqual([f["pass"] for f in self.verdict(mutate, "America/Argentina/Buenos_Aires")], [True])

    def assert_free(self, mutate):
        self.assertEqual([f["pass"] for f in self.verdict(mutate)], [True])

    def test_a_workflow_without_a_schedule_needs_no_zone(self):
        self.assertEqual([f["pass"] for f in self.verdict(lambda e, fx: None)], [True])

    def test_clock_times_need_the_zone(self):
        self.assert_needs_zone(_schedule({"field": "days", "daysInterval": 1, "triggerAtHour": 9}))
        self.assert_needs_zone(_schedule({"field": "weeks", "weeksInterval": 1, "triggerAtDay": [1], "triggerAtHour": 8}))
        self.assert_needs_zone(_schedule({"field": "months", "monthsInterval": 1, "triggerAtDayOfMonth": 1}))
        self.assert_needs_zone(_schedule({"field": "cronExpression", "expression": "0 9 * * 1-5"}))
        self.assert_needs_zone(_schedule({"field": "cronExpression", "expression": "0 30 9 * * 1-5"}))  # with seconds
        self.assert_needs_zone(_schedule({"field": "cronExpression", "expression": "={{ $json.cron }}"}))

    def test_n8n_leaves_defaults_out_of_the_export(self):
        # A trigger set to "every day at midnight" exports with no field at all, or with no parameters at all.
        self.assert_needs_zone(_schedule({"triggerAtHour": 9}))
        self.assert_needs_zone(_schedule({}))
        self.assert_needs_zone(_schedule())

    def test_every_n_seconds_minutes_or_hours_does_not_depend_on_the_zone(self):
        self.assert_free(_schedule({"field": "seconds", "secondsInterval": 30}))
        self.assert_free(_schedule({"field": "minutes", "minutesInterval": 15}))
        self.assert_free(_schedule({"field": "hours", "hoursInterval": 2, "triggerAtMinute": 10}))
        self.assert_free(_schedule({"field": "cronExpression", "expression": "*/15 * * * *"}))
        self.assert_free(_schedule({"field": "cronExpression", "expression": "0 0 * * * *"}))
        self.assert_free(_schedule({"field": "cronExpression", "expression": "0 */2 * * *"}))

    def test_one_clock_time_among_free_ones_is_enough(self):
        self.assert_needs_zone(_schedule({"field": "minutes", "minutesInterval": 15},
                                         {"field": "days", "triggerAtHour": 9}))

    def test_the_older_cron_node(self):
        old = "n8n-nodes-base.cron"
        self.assert_needs_zone(_schedule(node_type=old, triggerTimes={"item": [{"mode": "everyDay", "hour": 9}]}))
        self.assert_needs_zone(_schedule(node_type=old, triggerTimes={"item": [{"hour": 9}]}))  # everyDay is the default
        self.assert_needs_zone(_schedule(node_type=old, triggerTimes={"item": [{"mode": "everyX", "value": 2,
                                                                               "unit": "days"}]}))
        self.assert_needs_zone(_schedule(node_type=old, triggerTimes={"item": [{"mode": "custom",
                                                                               "cronExpression": "0 9 * * *"}]}))
        self.assert_free(_schedule(node_type=old, triggerTimes={"item": [{"mode": "everyX", "value": 10,
                                                                         "unit": "minutes"}]}))
        self.assert_free(_schedule(node_type=old, triggerTimes={"item": [{"mode": "everyHour", "minute": 30}]}))
        self.assert_free(_schedule(node_type=old, triggerTimes={"item": [{"mode": "everyMinute"}]}))

    def test_a_disabled_trigger_or_an_empty_zone(self):
        def disabled(export, fx):
            _daily_at_nine(export, fx)
            sl.node(export, "Every Morning")["disabled"] = True
        self.assert_free(disabled)
        found = self.verdict(_daily_at_nine, zone="   ")
        self.assertEqual([f["pass"] for f in found], [False])


class RuleDetailTests(LintCase):
    def test_secret_detail_never_holds_the_value(self):
        export = sl.good_export()
        _secret(export, self.fx)
        failing = self.assert_fails(self.lint(export), "no-secrets", node="Meta: Send Text")
        self.assertNotIn("FAKE", failing[0]["detail"])
        self.assertIn("/headerValue", failing[0]["detail"])

    def test_error_trigger_satisfies_error_workflow(self):
        export = sl.good_export()
        export["settings"].pop("errorWorkflow")
        sl.add_node(export, "On Failure", "n8n-nodes-base.errorTrigger", 0, 800)
        self.assert_passes(self.lint(export), "error-workflow")

    def test_trailing_number_and_sticky_exemption(self):
        export = sl.good_export()
        sl.rename_node(export, "Error Reply", "Error Reply2")
        sl.rename_node(export, "Section: Intake", "Sticky Note 3")
        failing = self.assert_fails(self.lint(export), "no-default-names", "warning")
        self.assertEqual([f["node"] for f in failing], ["Error Reply2"])

    def test_node_group_documents_a_section(self):
        export = sl.good_export()
        sl.remove_node(export, "Section: Intake")
        export["node_groups"] = [{"id": "group-1", "name": "Intake", "nodes": []}]
        self.assert_passes(self.lint(export), "sections-documented")

    def test_small_workflow_needs_no_sections(self):
        self.fx.add_workflow("errors", "error", "wfDemoErr")
        findings = self.lint(extra={"errors": sl.small_export(settings={"executionTimeout": 60})})
        self.assertTrue(all(f["pass"] for f in self.of(findings, "sections-documented", "errors")))

    def test_one_leftward_connection_of_eleven_is_tolerated(self):
        export = sl.good_export()
        sl.node(export, "Meta: Send Text")["position"] = [100, 100]
        self.assert_passes(self.lint(export), "left-to-right")

    def test_crlf_and_trailing_whitespace_still_match(self):
        atomic_write_text(self.fx.agent_dir / "prompts" / "system.md", sl.SYSTEM_PROMPT + "   \n\n")
        (self.fx.agent_dir / "prompts" / "system.md").write_bytes((sl.SYSTEM_PROMPT.replace("\n", "  \r\n")
                                                                    + "\r\n").encode("utf-8"))
        self.assert_passes(self.lint(), "prompts-match-files")

    def test_dynamic_prompt_needs_an_existing_decision(self):
        self.fx.edit_agent(lambda a: a["ai"]["prompts"][0].update(static=False, decision="0003"))
        self.assert_fails(self.lint(), "static-system-prompt", node="Sales Agent")
        self.fx.tw.add_decision(self.fx.client, 3)
        self.assert_passes(self.lint(), "static-system-prompt")

    def test_declared_tool_not_connected(self):
        export = sl.good_export()
        export["connections"].pop("find_products")
        self.assert_fails(self.lint(export), "tools-declared", node="find_products")

    def test_short_tool_description(self):
        export = sl.good_export()
        sl.node(export, "find_products")["parameters"]["toolDescription"] = "Search products."
        atomic_write_text(self.fx.agent_dir / "prompts" / "tools" / "find_products.md", "Search products.\n")
        failing = self.assert_fails(self.lint(export), "tools-described", node="find_products")
        self.assertIn("characters", failing[0]["detail"])

    def test_irreversible_tool_with_approval_passes(self):
        self.fx.edit_agent(lambda a: a["ai"]["tools"][0].update(
            effect="irreversible", approval={"kind": "human-review", "node": "Owner Approval"}))
        self.assert_passes(self.lint(), "irreversible-tools-gated")
        self.fx.edit_agent(lambda a: a["ai"]["tools"][0].update(approval={"kind": "waived", "decision": "0007"}))
        self.assert_fails(self.lint(), "irreversible-tools-gated", node="find_products")
        self.fx.tw.add_decision(self.fx.client, 7)
        self.assert_passes(self.lint(), "irreversible-tools-gated")

    def test_undeclared_iteration_bound_fails_at_agent_level(self):
        self.fx.edit_agent(lambda a: a["ai"].update(controls={}))
        failing = self.assert_fails(self.lint(), "agent-bounded")
        self.assertEqual((failing[0]["workflow"], failing[0]["node"]), (None, None))

    def test_unconnected_error_output(self):
        export = sl.good_export()
        export["connections"]["Sales Agent"]["main"][1] = []
        self.assert_fails(self.lint(export), "agent-has-error-path", node="Sales Agent")

    def test_native_verification_passes(self):
        self.fx.edit_agent(lambda a: a["entry"].update(verify={"native": True, "reason": "The trigger checks it"}))
        export = sl.good_export()
        _bypass_verify(export, self.fx)
        self.assert_passes(self.lint(export), "webhook-verified")

    def test_undeclared_dedup_fails(self):
        self.fx.edit_agent(lambda a: a["entry"].update(dedup=None))
        self.assert_fails(self.lint(), "deduplicated", workflow="main")

    def test_short_tenant_fails(self):
        export = sl.good_export()
        sl.node(export, "Config: Client")["parameters"]["assignments"]["assignments"][0]["value"] = "abc"
        self.assert_fails(self.lint(export), "tenant-single-source", node="Config: Client")

    def test_door_tenant_equal_to_live_tenant_fails(self):
        self.fx.edit_agent(lambda a: a["test_door"].update(tenant=sl.TENANT))
        failing = self.assert_fails(self.lint(), "test-door-present", node="Test Door")
        self.assertIn("live tenant", failing[0]["detail"])

    def test_missing_capture_node_fails_both_door_rules(self):
        export = sl.good_export()
        sl.remove_node(export, "Test: Capture Outbound")
        findings = self.lint(export)
        self.assert_fails(findings, "test-door-present", node="Test Door")
        self.assert_fails(findings, "test-door-isolates", node="Test Door")

    def test_waived_base_scenario_counts(self):
        path = self.fx.agent_dir / "tests" / "SC-002-admits-unknown.md"
        text = path.read_text(encoding="utf-8").replace("status: active", "status: retired\nwaived_by: \"0004\"")
        atomic_write_text(path, text)
        self.assert_fails(self.lint(), "base-scenarios-present")
        self.fx.tw.add_decision(self.fx.client, 4)
        self.assert_passes(self.lint(), "base-scenarios-present")


class ScopeTests(LintCase):
    AI_RULES = [r for r, v in lint.RULES.items() if v["scope"] == "ai"]
    CF_RULES = [r for r, v in lint.RULES.items() if "cf" in v["scope"]]

    def test_ai_rules_need_declared_agent_nodes(self):
        self.fx.update_agent(ai=None)
        findings = self.lint()
        self.assertEqual([f for f in findings if f["rule"] in self.AI_RULES], [])
        self.fx.update_agent(ai={"agent_nodes": [], "model_nodes": [], "memory_node": None, "prompts": [],
                                 "tools": [], "controls": {}})
        self.assertEqual([f for f in self.lint() if f["rule"] in self.AI_RULES], [])

    def test_cf_rules_need_a_customer_facing_agent(self):
        self.fx.update_agent(customer_facing=False)
        export = sl.good_export()
        sl.node(export, "Meta: Send Text")["retryOnFail"] = False
        sl.node(export, "Sales Agent").pop("onError")
        findings = self.lint(export)
        self.assertEqual([f for f in findings if f["rule"] in self.CF_RULES], [])
        self.assert_fails(findings, "external-calls-handled", "warning", "Meta: Send Text")
        self.assert_fails(findings, "agent-has-error-path", "warning", "Sales Agent")

    def test_hook_rules_need_a_live_webhook_entry(self):
        export = sl.good_export()
        sl.remove_node(export, "WhatsApp Webhook")
        findings = self.lint(export)
        self.assertEqual(self.of(findings, "webhook-verified") + self.of(findings, "deduplicated"), [])
        self.assertTrue(self.of(findings, "test-door-isolates"))  # cf rules still run

    def test_hook_from_webhook_id_on_a_non_webhook_type(self):
        export = sl.good_export()
        sl.node(export, "WhatsApp Webhook")["type"] = "n8n-nodes-base.whatsAppTrigger"
        _bypass_verify(export, self.fx)
        self.assert_fails(self.lint(export), "webhook-verified", node="Verify Signature")

    def test_hook_plus_cf_needs_both(self):
        self.fx.update_agent(customer_facing=False)
        export = sl.good_export()
        _bypass_verify(export, self.fx)
        findings = self.lint(export)
        self.assertEqual(self.of(findings, "webhook-verified"), [])

    def test_utility_workflow_is_exempt(self):
        self.fx.add_workflow("tools", "utility", "wfDemoUtil")
        bad = sl.small_export(key="tools", workflow_id="wfDemoUtil", settings={"callerPolicy": "any"})
        findings = self.lint(extra={"tools": bad})
        self.assertEqual([f for f in findings if f["workflow"] == "tools"], [])
        self.assertEqual(lint.run_workflow(bad, self.fx.agent(), {"client_dir": self.fx.client.dir}), [])

    def test_error_role_is_exempt_from_error_workflow_only(self):
        self.fx.add_workflow("errors", "error", "wfDemoErr")
        export = sl.small_export(settings={"callerPolicy": "any", "executionTimeout": 60})
        findings = self.lint(extra={"errors": export})
        self.assertEqual(self.of(findings, "error-workflow", "errors"), [])
        self.assert_fails(findings, "caller-policy", workflow="errors")
        self.assertTrue(self.of(findings, "no-secrets", "errors"))

    def test_sub_workflow_is_checked(self):
        self.fx.add_workflow("helper", "sub", "wfDemoSub")
        export = sl.small_export(key="helper", workflow_id="wfDemoSub", settings={"executionTimeout": 60})
        export["nodes"] = [n for n in export["nodes"] if n["type"] != "n8n-nodes-base.errorTrigger"]
        export["connections"] = {}
        self.assert_fails(self.lint(extra={"helper": export}), "error-workflow", workflow="helper")

    def test_declaration_on_unchecked_workflow(self):
        self.fx.edit_agent(lambda a: a["ai"]["controls"]["max_iterations"].update(workflow="helper"))
        failing = self.assert_fails(self.lint(), "agent-bounded")
        self.assertIn("not checked", failing[0]["detail"])


class RunJobTests(LintCase):
    def test_missing_export_names_the_command(self):
        job = self.fx.new_job()
        with self.assertRaises(Refused) as ctx:
            lint.run_job(self.fx.store, job)
        self.assertIn(f"agentfactory export take --job {job['id']} --as draft", ctx.exception.fix)
        with self.assertRaises(Refused) as ctx:
            lint.run_job(self.fx.store, job, as_="start")
        self.assertIn("--as start", ctx.exception.fix)

    def test_draft_counts(self):
        job = self.fx.new_job()
        export = sl.good_export()
        export["settings"]["executionTimeout"] = 0
        self.fx.write_export(job, export)
        result = lint.run_job(self.fx.store, job["id"], templates=support.TEMPLATES)
        self.assertEqual((result["errors"], result["warnings"], result["as"]), (0, 1, "draft"))

    def test_live_prefers_live_export_and_falls_back_to_draft(self):
        job = self.fx.new_job()
        self.fx.write_export(job, sl.good_export())
        result = lint.run_job(self.fx.store, job, as_="live", templates=support.TEMPLATES)
        self.assertEqual(result["exports"], {"main": "raw/export-main-draft.json"})
        self.assertEqual(result["errors"], 0)
        live = sl.good_export(as_="live")
        live["settings"]["callerPolicy"] = "any"
        self.fx.write_export(job, live, as_="live")
        result = lint.run_job(self.fx.store, job, as_="live", templates=support.TEMPLATES)
        self.assertEqual(result["exports"], {"main": "raw/export-main-live.json"})
        self.assertEqual(result["errors"], 1)

    def test_cli_exits_zero_and_marks_known_debt(self):
        job = self.fx.new_job()
        export = sl.good_export()
        export["settings"]["callerPolicy"] = "any"
        self.fx.write_export(job, export)
        code, out, _ = support.run_main(["lint", "--job", job["id"]], self.fx.tw.root)
        self.assertEqual(code, 0, out)
        self.assertEqual((out["errors"], out["known"], out["new_errors"]), (1, 0, 1))
        atomic_write_json(self.fx.agent_dir / "debt.json", {"schema_version": 1, "findings": [
            {"rule": "caller-policy", "workflow": "main", "node": None, "since": "2026-12-01", "job": "x"}]})
        code, out, _ = support.run_main(["lint", "--job", job["id"]], self.fx.tw.root)
        self.assertEqual((code, out["known"], out["new_errors"]), (0, 1, 0))

    def test_cli_refuses_without_export(self):
        job = self.fx.new_job()
        code, out, _ = support.run_main(["lint", "--job", job["id"], "--as", "draft"], self.fx.tw.root)
        self.assertEqual(code, 2)
        self.assertIn("export take", out["fix"])
