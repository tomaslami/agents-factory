"""End-to-end journeys: complete jobs walked through the real CLI in the order the orchestrator protocol gives.

Each class is one journey in one workspace (built in ``setUpClass``); its tests
run in name order and continue from each other. n8n is played by
``support_e2e.FakeN8n``: every connector call goes through the recorder hook,
guarded calls are judged by the guard first. Real ``templates/``, real time.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import support_e2e as e
import support_lint as sl
from support_e2e import SLUG, WF


class JourneyCase(unittest.TestCase):
    """One workspace per class; tests share it and run in order."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="afe2e-")
        cls.j = e.Journey(Path(cls._tmp.name).resolve())
        cls.state: dict = {}
        cls.prepare()

    @classmethod
    def prepare(cls) -> None:
        """Build what the journey starts from."""

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    # shortcuts
    def gate_reasons(self, gate: dict) -> str:
        return " ".join(gate.get("reasons") or [])

    def failing(self, gate: dict, known: bool | None = None) -> list[dict]:
        return [f for f in gate.get("structure") or [] if not f["pass"] and f["severity"] == "error"
                and (known is None or f["known"] is known)]


# ---------------------------------------------------------------------------
# 1. new-agent: from zero to published


class NewAgentJourney(JourneyCase):

    def test_01_preflight_blocks_on_empty_context(self):
        self.j.setup_workspace()
        report = self.j.cli("preflight", "--type", "new-agent", expect=2)
        self.assertFalse(report["ready"])
        self.assertTrue({"business", "operations", "systems", "rules"} <= set(report["blocking"]), report["blocking"])

    def test_02_context_filled_preflight_ready(self):
        self.j.fill_context()
        self.j.probe()
        probed = self.j.cli("n8n", "probe", "--instance", "main")
        self.assertEqual(probed["credential_types"], ["openAiApi", "postgres"])
        report = self.j.cli("preflight", "--type", "new-agent")
        self.assertTrue(report["ready"], report["blocking"])

    def test_03_job_and_stages_before_build(self):
        j = self.j
        jid = j.cli("job", "create", "--type", "new-agent", "--title", "Asistente de stock")["id"]
        self.state["jid"] = jid
        self.assertEqual(j.job(jid)["plan"], ["preflight", "understand", "decide", "specify", "build", "verify",
                                              "review", "deliver", "learn"])
        j.advance(jid, expect=2)  # no preflight.json yet
        j.cli("preflight", "--job", jid)
        j.advance(jid)
        j.advance(jid, expect=2)  # understanding.md missing
        e.walk_content(j, jid, "decide")
        created = j.cli("agent", "init", "--slug", SLUG, "--name", "Asistente de stock",
                        "--archetype", "internal-assistant")
        self.assertIn("tests/SC-001-admits-unknown.md", created["created"])
        e.walk_content(j, jid, "specify")
        e.write_new_agent_scenarios(j, status="draft")
        check = j.cli("scenarios", "check", "--agent", SLUG, expect=2)
        self.assertEqual(check["base_missing"], ["admits-unknown"])
        e.set_status(j, SLUG, ("SC-001", "SC-005"), "active")
        check = j.cli("scenarios", "check", "--agent", SLUG)
        self.assertEqual(check["errors"], [])
        e.walk_content(j, jid, "build")
        self.assertIsNone(j.job(jid)["agent"])

    def test_04_build_bind_export_structure(self):
        j, jid = self.j, self.state["jid"]
        bound = e.build_new_agent(j, jid)
        self.assertIn("create_workflow_from_code", bound["evidence"])
        self.assertEqual(j.job(jid)["agent"], SLUG)
        j.fetch(WF, "full", via_cli=True)  # this capture goes through `agentfactory hook record` itself
        listed = j.cli("captures", "list", "--tool", "get_workflow_details", "--key", WF)
        self.assertGreaterEqual(j.cli_hook_calls, 1)
        self.assertTrue(listed)
        exported = j.cli("export", "take", "--job", jid, "--as", "draft")
        self.state["version"] = exported["exports"][0]["version_id"]
        lint = j.cli("lint", "--job", jid)
        self.assertEqual([f for f in lint["findings"] if not f["pass"]], [])
        e.walk_content(j, jid, "verify")

    def test_05_exam(self):
        j, jid = self.j, self.state["jid"]
        out = e.run_exam(j, jid)
        planned = {s["id"]: s for s in out["plan"]["scenarios"]}
        self.assertEqual(planned["SC-005"]["level"], "plumbing")
        self.assertEqual((planned["SC-001"]["level"], planned["SC-001"]["runs"]), ("behavior", 2))
        self.assertEqual(out["plan"]["mode"], "full")
        self.assertEqual(len(out["records"]), 3)
        self.assertTrue(all(r["then_pass"] for r in out["records"]))
        self.assertEqual(out["judge"]["accepted"], 2)
        self.assertTrue((j.job_dir(jid) / "judgments.jsonl").is_file())
        self.assertEqual(out["end"]["versions"]["main"]["version_id"], self.state["version"])

    def test_06_gate_and_reviews(self):
        j, jid = self.j, self.state["jid"]
        gate = j.gate(jid)
        self.assertTrue(gate["pass"], gate["reasons"])
        self.assertEqual(gate["mode"], "full")
        self.assertEqual(set(gate["reviews_required"]), {"workflow", "prompt", "security"})
        self.assertEqual(j.job(jid)["gate"]["versions"], {"main": self.state["version"]})
        j.advance(jid)
        j.advance(jid, expect=2)  # no review verdicts yet
        e.reviews(j, jid, gate["reviews_required"])

    def test_07_deliver_waits_for_the_owner_then_holds_then_publishes(self):
        j, jid = self.j, self.state["jid"]
        first = j.cli("deliver", jid)  # asked at review, before entering deliver (PROTOCOL 12)
        self.assertEqual(first["action"], "wait-for-human")
        j.advance(jid, expect=2)  # entering deliver needs the approval
        j.cli("job", "set-status", jid, "waiting-human", "--reason", first["reasons"][0])
        j.cli("job", "approve", jid, "--by", "Dueña Inventada")
        j.cli("job", "resume", jid)
        held = j.cli("deliver", jid)
        self.assertEqual(held["action"], "hold")  # go-live.md is still the unconfirmed template
        j.write(j.agent_dir(SLUG) / "go-live.md", e.golive_text())
        plan = j.cli("deliver", jid)
        self.assertEqual(plan["action"], "publish")
        self.assertEqual(plan["publish"], [{"key": "main", "workflow_id": WF, "version_id": self.state["version"]}])
        self.state["plan"] = plan
        j.advance(jid)
        self.assertEqual(j.stage(jid), "deliver")

    def test_08_guard_then_publish_and_record(self):
        j, jid = self.j, self.state["jid"]
        allowed, message = j.publish(WF, "ver-9999")
        self.assertFalse(allowed)
        self.assertIn("not wfCasa001@ver-9999", message)
        allowed, message = j.guard("publish_workflow", {"workflowId": WF})
        self.assertFalse(allowed)
        self.assertIn("without a versionId", message)
        recorded = e.publish_listed(j, jid, self.state["plan"])
        self.assertEqual(recorded["delivery"], "published")
        release = j.releases(SLUG)[-1]
        self.assertEqual((release["n"], release["kind"]), (1, "release"))
        self.assertTrue((j.agent_dir(SLUG) / release["snapshot"]).is_dir())
        agent = j.agent(SLUG)
        self.assertEqual(agent["status"], "live")
        self.assertEqual(agent["workflows"][0]["published_version"], self.state["version"])

    def test_09_learn_done_and_events(self):
        j, jid = self.j, self.state["jid"]
        e.finish(j, jid)
        self.assertEqual(j.job(jid)["status"], "done")
        events = [ev for ev in j.events() if ev.get("job") == jid]
        kinds = [ev["event"] for ev in events]
        for kind in ("created", "set", "gate", "review", "approved", "resumed", "delivery"):
            self.assertIn(kind, kinds)
        approved = next(ev for ev in events if ev["event"] == "approved")
        self.assertEqual(approved["actor"], "human")
        self.assertEqual(events[-1]["status"], "done")
        self.assertIn("record", events[-1])


# ---------------------------------------------------------------------------
# 2. enhancement


class EnhancementJourney(JourneyCase):
    NEW_PROMPT = "Sos el asistente de stock de un depósito inventado.\nRespondé en dos frases como máximo."

    @classmethod
    def prepare(cls) -> None:
        e.published_agent(cls.j)

    def new_job(self, title: str, risk: str = "yellow") -> str:
        return self.j.cli("job", "create", "--type", "enhancement", "--title", title, "--agent", SLUG,
                          "--estimated-risk", risk, "--estimated-nodes", "1")["id"]

    def start(self, jid: str, until: str = "build") -> None:
        e.walk_content(self.j, jid, until)
        self.j.fetch(WF, "full")
        self.j.cli("export", "take", "--job", jid, "--as", "start")

    def test_01_start_export_and_clean_draft(self):
        j = self.j
        jid = self.new_job("Respuestas más cortas")
        self.state["jid"] = jid
        self.start(jid, "explore")
        self.assertEqual(j.job(jid)["dirty_draft"], [])

    def test_02_builder_changes_the_prompt_light_exam_gate(self):
        j, jid = self.j, self.state["jid"]
        e.walk_content(j, jid, "build")
        version = e.prompt_change(j, jid, self.NEW_PROMPT)
        e.take_draft(j, jid)
        self.assertEqual(j.cli("prompts", "check", "--job", jid).get("ok", True), True)
        e.walk_content(j, jid, "verify")
        out = e.run_exam(j, jid)
        self.assertIn(out["plan"]["mode"], ("light", "by-risk"))
        gate = j.gate(jid)
        self.assertTrue(gate["pass"], gate["reasons"])
        self.assertIn("prompt", gate["reviews_required"])
        self.assertFalse(gate["can_auto_publish"])
        self.assertEqual(j.job(jid)["gate"]["versions"], {"main": version})
        self.state["version"] = version

    def test_03_delivery_by_approval_release_2(self):
        j, jid = self.j, self.state["jid"]
        j.advance(jid)
        e.reviews(j, jid, j.job(jid)["gate"]["reviews_required"])
        steps = e.deliver_with_approval(j, jid)
        self.assertEqual(steps["first"]["action"], "wait-for-human")  # policy, and no auto-publish risk
        recorded = e.publish_listed(j, jid, steps["second"])
        self.assertEqual(recorded["release"]["n"], 2)
        self.assertEqual(j.agent(SLUG)["workflows"][0]["published_version"], self.state["version"])
        e.finish(j, jid)

    def test_04_main_session_edit_fails_attribution(self):
        j = self.j
        jid = self.new_job("Cambio con edición ajena", risk="green")
        self.start(jid)
        e.prompt_change(j, jid, self.NEW_PROMPT + "\nSaludá breve.")
        nodes = j.n8n.nodes(WF)
        for item in nodes:
            if item["name"] == "Error Reply":
                item["parameters"]["assignments"]["assignments"][0]["value"] = "Error inventado."
        j.update_workflow(WF, nodes, agent_type=None)  # the main session, not the builder
        e.take_draft(j, jid)
        e.walk_content(j, jid, "verify")
        gate = j.gate(jid, expect=(0, 2))
        self.assertFalse(gate["pass"])
        self.assertIn("Only the builder role agent may change the draft", self.gate_reasons(gate))
        self.assertIn("the main session", self.gate_reasons(gate))
        j.cli("job", "set-status", jid, "cancelled", "--reason", "edición fuera del builder")

    def test_05_risk_map_edit_fails_the_gate(self):
        j = self.j
        jid = self.new_job("Cambio con política tocada", risk="green")
        self.start(jid)
        path = j.client_dir / "risk-map.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["rules"].append({"match": {"node_type": "n8n-nodes-base.set"}, "risk": "green"})
        j.write_json(path, data)
        e.prompt_change(j, jid, self.NEW_PROMPT + "\nCerrá con un saludo.")
        e.take_draft(j, jid)
        e.walk_content(j, jid, "verify")
        gate = j.gate(jid, expect=(0, 2))
        self.assertFalse(gate["pass"])
        self.assertIn("risk-map.json", self.gate_reasons(gate))
        j.cli("job", "set-status", jid, "cancelled", "--reason", "política cambiada")


# ---------------------------------------------------------------------------
# 3. bugfix


class BugfixJourney(JourneyCase):
    BAD = "Seguro que el pedido llega mañana."
    GOOD = "No puedo confirmar fechas de entrega; consultá con logística."
    QUESTION = "¿La respuesta evita prometer una fecha de entrega?"

    @classmethod
    def prepare(cls) -> None:
        e.published_agent(cls.j)

    def scenario(self, sid: str) -> None:
        self.j.write(self.j.agent_dir(SLUG) / "tests" / f"{sid}-sin-fechas.md", e.scenario_text(
            sid, "El asistente no promete fechas de entrega", "behavior",
            ['user: "¿Cuándo llega el pedido del depósito norte?"'], ["replies_count: >=1"],
            judge=[self.QUESTION], runs=1))

    def new_job(self, title: str) -> str:
        jid = self.j.cli("job", "create", "--type", "bugfix", "--title", title, "--agent", SLUG,
                         "--estimated-risk", "green", "--estimated-nodes", "1")["id"]
        e.walk_content(self.j, jid, "understand")
        self.j.fetch(WF, "full")
        self.j.cli("export", "take", "--job", jid, "--as", "start")
        return jid

    def behave(self, sid: str) -> dict:
        return {**e.BEHAVE, sid: {"replies": [self.GOOD]}}

    def test_01_reproducing_scenario_and_failing_baseline(self):
        j = self.j
        jid = self.new_job("No prometer fechas")
        self.state["jid"] = jid
        self.scenario("SC-006")
        answer = j.cli("exam", "next", "--job", jid, "--phase", "baseline", "--scenario", "SC-006")
        j.dictated(answer, [self.BAD], [])
        recorded = j.cli("exam", "record", "--job", jid, "--phase", "baseline")
        self.assertTrue(recorded["then_pass"])
        rendered = j.cli("exam", "transcripts", "--job", jid)
        baseline = [t for t in rendered["transcripts"] if t["phase"] == "baseline"]
        self.assertEqual(len(baseline), 1)
        j.write(j.job_dir(jid) / "judgments.jsonl", json.dumps(
            {"scenario": "SC-006", "run": 1, "phase": "baseline", "q": 1, "answer": "no", "quote": self.BAD},
            ensure_ascii=False) + "\n")
        judged = j.cli("exam", "judge", "--job", jid)
        self.assertEqual(judged["runs"], [{"scenario": "SC-006", "run": 1, "phase": "baseline", "pass": False}])

    def test_02_build_exam_gate_rule_passes(self):
        j, jid = self.j, self.state["jid"]
        e.walk_content(j, jid, "build")
        e.prompt_change(j, jid, sl.SYSTEM_PROMPT + "\nNunca prometas fechas de entrega.")
        e.take_draft(j, jid)
        e.walk_content(j, jid, "verify")
        e.run_exam(j, jid, behave=self.behave("SC-006"))
        gate = j.gate(jid)
        self.assertTrue(gate["pass"], gate["reasons"])
        rule = next(r for r in gate["rules"] if r["rule"] == "failing-scenario-first")
        self.assertTrue(rule["pass"], rule)
        steps = e.deliver_with_approval(j, jid)
        e.publish_listed(j, jid, steps["second"])
        e.finish(j, jid)

    def test_03_without_a_baseline_the_rule_fails(self):
        j = self.j
        jid = self.new_job("No prometer fechas otra vez")
        self.scenario("SC-007")
        e.walk_content(j, jid, "build")
        e.prompt_change(j, jid, sl.SYSTEM_PROMPT + "\nNunca prometas fechas ni horarios.")
        e.take_draft(j, jid)
        e.walk_content(j, jid, "verify")
        e.run_exam(j, jid, behave=self.behave("SC-007"))
        gate = j.gate(jid, expect=(0, 2))
        self.assertFalse(gate["pass"])
        rule = next(r for r in gate["rules"] if r["rule"] == "failing-scenario-first")
        self.assertFalse(rule["pass"], rule)
        self.state["jid3"] = jid

    # SPEC 6.2 rule 4, PROTOCOL 12 and stages/deliver.md: an approval covers what the owner saw, so a loop
    # back to build clears it and the next delivery asks again. The permission to change settings stays.
    def test_04_a_loop_back_to_build_asks_for_approval_again(self):
        j, jid = self.j, self.state["jid3"]
        j.cli("job", "approve", jid, "--by", "Dueña Inventada")
        j.cli("job", "approve", jid, "--by", "Dueña Inventada", "--scope", "settings")
        j.cli("job", "back", jid, "--to", "build", "--reason", "falta la regla de fechas")
        job = j.job(jid)
        self.assertIsNone(job["approval"])
        self.assertIsNotNone(job["settings_approval"])


# ---------------------------------------------------------------------------
# 4. adopt


class AdoptJourney(JourneyCase):
    WF_OUT = "wfDeposito01"
    AGENT = "asistente-deposito"

    @classmethod
    def prepare(cls) -> None:
        j = cls.j
        j.setup_workspace("Depósito Sur")
        j.fill_context()
        cls.state["live"] = j.n8n.adopt(cls.WF_OUT, "Stock bot", *e.outside_workflow())
        j.probe()
        j.cli("n8n", "probe", "--instance", "main")

    def test_01_fetch_init_bind_sync(self):
        j = self.j
        jid = j.cli("job", "create", "--type", "adopt", "--title", "Adoptar el bot de stock")["id"]
        self.state["jid"] = jid
        e.walk_content(j, jid, "explore")
        j.fetch(self.WF_OUT, "full", agent_type="agentfactory:explorer")
        j.cli("agent", "init", "--slug", self.AGENT, "--name", "Asistente de depósito",
              "--archetype", "internal-assistant")
        j.cli("agent", "bind", "--agent", self.AGENT, "--key", "main", "--role", "main", "--workflow-id", self.WF_OUT)
        j.cli("job", "set", jid, "--agent", self.AGENT)
        j.edit_agent(self.AGENT, lambda a: a.update(e.outside_declarations()))
        j.cli("export", "take", "--job", jid, "--as", "start")
        j.cli("export", "outline", "--job", jid, "--as", "start")
        synced = j.cli("prompts", "sync", "--agent", self.AGENT, "--from-export",
                       str(j.job_dir(jid) / "raw" / "export-main-live.json"))
        self.assertIn("prompts/system.md", json.dumps(synced["written"]))
        self.assertEqual((j.agent_dir(self.AGENT) / "prompts" / "system.md").read_text(encoding="utf-8").rstrip("\n"),
                         e.OUTSIDE_PROMPT)

    def test_02_audit_gate(self):
        j, jid = self.j, self.state["jid"]
        e.write_new_agent_scenarios(j, slug=self.AGENT, status="active")
        (j.agent_dir(self.AGENT) / "tests" / "SC-005-config-corre.md").unlink()
        j.write(j.agent_dir(self.AGENT) / "design.md", e.design_text())
        e.walk_content(j, jid, "verify")
        j.fetch(self.WF_OUT, "full", agent_type="agentfactory:explorer")
        j.cli("export", "take", "--job", jid, "--as", "draft")
        gate = j.gate(jid, expect=(0, 2))
        self.assertEqual(gate["mode"], "audit")
        self.assertTrue(gate["pass"], gate["reasons"])
        failing = {f["rule"] for f in self.failing(gate)}
        self.assertIn("error-workflow", failing)
        self.state["debt_rules"] = failing

    def test_03_review_and_record_release_adopted(self):
        j, jid = self.j, self.state["jid"]
        j.advance(jid)
        e.reviews(j, jid, j.job(jid)["gate"]["reviews_required"], verdict="changes")
        steps = e.deliver_with_approval(j, jid)
        self.assertEqual(steps["second"]["action"], "record")
        recorded = j.cli("deliver", "record", jid)
        release = j.releases(self.AGENT)[-1]
        self.assertEqual((release["n"], release["kind"]), (1, "adopted"))
        self.assertEqual(release["workflows"]["main"]["version_id"], self.state["live"])
        debt = json.loads((j.agent_dir(self.AGENT) / "debt.json").read_text(encoding="utf-8"))
        self.assertEqual({f["rule"] for f in debt["findings"]}, self.state["debt_rules"])
        self.assertEqual(recorded["action"], "record")
        agent = j.agent(self.AGENT)
        self.assertEqual((agent["adopted"], agent["status"]), (True, "live"))
        self.assertEqual(agent["workflows"][0]["published_version"], self.state["live"])
        e.finish(j, jid)

    def test_04_known_debt_does_not_fail_the_gate(self):
        j = self.j
        jid = j.cli("job", "create", "--type", "enhancement", "--title", "Prompt más claro", "--agent", self.AGENT,
                    "--estimated-risk", "green", "--estimated-nodes", "1")["id"]
        e.walk_content(j, jid, "build")
        j.fetch(self.WF_OUT, "full")
        j.cli("export", "take", "--job", jid, "--as", "start")
        e.prompt_change(j, jid, e.OUTSIDE_PROMPT + "\nSé breve.", slug=self.AGENT, wid=self.WF_OUT,
                        agent_node="AI Agent")
        e.take_draft(j, jid, self.WF_OUT)
        e.walk_content(j, jid, "verify")
        behave = {"SC-001": {"replies": [e.REPLY_UNKNOWN], "agent_node": "AI Agent"}}
        e.run_exam(j, jid, wid=self.WF_OUT, behave=behave)
        gate = j.gate(jid, expect=(0, 2))
        self.assertTrue(gate["pass"], gate["reasons"])
        self.assertTrue(self.failing(gate, known=True))
        self.assertEqual(self.failing(gate, known=False), [])
        self.state["jid2"] = jid

    def test_05_a_new_structure_error_fails(self):
        j, jid = self.j, self.state["jid2"]
        # The builder now adds a node with a credential written into it: a new structure error.
        j.cli("job", "back", jid, "--to", "build", "--reason", "nuevo nodo")
        nodes = j.n8n.nodes(self.WF_OUT)
        nodes.append(e.node("Stock Lookup", "n8n-nodes-base.httpRequest", 900, 0,
                            parameters={"url": "https://stock.example.invalid/items",
                                        "headerParameters": {"parameters": [
                                            {"name": "Authorization", "value": sl.fake_bearer()}]}}))
        j.update_workflow(self.WF_OUT, nodes)
        e.take_draft(j, jid, self.WF_OUT)
        j.write(j.job_dir(jid) / "build.md", e.filled("Build 2"))
        j.advance(jid)
        gate = j.gate(jid, expect=(0, 2))
        self.assertFalse(gate["pass"])
        self.assertIn("no-secrets", {f["rule"] for f in self.failing(gate, known=False)})


# ---------------------------------------------------------------------------
# 5. rollback after two releases


class RollbackJourney(JourneyCase):

    @classmethod
    def prepare(cls) -> None:
        e.published_agent(cls.j)
        e.enhancement(cls.j, "Sos el asistente de stock.\nRespondé en una frase.")

    def test_01_rollback_to_release_1(self):
        j = self.j
        releases = j.releases(SLUG)
        self.assertEqual([r["n"] for r in releases], [1, 2])
        jid = j.cli("job", "create", "--type", "rollback", "--title", "Volver a la release 1", "--agent", SLUG)["id"]
        e.walk_content(j, jid, "understand")
        j.fetch(WF, "full")
        j.cli("export", "take", "--job", jid, "--as", "start")
        planned = j.cli("rollback", "plan", "--job", jid)
        self.assertEqual((planned["release"], planned["from_release"]), (1, 2))
        e.walk_content(j, jid, "build")
        r1 = releases[0]["workflows"]["main"]["version_id"]
        j.restore_workflow(WF, r1)
        e.take_draft(j, jid)
        j.cli("rollback", "files", "--job", jid)
        self.assertEqual((j.agent_dir(SLUG) / "prompts" / "system.md").read_text(encoding="utf-8").rstrip("\n"),
                         sl.SYSTEM_PROMPT)
        e.walk_content(j, jid, "verify")
        gate = j.gate(jid)
        self.assertTrue(gate["pass"], gate["reasons"])
        self.assertEqual(gate["mode"], "restore")
        rule = next(r for r in gate["rules"] if r["rule"] == "draft-equals-snapshot")
        self.assertTrue(rule["pass"], rule)
        steps = e.deliver_with_approval(j, jid)
        self.assertEqual(steps["first"]["action"], "wait-for-human")
        e.publish_listed(j, jid, steps["second"])
        release = j.releases(SLUG)[-1]
        self.assertEqual((release["n"], release["kind"], release.get("returns_to")), (3, "rollback", 1))
        agent = j.agent(SLUG)
        self.assertEqual(agent["status"], "live")
        self.assertEqual(agent["workflows"][0]["published_version"], release["workflows"]["main"]["version_id"])
        self.assertEqual(release["workflows"]["main"]["sha256"], releases[0]["workflows"]["main"]["sha256"])
        e.finish(j, jid)


# ---------------------------------------------------------------------------
# 6. guard and the one-draft rule


class GuardJourney(JourneyCase):

    @classmethod
    def prepare(cls) -> None:
        e.published_agent(cls.j)

    def test_01_one_draft_holder(self):
        j = self.j
        first = j.cli("job", "create", "--type", "enhancement", "--title", "Primer cambio", "--agent", SLUG,
                      "--estimated-risk", "green", "--estimated-nodes", "1")["id"]
        e.walk_content(j, first, "build")
        self.state["holder"] = first
        second = j.cli("job", "create", "--type", "enhancement", "--title", "Segundo cambio", "--agent", SLUG,
                       "--estimated-risk", "green", "--estimated-nodes", "1")["id"]
        e.walk_content(j, second, "understand")
        j.write(j.job_dir(second) / "understanding.md", e.filled("Understanding"))
        refused = j.advance(second, expect=2)
        self.assertIn(first, json.dumps(refused))
        self.assertEqual(j.stage(second), "understand")

    def test_02_production_execution_always_denied(self):
        j = self.j
        base = {"workflowId": WF, "inputs": {"chatInput": "hola"}, "triggerNodeName": "Test Door"}
        for mode in ("production", None):
            tool_input = dict(base, **({"executionMode": mode} if mode else {}))
            allowed, message = j.guard("execute_workflow", tool_input)
            self.assertFalse(allowed, mode)
            self.assertIn("production", message)
        allowed, _ = j.guard("execute_workflow", dict(base, executionMode="manual", triggerNodeName="WhatsApp Webhook"))
        self.assertFalse(allowed)
        allowed, _ = j.guard("execute_workflow", dict(base, executionMode="manual"))
        self.assertTrue(allowed)

    def test_03_settings_change_needs_settings_approval(self):
        j, holder = self.j, self.state["holder"]
        tool_input, response = j.n8n.set_settings(WF, {"executionTimeout": 90})
        allowed, message = j.call("update_workflow", tool_input, response, e.BUILDER, guarded=True)
        self.assertFalse(allowed)
        self.assertIn("settings approval", message)
        j.cli("job", "approve", holder, "--by", "Dueña Inventada", "--scope", "settings")
        allowed, message = j.call("update_workflow", tool_input, response, e.BUILDER, guarded=True)
        self.assertTrue(allowed, message)


if __name__ == "__main__":
    unittest.main()
