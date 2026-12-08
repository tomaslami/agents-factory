"""Risk classification: every line of the red, yellow and green rows of SPEC 8.3, risk-map rules, assess_job."""

from __future__ import annotations

import unittest

import support
import support_export as sx
from agentfactory import agents, diff, risk
from agentfactory.util import atomic_write_json, atomic_write_text, read_json


def demo_agent(**overrides):
    agent = {"schema_version": 1, "slug": "sales", "name": "Sales", "archetype": "customer-chat",
             "customer_facing": True, "channels": [], "status": "live", "adopted": False,
             "workflows": [{"key": "main", "role": "main", "id": sx.WF, "published_version": "ver-001",
                            "published_at": "2026-12-01T00:00:00Z"}], "credentials_required": []}
    agent = sx.declarations(agent)
    agent.update(overrides)
    return agent


def assessed(fn=None, settings=None, risk_map=None, agent=None):
    base = sx.make_export(version="ver-001")
    nodes, conns = sx.mutated(fn or (lambda n, c: None))
    draft = sx.make_export(version="ver-002", nodes=nodes, conns=conns, settings=settings)
    changes = diff.compare_exports(base, draft, "main")
    return risk.assess(changes, agent or demo_agent(), {"main": draft}, risk_map, {"main": base})


class NewWorkflowSettingsTest(unittest.TestCase):
    def test_settings_of_a_never_released_workflow_are_yellow(self):
        draft = sx.make_export(version="ver-001", settings={"errorWorkflow": "wf_0009", "executionOrder": "v1"})
        changes = diff.compare_exports(None, draft, "main")
        out = risk.assess(changes, demo_agent(), {"main": draft}, None, {})
        found = [c for c in out if c["kind"] == "workflow-settings"]
        self.assertEqual([c["risk"] for c in found], ["yellow"])


def pick(items, kind, node=None):
    found = [c for c in items if c["kind"] == kind and (node is None or c["node"] == node)]
    assert len(found) == 1, (kind, node, [(c["kind"], c["node"]) for c in items])
    return found[0]["risk"], found[0]["reason"]


def file_change(kind, **detail):
    return diff.change(None, kind, None, f"agents/sales/{kind}", **detail)


def classify(*changes, agent=None):
    return [(c["risk"], c["reason"]) for c in risk.assess(list(changes), agent or demo_agent(), {}, None)]


def param(name, key, value):
    return lambda nodes, conns: sx.find(nodes, name)["parameters"].__setitem__(key, value)


class HelperTests(unittest.TestCase):
    def test_rank_and_max(self):
        self.assertEqual(risk.RANK, {"green": 0, "yellow": 1, "red": 2})
        self.assertEqual(risk.max_risk("green", "red"), "red")
        self.assertEqual(risk.max_risk("yellow", "green"), "yellow")
        self.assertEqual(risk.max_risk(None, "green"), "green")
        self.assertEqual(risk.max_risk("yellow", None), "yellow")
        self.assertIsNone(risk.max_risk(None, None))


class RedTests(unittest.TestCase):
    def test_credential_added_removed_swapped(self):
        def fn(nodes, conns):
            sx.find(nodes, "Model")["credentials"]["openAiApi"]["id"] = "cred-0009"
            sx.find(nodes, "Send reply").pop("credentials")
            sx.find(nodes, "Format")["credentials"] = {"postgres": {"id": "cred-0003", "name": "Demo db"}}
        items = assessed(fn)
        for name in ("Model", "Send reply", "Format"):
            self.assertEqual(pick(items, "node-credentials", name)[0], "red", name)

    def test_credentialed_node_added(self):
        def fn(nodes, conns):
            nodes.append(sx.node("PG: Orders", "n8n-nodes-base.postgres", "n90", (1800, 0), {"query": "select 1"},
                                 credentials={"postgres": {"id": "cred-0004", "name": "Demo"}}))
            conns["Format"] = {"main": [[{"node": "PG: Orders", "type": "main", "index": 0}]]}
        self.assertEqual(pick(assessed(fn), "node-added", "PG: Orders"),
                         ("red", "A credentialed node was added"))

    def test_declared_entry_nodes(self):
        items = assessed(param("Verify signature", "jsCode", "return [];"))
        self.assertEqual(pick(items, "node-parameters", "Verify signature"),
                         ("red", "Changes the declared entry.verify node"))
        items = assessed(param("Config: Tenant", "value", "tenant-other"))
        self.assertEqual(pick(items, "node-parameters", "Config: Tenant")[0], "red")
        dedup = demo_agent()
        dedup["entry"]["dedup"] = {"workflow": "main", "node": "Format"}
        self.assertEqual(pick(assessed(param("Format", "mode", "x"), agent=dedup), "node-parameters")[0], "red")

        def bypass(nodes, conns):
            conns["Webhook"]["main"][0][0]["node"] = "Config: Tenant"
        items = assessed(bypass)
        self.assertEqual(pick(items, "connection-removed", "Webhook")[0], "red")
        self.assertEqual(pick(items, "connection-added", "Webhook")[0], "red")
        self.assertEqual(pick(assessed(lambda n, c: sx.find(n, "Verify signature").__setitem__("name", "Check")),
                              "node-renamed")[0], "red")

    def test_entry_declarations(self):
        for area in ("entry.verify", "entry.dedup", "entry.tenant"):
            self.assertEqual(classify(file_change("agent-declaration", area=area))[0][0], "red", area)

    def test_live_entry_nodes(self):
        self.assertEqual(pick(assessed(param("Webhook", "path", "other")), "node-parameters", "Webhook"),
                         ("red", "Live entry node with changed parameters"))

        def add_trigger(nodes, conns):
            nodes.append(sx.node("Every hour", "n8n-nodes-base.scheduleTrigger", "n91", (0, 600)))
            conns["Every hour"] = {"main": [[{"node": "Agent", "type": "main", "index": 0}]]}
        self.assertEqual(pick(assessed(add_trigger), "node-added", "Every hour"), ("red", "Live entry node added"))

        def remove_webhook(nodes, conns):
            nodes.remove(sx.find(nodes, "Webhook"))
            conns.pop("Webhook")
        self.assertEqual(pick(assessed(remove_webhook), "node-removed", "Webhook"), ("red", "Live entry node removed"))
        # Sub-nodes have no incoming main connection either, but they are not entries.
        self.assertEqual(pick(assessed(param("Model", "model", "other")), "node-parameters")[0], "yellow")

    def test_test_door(self):
        expectations = {"Test Door": "trigger", "Is test?": "gate", "Capture": "capture node",
                        "Send reply": "live-only node"}
        for name, role in expectations.items():
            items = assessed(param(name, "extra", "x"))
            self.assertEqual(pick(items, "node-parameters", name), ("red", f"Changes the test door ({role})"), name)

        def rewire_gate(nodes, conns):
            conns["Is test?"]["main"][0][0]["node"] = "Send reply"
        self.assertEqual(pick(assessed(rewire_gate), "connection-added", "Is test?")[0], "red")
        self.assertEqual(classify(file_change("agent-declaration", area="test_door"))[0][0], "red")

    def test_external_or_irreversible_tool(self):
        items = assessed(param("create_order", "url", "https://shop.invalid/v2"))
        self.assertEqual(pick(items, "node-parameters", "create_order"),
                         ("red", "Tool create_order with effect external changed"))
        agent = demo_agent()
        agent["ai"]["tools"].append({"name": "refund_order", "workflow": "main", "node": "refund_order",
                                     "effect": "irreversible", "file": "prompts/tools/refund_order.md",
                                     "parameter": "/toolDescription", "approval": None})

        def add_tool(nodes, conns):
            nodes.append(sx.node("refund_order", "@n8n/n8n-nodes-langchain.toolCode", "n92", (1100, 200)))
            conns["refund_order"] = {"ai_tool": [[{"node": "Agent", "type": "ai_tool", "index": 0}]]}
        self.assertEqual(pick(assessed(add_tool, agent=agent), "node-added", "refund_order")[0], "red")

    def test_tool_effect_or_approval_declaration(self):
        cases = [
            ({"area": "ai.tools", "tool": "search_catalog", "action": "changed", "effect": "write",
              "fields": ["effect"]}, "red"),
            ({"area": "ai.tools", "tool": "search_catalog", "action": "changed", "effect": "read",
              "fields": ["approval"]}, "red"),
            ({"area": "ai.tools", "tool": "pay", "action": "added", "effect": "irreversible", "fields": []}, "red"),
            ({"area": "ai.tools", "tool": "lookup", "action": "added", "effect": "read", "fields": []}, "yellow"),
            ({"area": "ai.tools", "tool": "lookup", "action": "changed", "effect": "read", "fields": ["file"]},
             "yellow"),
        ]
        for detail, expected in cases:
            self.assertEqual(classify(file_change("agent-declaration", **detail))[0][0], expected, detail)

    def test_data_file(self):
        self.assertEqual(classify(file_change("data-file", change="changed"))[0],
                         ("red", "Data schema or migration file"))

    def test_red_workflow_settings(self):
        for key in risk.RED_SETTINGS:
            settings = sx.base_settings()
            settings[key] = "changed"
            self.assertEqual(pick(assessed(settings=settings), "workflow-settings")[0], "red", key)

    def test_first_publication_change(self):
        items = risk.assess([], demo_agent(), {}, None, first_publication=True)
        self.assertEqual([(c["kind"], c["risk"]) for c in items], [("first-publication", "red")])


class YellowTests(unittest.TestCase):
    def test_prompt_and_tool_files(self):
        self.assertEqual(classify(file_change("prompt-file"), file_change("tool-file")),
                         [("yellow", "Prompt file"), ("yellow", "Tool description file")])

    def test_declared_prompt_and_tool_parameters(self):
        def fn(nodes, conns):
            sx.find(nodes, "Agent")["parameters"]["options"]["systemMessage"] = "Changed."
        self.assertEqual(pick(assessed(fn), "node-parameters", "Agent")[0], "yellow")
        agent = demo_agent()
        agent["ai"]["agent_nodes"] = []  # only the declared prompt makes it yellow now
        self.assertEqual(pick(assessed(fn, agent=agent), "node-parameters", "Agent"),
                         ("yellow", "Declared prompt from prompts/system.md"))
        items = assessed(param("search_catalog", "toolDescription", "Searches the catalog, better."))
        self.assertEqual(pick(items, "node-parameters", "search_catalog")[0], "yellow")

    def test_tool_added_that_is_not_red(self):
        agent = demo_agent()
        agent["ai"]["tools"].append({"name": "track_parcel", "workflow": "main", "node": "track_parcel",
                                     "effect": "read", "file": "prompts/tools/track_parcel.md",
                                     "parameter": "/toolDescription", "approval": None})

        def fn(nodes, conns):
            nodes.append(sx.node("track_parcel", "@n8n/n8n-nodes-langchain.toolCode", "n93", (1200, 200)))
            conns["track_parcel"] = {"ai_tool": [[{"node": "Agent", "type": "ai_tool", "index": 0}]]}
        self.assertEqual(pick(assessed(fn, agent=agent), "node-added", "track_parcel"),
                         ("yellow", "Tool track_parcel added"))

    def test_ai_nodes_and_controls(self):
        self.assertEqual(pick(assessed(param("Model", "model", "other")), "node-parameters", "Model"),
                         ("yellow", "Declared model node"))

        def fn(nodes, conns):
            sx.find(nodes, "Agent")["parameters"]["options"]["maxIterations"] = 9
        self.assertEqual(pick(assessed(fn), "node-parameters", "Agent")[0], "yellow")
        for area in ("ai.model_nodes", "ai.agent_nodes", "ai.memory_node", "ai.controls"):
            self.assertEqual(classify(file_change("agent-declaration", area=area))[0][0], "yellow", area)

    def test_routing_node(self):
        self.assertEqual(pick(assessed(param("Has order?", "conditions", {"value": 2})), "node-parameters"),
                         ("yellow", "Parameters of a routing node (more than one main output)"))

    def test_node_without_green_rule(self):
        self.assertEqual(pick(assessed(param("Format", "mode", "x")), "node-parameters"),
                         ("yellow", "Parameters of a node no green rule covers"))

    def test_nodes_and_connections_added_or_removed(self):
        def fn(nodes, conns):
            nodes.append(sx.node("Log", id_="n94", position=(1800, -100)))
            conns["Format"] = {"main": [[{"node": "Log", "type": "main", "index": 0}]]}
            nodes.remove(sx.find(nodes, "Config: Hours"))
            conns.pop("Config: Hours")
            conns["Config: Tenant"]["main"][0][0]["node"] = "Agent"
        items = assessed(fn)
        self.assertEqual(pick(items, "node-added", "Log"), ("yellow", "Node added"))
        self.assertEqual(pick(items, "node-removed", "Config: Hours"), ("yellow", "Node removed"))
        self.assertEqual(pick(items, "connection-added", "Format"), ("yellow", "Connection added"))
        self.assertEqual(pick(items, "connection-removed", "Config: Hours"), ("yellow", "Connection removed"))

    def test_other_settings_node_settings_type_version(self):
        settings = sx.base_settings()
        settings["executionTimeout"] = 300
        self.assertEqual(pick(assessed(settings=settings), "workflow-settings")[0], "yellow")

        def fn(nodes, conns):
            sx.find(nodes, "Format")["retryOnFail"] = True
            sx.find(nodes, "Format")["typeVersion"] = 3
        items = assessed(fn)
        self.assertEqual(pick(items, "node-settings")[0], "yellow")
        self.assertEqual(pick(items, "node-type-version")[0], "yellow")

    def test_weakened_scenarios(self):
        for how in ("removed", "retired", "weakened"):
            self.assertEqual(classify(file_change("scenario-file", change=how, fixture=False))[0],
                             ("yellow", f"Scenario {how}"), how)
        self.assertEqual(classify(file_change("scenario-file", change="changed", fixture=True))[0][0], "yellow")


class GreenTests(unittest.TestCase):
    def test_moved_renamed_notes(self):
        def fn(nodes, conns):
            sx.find(nodes, "Format")["position"] = [0, 900]
            sx.find(nodes, "Capture")["notes"] = "A note."
            sx.find(nodes, "Overview")["parameters"]["content"] = "## Entry\nNew text."
            sx.find(nodes, "Config: Hours")["name"] = "Config: Opening hours"
            conns["Config: Tenant"]["main"][0][0]["node"] = "Config: Opening hours"
            conns["Config: Opening hours"] = conns.pop("Config: Hours")
        items = assessed(fn)
        self.assertEqual({c["risk"] for c in items}, {"green"})
        self.assertEqual(sorted(c["kind"] for c in items), ["node-moved", "node-renamed", "notes", "notes"])

    def test_green_rule_of_the_risk_map(self):
        rules = {"schema_version": 1, "rules": [
            {"risk": "green", "nodes": ["Config: Hours", "Has order?", "Verify *"], "reason": "Owner edits it"},
            {"risk": "red", "nodes": ["Format"], "reason": "Formats commitments"}]}
        self.assertEqual(pick(assessed(param("Config: Hours", "hours", "8-20"), risk_map=rules), "node-parameters"),
                         ("green", "risk-map.json: Owner edits it"))
        # A green rule lowers a yellow row (routing) ...
        self.assertEqual(pick(assessed(param("Has order?", "x", 1), risk_map=rules), "node-parameters")[0], "green")
        # ... never a red one ...
        self.assertEqual(pick(assessed(param("Verify signature", "x", 1), risk_map=rules), "node-parameters")[0],
                         "red")
        # ... and a rule can raise a node.
        self.assertEqual(pick(assessed(param("Format", "mode", "x"), risk_map=rules), "node-parameters"),
                         ("red", "risk-map.json: Formats commitments"))
        # Rules apply to parameter changes only.
        self.assertEqual(pick(assessed(lambda n, c: sx.find(n, "Config: Hours").__setitem__("retryOnFail", True),
                                       risk_map=rules), "node-settings")[0], "yellow")

    def test_green_files(self):
        got = classify(file_change("scenario-file", change="added", fixture=False),
                       file_change("scenario-file", change="changed", fixture=False),
                       file_change("scenario-file", change="added", fixture=True),
                       file_change("design-file"), file_change("rule-file"), file_change("decision-file"),
                       file_change("labels-file"), file_change("agent-declaration", area="name"),
                       file_change("agent-declaration", area=None))
        self.assertEqual({r for r, _ in got}, {"green"})

    def test_policy_files_are_not_a_risk(self):
        items = risk.assess([diff.change(None, "policy-file", None, "project.json", change="changed")],
                            demo_agent(), {}, None)
        self.assertIsNone(items[0]["risk"])
        self.assertTrue(items[0]["policy"])


class AssessJobTests(sx.ExportCase):
    published = True
    customer_facing = True
    risk_rules = None

    def prepare(self):
        data = agents.load_agent(self.client.dir, "sales")
        data["customer_facing"] = self.customer_facing
        if self.published:
            data["status"] = "live"
            data["workflows"][0]["published_version"] = "ver-001"
        agents.save_agent(self.client.dir, "sales", data)
        if self.risk_rules is not None:
            atomic_write_json(self.client.dir / "risk-map.json", {"schema_version": 1, "rules": self.risk_rules})

    def draft(self, fn=None):
        base = sx.make_export(version="ver-001", active="ver-001")
        self.release(base)
        nodes, conns = sx.mutated(fn or (lambda n, c: None))
        self.write_draft(sx.make_export(version="ver-002", active="ver-001", nodes=nodes, conns=conns))

    def test_no_change_is_green(self):
        self.draft()
        result = risk.assess_job(self.store, self.job["id"])
        self.assertEqual((result["risk"], result["changes"], result["weight_required"]), ("green", [], "fast"))
        self.assertEqual(result["counts"], {"nodes_changed": 0, "files_changed": 0})
        self.assertEqual(result["policy_files_changed"], [])
        self.assertFalse(result["first_publication"])

    def test_yellow_job_and_weight(self):
        self.draft(param("Format", "mode", "x"))
        result = risk.assess_job(self.store, self.job)
        self.assertEqual((result["risk"], result["weight_required"]), ("yellow", "standard"))
        self.assertEqual(result["changes"][0]["reason"], "Parameters of a node no green rule covers")

    def test_red_job_needs_full_weight(self):
        self.draft(param("Webhook", "path", "other"))
        result = risk.assess_job(self.store, self.job)
        self.assertEqual((result["risk"], result["weight_required"]), ("red", "full"))

    def test_policy_file_listed(self):
        self.draft()
        project = read_json(self.client.dir / "project.json")
        project["size"] = "large"
        atomic_write_json(self.client.dir / "project.json", project)
        atomic_write_text(self.agent_dir / "design.md", "# Design\n\nChanged.\n")
        result = risk.assess_job(self.store, self.job)
        self.assertEqual(result["policy_files_changed"], ["project.json"])
        self.assertEqual(result["risk"], "green")

    def test_cli(self):
        self.draft(param("Format", "mode", "x"))
        code, out, err = support.run_main(["risk", "--job", self.job["id"]], self.tw.root)
        self.assertEqual(code, 0, out)
        self.assertEqual(out["risk"], "yellow")
        self.assertFalse((self.job_dir / "gate.json").exists())


class GreenRuleFromFileTests(AssessJobTests):
    risk_rules = [{"risk": "green", "nodes": ["Config: *"], "reason": "Approved content the owner edits"}]

    def test_green_rule_from_risk_map_file(self):
        self.draft(param("Config: Hours", "hours", "8-20"))
        result = risk.assess_job(self.store, self.job)
        self.assertEqual((result["risk"], result["weight_required"]), ("green", "fast"))
        self.assertEqual(result["changes"][0]["reason"], "risk-map.json: Approved content the owner edits")

    def test_yellow_job_and_weight(self):
        self.draft(param("Format", "mode", "x"))
        self.assertEqual(risk.assess_job(self.store, self.job)["risk"], "yellow")


class FirstPublicationTests(AssessJobTests):
    published = False

    def test_never_published_customer_facing(self):
        self.draft()
        result = risk.assess_job(self.store, self.job)
        self.assertTrue(result["first_publication"])
        self.assertEqual((result["risk"], result["weight_required"]), ("red", "full"))
        self.assertEqual(result["changes"][-1]["kind"], "first-publication")

    test_no_change_is_green = None
    test_yellow_job_and_weight = None
    test_policy_file_listed = None
    test_cli = None


class InternalAgentTests(FirstPublicationTests):
    customer_facing = False

    def test_never_published_customer_facing(self):
        self.draft()
        result = risk.assess_job(self.store, self.job)
        self.assertFalse(result["first_publication"])
        self.assertEqual(result["risk"], "green")
