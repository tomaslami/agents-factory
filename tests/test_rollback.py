"""Rollback (SPEC 9.2, 9.5): plan default and explicit, refusals, files restored."""

from __future__ import annotations

import unittest

import support
import support_deliver as sd
from agentfactory import releases, rollback
from agentfactory.errors import Refused
from agentfactory.util import read_json, read_text


class RollbackCase(sd.DeliverCase):
    def three_releases(self):
        self.write_prompt_files()
        self.r1 = self.release({"main": sd.make_export(version="ver-001", active="ver-001",
                                                       prompt="You are the first demo assistant.")})
        self.release({"main": sd.make_export(version="ver-002", active="ver-002", variant=1)}, kind="held")
        self.r3 = self.release({"main": sd.make_export(version="ver-003", active="ver-003", variant=2,
                                                       prompt="You are the third demo assistant.")})
        self.job = self.make_job("rollback", title="Return to an earlier release", stage="understand")


class PlanTest(RollbackCase):
    def test_default_is_the_publishing_release_before_the_last(self):
        self.three_releases()
        data = rollback.plan(self.store, self.job["id"])
        self.assertEqual((data["release"], data["from_release"]), (1, 3))
        main = data["workflows"]["main"]
        self.assertEqual(main["workflow_id"], sd.WF)
        self.assertEqual(main["version_id"], "ver-001")
        self.assertEqual(main["sha256"], releases.load_snapshot(self.agent_dir, 1, "main")["sha256"])
        self.assertEqual(main["snapshot"], "snapshots/r001/main.json")
        self.assertEqual(data["agent_json"], "snapshots/r001/agent.json")
        self.assertTrue(data["at"].endswith("Z"))
        self.assertEqual(read_json(self.job_dir(self.job) / "rollback.json"), data)

    def test_explicit_release(self):
        self.three_releases()
        data = rollback.plan(self.store, self.job["id"], release=2)
        self.assertEqual(data["release"], 2)
        self.assertEqual(data["workflows"]["main"]["version_id"], "ver-002")

    def test_refused_for_another_job_type(self):
        self.three_releases()
        other = self.make_job("bugfix", title="Not a rollback", stage="understand")
        with self.assertRaises(Refused):
            rollback.plan(self.store, other["id"])

    def test_refused_without_an_earlier_release(self):
        job = self.make_job("rollback", title="Nothing to return to", stage="understand")
        with self.assertRaises(Refused) as cm:
            rollback.plan(self.store, job["id"])
        self.assertIn("never published", cm.exception.message)
        self.release({"main": sd.make_export(version="ver-001", active="ver-001")})
        with self.assertRaises(Refused) as cm:
            rollback.plan(self.store, job["id"])
        self.assertIn("no publishing release before", cm.exception.message)

    def test_refused_for_a_release_that_is_not_earlier_or_missing(self):
        self.three_releases()
        for n in (3, 9):
            with self.assertRaises(Refused):
                rollback.plan(self.store, self.job["id"], release=n)

    def test_refused_without_a_snapshot(self):
        self.three_releases()
        support.shutil.rmtree(self.agent_dir / "snapshots" / "r001")
        with self.assertRaises(Refused) as cm:
            rollback.plan(self.store, self.job["id"])
        self.assertIn("snapshot", cm.exception.message)
        self.assertFalse((self.job_dir(self.job) / "rollback.json").exists())

    def test_cli(self):
        self.three_releases()
        code, out, _ = support.run_main(["rollback", "plan", "--job", self.job["id"], "--release", "1"],
                                        self.client.dir)
        self.assertEqual(code, 0, out)
        self.assertEqual(out["release"], 1)
        code, out, _ = support.run_main(["rollback", "plan", "--job", self.job["id"], "--release", "3"],
                                        self.client.dir)
        self.assertEqual(code, 2)


class FilesTest(RollbackCase):
    def test_files_restored_keeping_status_and_published_versions(self):
        self.three_releases()
        old_agent = releases.snapshot_agent(self.agent_dir, 1)
        self.set_agent(status="live", adopted=True, channels=["whatsapp"])
        self.set_published("main", "ver-003")
        rollback.plan(self.store, self.job["id"])
        result = rollback.files(self.store, self.job["id"])
        agent = self.agent()
        self.assertEqual(agent["channels"], old_agent["channels"])
        self.assertEqual((agent["status"], agent["adopted"]), ("live", True))
        self.assertEqual(agent["workflows"][0]["published_version"], "ver-003")
        self.assertEqual(read_text(self.agent_dir / "prompts" / "system.md"), "You are the first demo assistant.\n")
        written = [w["file"] for w in result["prompts"]["main"]["written"]]
        self.assertEqual(written, ["prompts/system.md"])
        self.assertEqual(len(result["prompts"]["main"]["unchanged"]), 2)
        self.assertIn("scenario files", result["not_rolled_back"])

    def test_files_needs_a_plan(self):
        self.three_releases()
        with self.assertRaises(Refused) as cm:
            rollback.files(self.store, self.job["id"])
        self.assertIn("rollback plan", cm.exception.fix)

    def test_cli_files(self):
        self.three_releases()
        rollback.plan(self.store, self.job["id"])
        code, out, _ = support.run_main(["rollback", "files", "--job", self.job["id"]], self.client.dir)
        self.assertEqual(code, 0, out)
        self.assertEqual(out["release"], 1)


if __name__ == "__main__":
    unittest.main()
