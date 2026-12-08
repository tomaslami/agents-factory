"""The workflow graph: connections by kind and output, entries, reachability, gate outputs, dominance."""

from __future__ import annotations

import unittest

import support  # noqa: F401  (puts lib/ on sys.path)
import support_lint as sl
from agentfactory.graph import Graph


class GraphTests(unittest.TestCase):
    def setUp(self):
        self.export = sl.good_export()
        self.g = Graph.from_export(self.export)

    def test_nodes_by_name(self):
        self.assertIn("Sales Agent", self.g)
        self.assertEqual(self.g.node("Sales Agent")["type"], "@n8n/n8n-nodes-langchain.agent")
        self.assertIsNone(self.g.node("Nobody"))
        self.assertEqual(len(self.g.names()), len(self.export["nodes"]))
        self.assertTrue(self.g.is_sticky("Overview"))
        self.assertFalse(self.g.is_sticky("Sales Agent"))

    def test_connections_by_kind_and_output(self):
        self.assertEqual(self.g.outgoing("Is Test?"), ["Test: Capture Outbound", "Meta: Send Text"])
        self.assertEqual(self.g.outgoing("Is Test?", output=1), ["Meta: Send Text"])
        self.assertEqual(self.g.outgoing("Is Test?", output=5), [])
        self.assertEqual(self.g.incoming("Config: Client"), ["Already Processed?", "Test: Prepare Input"])
        self.assertEqual(self.g.incoming("Sales Agent", "ai_tool"), ["find_products"])
        self.assertEqual(self.g.outgoing("Chat Memory", "ai_memory"), ["Sales Agent"])
        self.assertEqual(self.g.attached("Sales Agent", "ai_languageModel"), ["Chat Model"])
        self.assertEqual(self.g.attached("Sales Agent", "ai_memory"), ["Chat Memory"])
        self.assertEqual(self.g.incoming("Sales Agent", "main"), ["Config: Client"])

    def test_main_output_count_keeps_trailing_empty_outputs(self):
        self.assertEqual(self.g.main_output_count("Already Processed?"), 2)
        self.assertEqual(self.g.main_outputs("Already Processed?"), [["Config: Client"], []])
        self.assertEqual(self.g.main_output_count("Sales Agent"), 2)
        self.assertEqual(self.g.main_output_count("Meta: Send Text"), 0)

    def test_entries_exclude_stickies_sub_nodes_and_disabled(self):
        self.assertEqual(self.g.entries(), ["WhatsApp Webhook", "Test Door"])
        self.assertEqual(self.g.entries(exclude=["Test Door"]), ["WhatsApp Webhook"])
        sl.node(self.export, "WhatsApp Webhook")["disabled"] = True
        self.assertEqual(Graph.from_export(self.export).entries(), ["Test Door"])
        self.assertTrue(Graph.from_export(self.export).is_disabled("WhatsApp Webhook"))

    def test_reachable_follows_main_only(self):
        reach = self.g.reachable("WhatsApp Webhook")
        self.assertIn("Meta: Send Text", reach)
        self.assertIn("WhatsApp Webhook", reach)
        self.assertNotIn("Chat Model", reach)
        self.assertNotIn("Test Door", reach)

    def test_reachable_with_blocked_nodes(self):
        self.assertNotIn("Sales Agent", self.g.reachable("WhatsApp Webhook", blocked=["Verify Signature"]))
        self.assertEqual(self.g.reachable("WhatsApp Webhook", blocked=["WhatsApp Webhook"]), set())
        self.assertEqual(self.g.reachable("Nobody"), set())

    def test_gate_output_reachability(self):
        reach = self.g.reachable("Test Door", allowed_outputs={"Is Test?": 0})
        self.assertIn("Test: Capture Outbound", reach)
        self.assertNotIn("Meta: Send Text", reach)
        reach = self.g.reachable("Test Door", allowed_outputs={"Is Test?": 1})
        self.assertNotIn("Test: Capture Outbound", reach)
        self.assertIn("Meta: Send Text", reach)

    def test_gate_output_with_a_bypass_leaks(self):
        sl.connect(self.export, "Error Reply", "Meta: Send Text")
        g = Graph.from_export(self.export)
        self.assertIn("Meta: Send Text", g.reachable("Test Door", allowed_outputs={"Is Test?": 0}))

    def test_dominance(self):
        self.assertTrue(self.g.dominates("Verify Signature", "Sales Agent", "WhatsApp Webhook"))
        self.assertTrue(self.g.dominates("Config: Client", "Sales Agent", "Test Door"))
        self.assertFalse(self.g.dominates("Verify Signature", "Sales Agent", "Test Door"))
        sl.connect(self.export, "WhatsApp Webhook", "Already Processed?")
        g = Graph.from_export(self.export)
        self.assertFalse(g.dominates("Verify Signature", "Sales Agent", "WhatsApp Webhook"))
        self.assertTrue(g.dominates("Already Processed?", "Sales Agent", "WhatsApp Webhook"))

    def test_dominance_of_unreachable_and_self(self):
        self.assertTrue(self.g.dominates("Verify Signature", "Chat Model", "WhatsApp Webhook"))
        self.assertTrue(self.g.dominates("Sales Agent", "Sales Agent", "WhatsApp Webhook"))
        self.assertTrue(self.g.dominates("WhatsApp Webhook", "Sales Agent", "WhatsApp Webhook"))

    def test_edges_and_malformed_input(self):
        edges = self.g.edges("main")
        self.assertIn(("Is Test?", 1, "Meta: Send Text", 0), edges)
        self.assertEqual(len(edges), 11)
        g = Graph.from_export({"nodes": [{"name": "A"}, "junk", {"name": "B"}],
                               "connections": {"A": {"main": [[{"node": "B"}, "junk"]]}, "B": "junk"}})
        self.assertEqual(g.outgoing("A"), ["B"])
        self.assertEqual(Graph.from_export({}).names(), [])


if __name__ == "__main__":
    unittest.main()
