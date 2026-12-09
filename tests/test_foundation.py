"""Frontmatter parser, Markdown helpers, globs, scan, locks, queue and weight."""

from __future__ import annotations

import datetime as _dt
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

import support  # noqa: F401  (sets sys.path)
from agentfactory import frontmatter, globs, lock, markdown, queue, scan, weight
from agentfactory.errors import Refused
from agentfactory.util import CONNECTORS, iso, parse_iso, slugify


class SlugTests(unittest.TestCase):
    def test_a_cut_slug_does_not_end_on_a_connecting_word(self):
        self.assertEqual(slugify("Revisar las pruebas de regresion del agente de ventas"),
                         "revisar-las-pruebas-de-regresion")
        self.assertEqual(slugify("Ajustar la respuesta del asistente cuando el cliente pregunta por el precio"),
                         "ajustar-la-respuesta-del-asistente")
        self.assertEqual(slugify("Change the welcome message of the assistant when the owner is away"),
                         "change-the-welcome-message")
        for text in ("Revisar las pruebas de regresion del agente de ventas",
                     "Ajustar la respuesta del asistente cuando el cliente pregunta por el precio"):
            self.assertNotIn(slugify(text).rsplit("-", 1)[-1], CONNECTORS)

    def test_a_short_slug_and_odd_input_are_left_alone(self):
        self.assertEqual(slugify("Cambiar el saludo de"), "cambiar-el-saludo-de")  # not cut: it is the owner's title
        self.assertEqual(slugify("de la"), "de-la")
        self.assertEqual(slugify("¡¡!!", fallback="job"), "job")
        self.assertEqual(slugify("Ñandú y más"), "nandu-y-mas")
        self.assertLessEqual(len(slugify("x" * 100)), 40)


class TimeTests(unittest.TestCase):
    """SPEC 3: every time the engine writes is UTC with milliseconds."""

    def test_iso_always_has_milliseconds(self):
        utc = _dt.timezone.utc
        self.assertEqual(iso(_dt.datetime(2026, 12, 7, 14, 3, 11, tzinfo=utc)), "2026-12-07T14:03:11.000Z")
        self.assertEqual(iso(_dt.datetime(2026, 12, 7, 14, 3, 11, 482999, tzinfo=utc)), "2026-12-07T14:03:11.482Z")
        self.assertEqual(iso(_dt.datetime(2026, 12, 7, 14, 3, 11, 5000)), "2026-12-07T14:03:11.005Z")
        minus3 = _dt.timezone(_dt.timedelta(hours=-3))
        self.assertEqual(iso(_dt.datetime(2026, 12, 7, 11, 3, 11, 482000, tzinfo=minus3)), "2026-12-07T14:03:11.482Z")

    def test_parse_reads_both_precisions_and_keeps_order(self):
        early, late = parse_iso("2026-12-07T14:03:11.200Z"), parse_iso("2026-12-07T14:03:11.800Z")
        self.assertLess(early, late)
        self.assertEqual(parse_iso("2026-12-07T14:03:11Z"), parse_iso("2026-12-07T14:03:11.000Z"))
        self.assertEqual(iso(parse_iso(iso(late))), "2026-12-07T14:03:11.800Z")
        self.assertIsNone(parse_iso("not a time"))


class FrontmatterTests(unittest.TestCase):
    def test_scalars_lists_and_body(self):
        meta, body = frontmatter.parse(
            "---\nid: SC-001\ntitle: \"Quoted: text\"\nrules: [BR-001, BR-002]\nruns: 3\nflag: true\n"
            "nothing: null\nday: 2026-12-08\nquoted_id: \"0007\"\nbare_id: 0007\n---\n## Body\ntext\n")
        self.assertEqual(meta["id"], "SC-001")
        self.assertEqual(meta["title"], "Quoted: text")
        self.assertEqual(meta["rules"], ["BR-001", "BR-002"])
        self.assertEqual(meta["runs"], 3)
        self.assertIs(meta["flag"], True)
        self.assertIsNone(meta["nothing"])
        self.assertEqual(meta["quoted_id"], "0007")
        self.assertEqual(meta["bare_id"], 7)
        self.assertTrue(body.startswith("## Body"))

    def test_block_list_and_empty_list(self):
        meta, _ = frontmatter.parse('---\nunknown: [Pricing, "Hours, weekends"]\nempty: []\n---\n')
        self.assertEqual(meta["unknown"], ["Pricing", "Hours, weekends"])
        self.assertEqual(meta["empty"], [])
        with self.assertRaises(frontmatter.FrontmatterError) as ctx:  # nested values are outside the subset
            frontmatter.parse("---\nunknown:\n  - Pricing\n---\n")
        self.assertEqual(ctx.exception.line, 3)

    def test_no_frontmatter(self):
        meta, body = frontmatter.parse("# Title\n")
        self.assertIsNone(meta)
        self.assertEqual(body, "# Title\n")

    def test_errors_carry_line(self):
        with self.assertRaises(frontmatter.FrontmatterError) as ctx:
            frontmatter.parse("---\nid: SC-001\nthis is not a key\n---\n")
        self.assertEqual(ctx.exception.line, 3)
        with self.assertRaises(frontmatter.FrontmatterError):
            frontmatter.parse("---\nid: SC-001\n")  # never closed
        with self.assertRaises(frontmatter.FrontmatterError):
            frontmatter.parse("---\nid: a\nid: b\n---\n")  # duplicate key

    def test_update_keeps_other_lines(self):
        text = "---\ntype: voice\nstatus: draft\nlast_reviewed: 2026-01-01\n---\n## Persona\nx\n"
        out = frontmatter.update(text, {"last_reviewed": _dt.date(2026, 12, 8), "status": "confirmed"})
        meta, body = frontmatter.parse(out)
        self.assertEqual(meta["last_reviewed"], _dt.date(2026, 12, 8))
        self.assertEqual(meta["status"], "confirmed")
        self.assertEqual(meta["type"], "voice")
        self.assertEqual(body, "## Persona\nx\n")

    def test_crlf(self):
        meta, body = frontmatter.parse("---\r\nid: X\r\n---\r\nbody\r\n")
        self.assertEqual(meta["id"], "X")


class MarkdownTests(unittest.TestCase):
    def test_comments_are_guidance(self):
        body = "## A\n<!-- guidance -->\n_TODO_\n\n## B\n<!-- multi\nline -->\nReal text\n"
        found = markdown.sections(body)
        self.assertFalse(markdown.meaningful(found["A"]))
        self.assertTrue(markdown.meaningful(found["B"]))

    def test_strip_comments_keeps_line_numbers(self):
        text = "a\n<!-- x\ny -->\nb\n"
        self.assertEqual(markdown.strip_comments(text).count("\n"), text.count("\n"))

    def test_unchecked_items_ignore_comments(self):
        body = "<!-- - [ ] not an item -->\n- [ ] one\n- [x] two\n- [ ] three\n"
        self.assertEqual(markdown.unchecked_count(body), 2)


class GlobTests(unittest.TestCase):
    def test_star_matches_slashes(self):
        self.assertTrue(globs.match("agents/sales/go-live.md", "agents/*/go-live.md"))
        self.assertTrue(globs.match("Main Webhook node", "*Webhook*"))
        self.assertFalse(globs.match("context/voice.md", "context/business.md"))
        self.assertTrue(globs.match_any("context/operations.md", ["context/business.md", "context/operations.md"]))


class ScanTests(unittest.TestCase):
    def test_secrets_are_found_without_value(self):
        secret = "sk-" + "a1B2" * 8
        findings = scan.scan_text(f"model key: {secret}\n")
        self.assertEqual([f["pattern"] for f in findings], ["provider-key"])
        self.assertNotIn(secret, json.dumps(findings))
        self.assertEqual(findings[0]["line"], 1)

    def test_private_key_jwt_bearer_and_key_names(self):
        jwt = "eyJ" + "a" * 10 + ".eyJ" + "b" * 10 + "." + "c" * 10
        text = ("-----BEGIN RSA PRIVATE KEY-----\n" + "Authorization: Bearer " + "Z" * 30 + "\n" + jwt + "\n"
                + 'api_token = "' + "f" * 40 + '"\n')
        kinds = {f["pattern"] for f in scan.scan_text(text)}
        self.assertTrue({"private-key", "bearer-token", "jwt", "secret-under-key"} <= kinds)

    def test_personal_data(self):
        findings = scan.scan_text("Write to someone@mail-demo.com.ar or call +1 555 123 4567\n")
        self.assertEqual({f["pattern"] for f in findings}, {"email-address", "phone-number"})
        self.assertEqual(scan.scan_text("someone@mail-demo.com.ar", personal=False), [])

    def test_scan_value(self):
        self.assertEqual(scan.scan_value("apiKey", "short"), [])
        self.assertIn("secret-under-key", scan.scan_value("password", "x" * 40))

    def test_scan_client_skips_raw_and_allows_personal(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = Path(tmp) / "demo"
            (client / "context").mkdir(parents=True)
            (client / "jobs" / "j1" / "raw").mkdir(parents=True)
            (client / "context" / "business.md").write_text("owner@mail-demo.com.ar\n", encoding="utf-8")
            (client / "context" / "voice.md").write_text("owner@mail-demo.com.ar\n", encoding="utf-8")
            (client / "jobs" / "j1" / "raw" / "dump.json").write_text("sk-" + "x" * 30, encoding="utf-8")
            result = scan.scan_client(client)
            self.assertTrue(result["clean"])
            self.assertEqual([p["file"] for p in result["personal"]], ["context/voice.md"])
            (client / "notes.md").write_text("-----BEGIN PRIVATE KEY-----\n", encoding="utf-8")
            result = scan.scan_client(client)
            self.assertFalse(result["clean"])
            self.assertEqual(result["secrets"][0]["file"], "notes.md")


class LockTests(unittest.TestCase):
    def test_exclusive_and_released(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.lock"
            with lock.FileLock(path, label="test lock"):
                with self.assertRaises(lock.LockHeld) as ctx:
                    lock.FileLock(path, label="test lock").acquire()
                self.assertIsInstance(ctx.exception, Refused)
            self.assertFalse(path.exists())

    def test_dead_pid_is_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.lock"
            path.write_text(json.dumps({"pid": 999999991, "token": "t", "started_epoch": time.time()}), encoding="utf-8")
            with lock.FileLock(path) as held:
                self.assertIsNotNone(held.took_over)

    def test_max_age_mode(self):
        holder = {"pid": os.getpid(), "started_epoch": time.time() - 7200}
        self.assertTrue(lock.lock_is_stale(holder, time.time(), stale_pid=False, max_age=lock.EXAM_LOCK_MAX_AGE))
        fresh = {"pid": os.getpid(), "started_epoch": time.time()}
        self.assertFalse(lock.lock_is_stale(fresh, time.time(), stale_pid=False, max_age=lock.EXAM_LOCK_MAX_AGE))
        self.assertFalse(lock.lock_is_stale(fresh, time.time(), stale_pid=True))

    def test_remove_lock_checks_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.lock"
            path.write_text(json.dumps({"pid": 1, "token": "mine"}), encoding="utf-8")
            self.assertFalse(lock.remove_lock(path, token="other"))
            self.assertTrue(lock.remove_lock(path, token="mine"))


class QueueTests(unittest.TestCase):
    TYPES = ["bugfix", "enhancement"]

    def test_add_list_next(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "queue.md"
            queue.add(path, "The agent quotes old prices", "bugfix", self.TYPES)
            queue.add(path, "Answer in a warmer tone", None, self.TYPES)
            listed = queue.list_items(path, self.TYPES)
            self.assertEqual([i["type"] for i in listed["open"]], ["bugfix", None])
            peek = queue.next_item(path, self.TYPES, take=False)
            self.assertEqual(peek["item"]["text"], "The agent quotes old prices")
            taken = queue.next_item(path, self.TYPES, take=True)
            self.assertEqual(taken["item"]["text"], "The agent quotes old prices")
            again = queue.next_item(path, self.TYPES, take=True)
            self.assertEqual(again["item"]["text"], "Answer in a warmer tone")

    def test_parse_ignores_comments_and_unknown_tags(self):
        items = queue.parse("<!-- - [ ] hidden -->\n- [ ] [weird] text\n- [x] [bugfix] done\n", self.TYPES)
        self.assertEqual(items[0]["type"], None)
        self.assertEqual(items[0]["text"], "[weird] text")
        self.assertTrue(items[1]["taken"])


class WeightTests(unittest.TestCase):
    def setUp(self):
        self.flows = support.load_flows()

    def test_min_weight_and_thresholds(self):
        self.assertEqual(weight.compute(self.flows, "bugfix", risk="green", nodes=2, files=1)["weight"], "fast")
        self.assertEqual(weight.compute(self.flows, "bugfix", risk="yellow", nodes=2)["weight"], "standard")
        self.assertEqual(weight.compute(self.flows, "bugfix", risk="red")["weight"], "full")
        self.assertEqual(weight.compute(self.flows, "bugfix", risk="green", nodes=30)["weight"], "full")
        self.assertEqual(weight.compute(self.flows, "new-agent", risk="green", nodes=1)["weight"], "full")
        self.assertEqual(weight.compute(self.flows, "bugfix")["weight"], "standard")  # unknown risk

    def test_heavier(self):
        self.assertEqual(weight.heavier(self.flows, "fast", "full"), "full")
        self.assertLess(weight.rank(self.flows, "fast"), weight.rank(self.flows, "standard"))


if __name__ == "__main__":
    unittest.main()
