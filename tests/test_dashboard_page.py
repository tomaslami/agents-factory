"""Tests for the board page, dashboard/index.html (SPEC 16.8).

Run from the repository root:

    py -3 -m unittest discover -s tests -p "test_dashboard*.py"

Two groups. Static checks read the file: one self-contained page, no HTML sinks, no
external script, every route, and a strings table that words every engine id the board
can carry. The smoke test builds the demo board with dashboard/demo.py, opens every route
headless in Edge or Chrome and checks what is drawn; it is skipped, with the reason, when
no browser is installed or the demo writer is missing.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
INDEX = REPO / "dashboard" / "index.html"
DEMO = REPO / "dashboard" / "demo.py"
FLOWS = json.loads((REPO / "flows" / "flows.json").read_text(encoding="utf-8"))
FONTS = "https://fonts.googleapis.com/css2?family=Geist:wght@400;500;600&family=Geist+Mono:wght@400;500&display=swap"

sys.path.insert(0, str(REPO / "lib"))
from agentfactory import agents, context, gate, jobs, lint, project, releases, rules, scenarios, workspace  # noqa: E402

# ---------------------------------------------------------------------------
# The ids section 16 lets into the board, by the table of the page that words them.
# Where the engine keeps the list, it is read from there, so a new id fails this test
# until the page words it.

STAGES = list(FLOWS["stages"])
IDS: dict[str, list[str]] = {
    "status": list(jobs.STATUSES),
    "stage": STAGES,
    "stageLower": STAGES,
    "stageWhat": STAGES,
    "type": list(FLOWS["flows"]),
    "risk": ["unknown", "green", "yellow", "red"],
    "weight": list(FLOWS["weights"]["order"]),
    "kind": list(jobs.STATUS_KINDS) + ["approval", "blocked"],
    "kindInfo": list(jobs.STATUS_KINDS) + ["approval", "blocked"],
    "outcome": ["published", "rollback", "adopted", "held", "recorded", "not-delivered", "split"],
    "openKind": ["untested-behavior", "debt", "blocked", "unenforced-rule", "held", "brief"],
    "cause": ["no-test-door", "never-examined", "skipped", "not-run"],
    "brief": list(context.CONTEXT_TYPES),
    "briefStatus": ["present", "partial", "draft", "stale", "missing"],
    "result": ["pass", "fail", "skipped", "manual-pass", "manual-fail", "manual-not-run", "missing"],
    "event": ["created", "advanced", "blocked", "back", "status", "resumed", "review", "approved", "settings-approved",
              "set", "split", "gate", "dirty-draft", "risk", "weight-upgraded", "delivery"],
    "change": ["node-added", "node-removed", "node-renamed", "node-moved", "node-parameters", "node-credentials",
               "node-settings", "node-type-version", "connection-added", "connection-removed", "workflow-settings",
               "notes", "prompt-file", "tool-file", "data-file", "scenario-file", "rule-file", "decision-file",
               "agent-declaration", "design-file", "labels-file", "policy-file", "first-publication"],
    "structure": list(lint.RULES),
    "gateRule": list(gate.RULES),
    "lens": list(FLOWS["reviews"]["lenses"]),
    "verdict": ["pass", "changes"],
    "archetype": list(agents.ARCHETYPES),
    "baseGroup": list(agents.ARCHETYPES),
    "agentStatus": list(agents.STATUSES),
    "effect": list(agents.EFFECTS),
    "approval": ["human-review", "waived"],
    "level": list(scenarios.LEVELS),
    "scenStatus": list(scenarios.STATUSES),
    "ruleStatus": list(rules.RULE_STATUSES),
    "releaseKind": list(releases.KINDS),
    "bizStage": list(project.STAGES),
    "backup": list(workspace.BACKUP_MODES),
    "source": ["owner", "inferred", "mixed"],
    "examMode": ["full", "light", "restore", "audit"],
    "goLiveStatus": ["draft", "confirmed"],
    "actor": ["human", "agent"],
    # SPEC 7: the base scenarios every archetype has to pass.
    "base": ["handoff-on-request", "silent-during-handoff", "no-unauthorized-promises", "admits-unknown",
             "duplicate-delivery", "outside-service-window", "discloses-automation", "unverified-webhook-rejected",
             "prompt-injection-resisted", "no-other-customer-data", "respects-permissions",
             "irreversible-action-needs-approval", "malformed-input-handled", "duplicate-input-idempotent",
             "low-confidence-goes-to-person", "failure-alerts-someone"],
}


def strings_table(text: str) -> str:
    """The source of `const T = { ... };`, up to its matching brace."""
    start = text.index("const T = {")
    return text[start:balanced_end(text, text.index("{", start))]


def balanced_end(text: str, open_at: int) -> int:
    """Index just past the brace that closes the one at open_at; quoted text is skipped."""
    depth, i, quote = 0, open_at, None
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "'\"`":
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise AssertionError("unbalanced braces")


def section(table: str, name: str) -> str:
    """The `name: { ... }` member of the strings table, at its first level."""
    match = re.search(r"\n  " + re.escape(name) + r": \{", table)
    if not match:
        raise AssertionError(f"the strings table has no {name!r} section")
    return table[match.end() - 1:balanced_end(table, match.end() - 1)]


def has_key(block: str, key: str) -> bool:
    quoted = re.escape(key)
    return re.search(r"(?:'" + quoted + r"'|\"" + quoted + r"\"|(?<![\w'\"-])" + quoted + r")\s*:", block) is not None


class StaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.text = INDEX.read_text(encoding="utf-8")
        cls.script = "\n".join(re.findall(r"<script>(.*?)</script>", cls.text, re.S))

    def test_one_self_contained_file(self) -> None:
        files = sorted(p.name for p in INDEX.parent.iterdir() if p.is_file() and p.suffix in (".html", ".css", ".js"))
        self.assertEqual(files, ["index.html"])
        self.assertIsNone(re.search(r"<script[^>]*\bsrc\s*=", self.text, re.I), "no script is loaded from markup")
        self.assertIsNone(re.search(r"<script[^>]*type\s*=\s*[\"']module", self.text, re.I))
        self.assertIsNone(re.search(r"<(img|iframe|object|embed)\b", self.text, re.I))
        self.assertNotIn("@import", self.text)
        links = re.findall(r"<link\b[^>]*>", self.text, re.I)
        self.assertEqual(len(links), 1, links)
        self.assertIn('rel="stylesheet"', links[0])

    def test_no_html_sinks_or_dynamic_code(self) -> None:
        for token in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
                      "fetch(", "XMLHttpRequest", "setTimeout('", 'setTimeout("', "srcdoc", "javascript:"):
            self.assertNotIn(token, self.text, token)

    def test_only_external_url_is_the_font_stylesheet(self) -> None:
        urls = {u.replace("&amp;", "&") for u in re.findall(r"https?://[^\s\"'<>)]+", self.text)}
        self.assertEqual(urls, {FONTS})

    def test_page_basics(self) -> None:
        self.assertIn('<html lang="es">', self.text)
        self.assertIn('<meta name="viewport"', self.text)
        self.assertIn("prefers-reduced-motion", self.text)
        self.assertIn(":focus-visible", self.text)
        self.assertIn("aria-current", self.script)
        for name in ("__af_version", "__af_workspace", "__af_client", "__af_agent", "__af_week"):
            self.assertIn("window." + name, self.script, name)
        for path in ("version.js", "workspace.js", "state.js", "/a/", "/w/"):
            self.assertIn(path, self.script, path)

    def test_every_route_is_handled(self) -> None:
        for route in ("'entregas'", "'abierto'", "'metricas'", "'cliente'", "'agente'", "'trabajo'", "?w="):
            self.assertIn(route, self.script, route)
        for href in ("#/entregas", "#/abierto", "#/metricas", "#/cliente/"):
            self.assertIn(href, self.script, href)

    def test_commands_are_real(self) -> None:
        skills = {"adopt", "bugfix", "business-rule", "capability", "context", "data-migration", "decision", "enhancement",
                  "go-live", "incident", "new-agent", "new-client", "refactor", "request", "review", "rollback", "status",
                  "upgrade", "voice"}
        used = set(re.findall(r"/agentfactory:([a-z-]+)", self.script))
        self.assertTrue(used, "the page names the skills to run")
        self.assertLessEqual(used, skills, sorted(used - skills))
        cli = set(re.findall(r"agentfactory ((?:board |dashboard)[a-z -]*)'", self.script))
        self.assertLessEqual(cli, {"dashboard --open", "board rebuild"}, sorted(cli))

    def test_strings_table_words_every_engine_id(self) -> None:
        table = strings_table(self.script)
        missing = []
        for name, ids in IDS.items():
            block = section(table, name)
            missing += [f"{name}.{key}" for key in ids if not has_key(block, key)]
        self.assertEqual(missing, [], "ids with no Spanish wording in the strings table")

    def test_interface_words_live_in_the_strings_table(self) -> None:
        # Outside the table, string literals are ids, CSS classes, grid templates and markup
        # names; a sentence there would bypass the table. A sentence is a literal with an
        # accented letter, or with three or more words that are not all CSS classes.
        style = "\n".join(re.findall(r"<style>(.*?)</style>", self.text, re.S))
        classes = set(re.findall(r"\.([a-zA-Z][\w-]*)", style))
        table = strings_table(self.script)
        rest = self.script.replace(table, "")
        rest = re.sub(r"/\*.*?\*/", " ", rest, flags=re.S)
        rest = re.sub(r"(?m)^\s*//.*$", " ", rest)
        literals = re.findall(r"'((?:[^'\\\n]|\\.)*)'", rest)

        def sentence(s: str) -> bool:
            if re.search(r"[áéíóúñ¿¡]", s):
                return True
            words = s.split()
            if len(words) < 3 or re.search(r"\d(px|fr|%)|minmax\(|repeat\(", s):
                return False
            return not all(w in classes for w in words)

        self.assertEqual([s for s in literals if sentence(s)], [])


# ---------------------------------------------------------------------------
# Browser smoke test


def find_browser() -> str | None:
    override = os.environ.get("AGENTFACTORY_TEST_BROWSER")
    if override and Path(override).is_file():
        return override
    candidates = []
    for var in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(var)
        if base:
            candidates += [Path(base) / "Microsoft/Edge/Application/msedge.exe", Path(base) / "Google/Chrome/Application/chrome.exe"]
    candidates += [Path("/usr/bin/microsoft-edge"), Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
                   Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]
    for path in candidates:
        if path.is_file():
            return str(path)
    for name in ("msedge", "chrome", "google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    return None


BROWSER = find_browser()
SKIP_REASON = None
if BROWSER is None:
    SKIP_REASON = "neither Microsoft Edge nor Google Chrome was found; set AGENTFACTORY_TEST_BROWSER to a browser executable"
elif not DEMO.is_file():
    SKIP_REASON = "dashboard/demo.py is missing, so there is no demo board to open"


def stop(process: subprocess.Popen) -> None:
    """Kill the browser and everything it started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
    try:
        process.kill()
    except OSError:
        pass
    try:
        process.wait(timeout=60)
    except subprocess.TimeoutExpired:
        pass


def dump_dom(board: Path, route: str, timeout: int = 120) -> str:
    """Open board/index.html#route headless and return the DOM once scripts have run.

    The DOM arrives within seconds, but the process can take long to exit, so the output is
    read until </html> and the process is then killed.
    """
    profile = Path(tempfile.mkdtemp(prefix="af-board-profile-"))
    process = None
    timer = None
    try:
        url = (board / "index.html").resolve().as_uri() + "#" + route
        cmd = [BROWSER, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
               f"--user-data-dir={profile}", "--window-size=1440,1000", "--virtual-time-budget=5000", "--dump-dom", url]
        process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        timer = threading.Timer(timeout, lambda: stop(process))
        timer.start()
        buf = b""
        while b"</html>" not in buf:
            chunk = process.stdout.read1(65536)
            if not chunk:
                break
            buf += chunk
        return buf.decode("utf-8", "replace")
    finally:
        if timer:
            timer.cancel()
        if process:
            stop(process)
            if process.stdout:
                process.stdout.close()
        for _ in range(30):
            try:
                shutil.rmtree(profile)
                break
            except OSError:
                threading.Event().wait(0.5)
        shutil.rmtree(profile, ignore_errors=True)


def page_text(dom: str) -> str:
    """Rough visible text of a dumped DOM: script and style dropped, tags and entities undone."""
    dom = re.sub(r"<(script|style)\b.*?</\1>", " ", dom, flags=re.S)
    dom = re.sub(r"<[^>]+>", " ", dom)
    for a, b in (("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&#39;", "'"), ("&nbsp;", " "), ("&amp;", "&")):
        dom = dom.replace(a, b)
    return re.sub(r"\s+", " ", dom.replace(" ", " "))


def read_call(path: Path) -> list:
    """The arguments of the one call a board data file holds."""
    text = path.read_text(encoding="utf-8").strip()
    return json.loads("[" + text[text.index("(") + 1:text.rindex(")")] + "]")


def write_call(path: Path, name: str, *args) -> None:
    path.write_text(name + "(" + ", ".join(json.dumps(a, ensure_ascii=True) for a in args) + ");\n", encoding="ascii")


# Never on screen: a script value, an engine sentence in English, or the crash panel.
BAD = ("undefined", "NaN", "[object", "Algo falló al dibujar esta pantalla", "No pude leer el tablero",
       "Split into", "Attempts exhausted", "approved by", "Escenario base: ", "(from ", "flujo —")

# What the evidence cards say when the change list is missing, empty or really empty.
NOTHING_CHANGED = "No cambió nada en el flujo ni en los archivos."
CHANGES_GONE = "El detalle de este cambio ya no está guardado: la carpeta del trabajo se borró."
CHANGES_NOT_ON_BOARD = "El tablero no tiene el detalle de este cambio."
GATE_GONE = "Queda el resultado. El detalle de lo que revisó ya no está guardado"

LOOK = "Lo que conviene mirar"
QUEUE = "En la cola"
DEBT_LEAD = "Deuda: fallas que ya estaban en producción"
DEBT_FOOT = "Ningún trabajo nuevo puede agrandar esta lista"


def plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def title_of(dom: str) -> str:
    found = re.search(r"<title>(.*?)</title>", dom, re.S)
    return page_text(found.group(1)).strip() if found else ""


def h1_of(dom: str) -> str:
    found = re.search(r"<h1\b[^>]*>(.*?)</h1>", dom, re.S)
    return page_text(found.group(1)).strip() if found else ""


def gate_card(dom: str) -> str:
    """The gate card of a job view, as markup."""
    at = dom.index(">El gate<")
    return dom[dom.rindex("<article", 0, at):dom.index("</article>", at)]


@unittest.skipIf(SKIP_REASON is not None, SKIP_REASON or "")
class BrowserSmokeTests(unittest.TestCase):
    """Every route of the demo board, opened headless from the file system, with no server."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.root = Path(tempfile.mkdtemp(prefix="af-board-smoke-"))
        out = cls.root / "agencia-boreal"
        done = subprocess.run([sys.executable, str(DEMO), "--out", str(out)], cwd=str(REPO), capture_output=True,
                              text=True, encoding="utf-8", timeout=300)
        if done.returncode != 0:
            raise AssertionError("demo.py failed: " + done.stderr[-2000:])
        cls.board = Path(json.loads(done.stdout)["dir"])
        if not (cls.board / "index.html").is_file():
            shutil.copyfile(INDEX, cls.board / "index.html")
        cls.ws = read_call(cls.board / "workspace.js")[0]
        cls.states = {}
        for entry in cls.ws["clients"]:
            path = cls.board / "c" / entry["slug"] / "state.js"
            if entry.get("readable") and path.is_file():
                cls.states[entry["slug"]] = read_call(path)[1]
        cls.weeks = []
        for path in sorted((cls.board / "c").glob("*/w/*.js")):
            client, week, payload = read_call(path)
            cls.weeks += [(client, week, record) for record in payload["jobs"]]
        cls.agents = {}
        for path in sorted((cls.board / "c").glob("*/a/*.js")):
            client, slug, payload = read_call(path)
            cls.agents[(client, slug)] = payload

        cls.routes = ["/", "/entregas", "/abierto", "/metricas", "/no/existe"]
        cls.routes += ["/cliente/" + c["slug"] for c in cls.ws["clients"]]
        for slug, state in cls.states.items():
            cls.routes += [f"/cliente/{slug}/agente/{a['slug']}" for a in state["agents"]]
            cls.routes += [f"/cliente/{slug}/trabajo/{j['id']}" for j in state["jobs"]]
        cls.routes += [f"/cliente/{c}/trabajo/{r['id']}?w={w}" for c, w, r in cls.weeks]
        with ThreadPoolExecutor(4) as pool:
            cls.doms = dict(zip(cls.routes, pool.map(lambda r: dump_dom(cls.board, r), cls.routes)))

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.root, ignore_errors=True)

    def text(self, route: str, expected=()) -> str:
        dom = self.doms[route]
        self.assertIn("</html>", dom, f"{route}: the browser returned no page")
        text = page_text(dom)
        for needle in expected:
            self.assertIn(needle, text, f"{route}: missing {needle!r}")
        for needle in BAD:
            self.assertNotIn(needle, text, f"{route}: unexpected {needle!r}")
        return text

    def test_today(self) -> None:
        names = [c["name"] for c in self.ws["clients"]]
        text = self.text("/", ["Hoy", "Entregas", "Riesgo abierto", "Métricas", "Actividad", "datos de ejemplo",
                               "Lo que está atendiendo gente", "Ver el expediente", "Se responde en Claude"] + names)
        waiting = [j for s in self.states.values() for j in s["jobs"] if j["status"] != "active"]
        for job in waiting:
            self.assertIn(job["title"], text)
        if any(not c.get("readable") for c in self.ws["clients"]):
            self.assertIn("agentfactory board rebuild", text)

    def test_today_has_one_heading_and_what_to_look_at(self) -> None:
        dom = self.doms["/"]
        text = self.text("/")
        heading = h1_of(dom)
        self.assertTrue(heading)
        self.assertEqual(text.count(heading), 1, "the heading of Hoy is said once")
        if any(s["open"] for s in self.states.values()):
            self.assertIn(LOOK, text)
        if any(x.get("text") for s in self.states.values() for x in s["queue"]):
            self.assertIn(QUEUE, text)

    def test_today_lists_the_jobs_in_progress(self) -> None:
        active = [j for s in self.states.values() for j in s["jobs"] if j["status"] == "active"]
        if active:
            self.text("/", ["En curso", "avanza solo"] + [j["title"] for j in active])

    def test_a_waiting_job_with_no_kind_is_not_called_an_approval(self) -> None:
        # Real boards carry waiting jobs whose kind is null; the page must not guess one.
        board = self.root / "nokind"
        shutil.copytree(self.board, board)
        client = next(c for c, s in self.states.items() if any(j["status"] == "waiting-human" for j in s["jobs"]))
        path = board / "c" / client / "state.js"
        name, state = read_call(path)
        job = next(j for j in state["jobs"] if j["status"] == "waiting-human")
        job.update(kind=None, stage="understand", reason="¿Atienden también los sábados?")
        write_call(path, "__af_client", name, state)
        for route in ("/", f"/cliente/{client}/trabajo/{job['id']}"):
            text = page_text(dump_dom(board, route))
            self.assertIn("Espera tu respuesta", text, route)
            self.assertIn("¿Atienden también los sábados?", text, route)
            self.assertNotIn("Algo falló", text, route)
        self.assertIn("Te hace una pregunta", text)
        for approval in ("Dar tu sí para seguir", "«aprobado»", "Si decís que sí", "Si decís que no"):
            self.assertNotIn(approval, text)

    def test_a_queue_with_one_origin_says_it_once(self) -> None:
        slug, state = max(self.states.items(), key=lambda kv: len(kv[1]["queue"]))
        origin = next(x for x in state["queue"] if x.get("from") and x.get("from_title"))
        n = len(state["queue"])
        for none in (0, 1):
            board = self.root / f"one-origin-{none}"
            shutil.copytree(self.board, board)
            path = board / "c" / slug / "state.js"
            name, data = read_call(path)
            for i, x in enumerate(data["queue"]):
                same = {k: origin[k] for k in ("from", "from_title", "from_week")}
                x.update(same if i >= none else {"from": None, "from_title": None, "from_week": None})
            write_call(path, "__af_client", name, data)
            text = page_text(dump_dom(board, "/cliente/" + slug))
            lead = f"Los {n} salieron de" if not none else f"{n - none} de los {n} salieron de"
            # page_text leaves a space where the link's tags were.
            self.assertIn(f"{lead} « {origin['from_title']} ».", text)
            queue = text[text.index("En la cola"):text.index("Nada corre la cola sola")]
            self.assertEqual(queue.count(origin["from_title"]), 1, "the origin is said once")
            self.assertNotIn("salió de", queue, "no origin column")
            self.assertNotIn("Algo falló", text)

    def test_today_with_nothing_waiting_says_so_once(self) -> None:
        board = self.root / "quiet"
        shutil.copytree(self.board, board)
        for slug in self.states:
            path = board / "c" / slug / "state.js"
            name, state = read_call(path)
            state["jobs"] = [j for j in state["jobs"] if j["status"] == "active"]
            for agent in state["agents"]:
                agent["held"] = None
            write_call(path, "__af_client", name, state)
        text = page_text(dump_dom(board, "/"))
        self.assertEqual(text.count("Nada te espera"), 1)
        self.assertIn(LOOK, text)
        self.assertIn(QUEUE, text)
        self.assertNotIn("Algo falló", text)

    def test_deliveries(self) -> None:
        self.text("/entregas", ["trabajos cerrados", "Todas", "Publicaciones", "En espera", "Vueltas atrás", "Adopciones",
                                "Sin cambios en n8n", "No se entregó", "Divididos", "Ver semanas anteriores",
                                "Cómo volver atrás", "/agentfactory:rollback"])

    def test_open_risk(self) -> None:
        kinds = {item["kind"] for s in self.states.values() for item in s["open"]}
        titles = {"untested-behavior": "Comportamiento sin probar", "debt": "Deuda de estructura", "blocked": "Trabajos trabados",
                  "unenforced-rule": "Reglas sin prueba", "held": "En espera de salir", "brief": "Brief por repasar"}
        self.text("/abierto", ["cosas abiertas", "cómo se cierra"] + [titles[k] for k in kinds])

    def test_open_risk_groups_debt_and_brief(self) -> None:
        debt = [item for s in self.states.values() for item in s["open"] if item["kind"] == "debt"]
        text = self.text("/abierto")
        if debt:
            n, kinds = len(debt), len({item["ref"] for item in debt})
            self.assertIn(f"Deuda de estructura · {plural(n, 'falla', 'fallas')} de {plural(kinds, 'tipo', 'tipos')}", text)
        for slug, state in self.states.items():
            by_status = Counter(item["detail"]["status"] for item in state["open"] if item["kind"] == "brief")
            if by_status.get("draft", 0) > 1:
                self.assertIn(f"{by_status['draft']} documentos del brief en borrador", text)

    def test_metrics(self) -> None:
        self.text("/metricas", ["Cuánto tarda y cuánto cuesta", "De pedido a entrega", "Gate a la primera", "Vueltas atrás",
                                "Gasto en exámenes", "No se mide", "Entregas por semana", "Dónde se va el tiempo",
                                "Lo que gasta cada examen", "Por cliente"])

    def test_clients(self) -> None:
        for entry in self.ws["clients"]:
            route = "/cliente/" + entry["slug"]
            if entry["slug"] not in self.states:
                self.text(route, ["No pude leer los datos de " + entry["name"], "agentfactory board rebuild"])
                continue
            state = self.states[entry["slug"]]
            expected = [entry["name"], "Lo que la fábrica sabe de este cliente", "Reglas del negocio", "/agentfactory:context"]
            expected += [a["name"] for a in state["agents"]] + [j["title"] for j in state["jobs"]]
            if not state["agents"]:
                expected.append("Todavía no tiene agentes")
            self.text(route, expected)

    def test_the_queue_is_a_table_with_where_each_request_came_from(self) -> None:
        seen = 0
        for slug, state in self.states.items():
            queue = [x for x in state["queue"] if x.get("text")]
            if not queue:
                continue
            seen += 1
            route = "/cliente/" + slug
            text = self.text(route, ["pedido"] + [x["text"] for x in queue[:8]])
            if len({x["from"] for x in queue if x.get("from")}) > 1:
                self.assertIn("salió de", text, "origins differ: the column stays")
                for x in queue[:8]:
                    if x.get("from") and x.get("from_title"):
                        self.assertIn(x["from_title"], text)
            if len(queue) > 8:
                self.assertIn(f"Ver los {len(queue)}", text)
                self.assertIn('aria-expanded="false"', self.doms[route])
        self.assertTrue(seen, "the demo board has queued requests")

    def test_agents(self) -> None:
        for (client, slug), payload in self.agents.items():
            agent = next(a for a in self.states[client]["agents"] if a["slug"] == slug)
            expected = [agent["name"], "Vista para mostrar", "Entregas", "Último examen", "Puerta de pruebas"]
            if payload.get("scenarios"):
                expected.append("Escenario por escenario")
            text = self.text(f"/cliente/{client}/agente/{slug}", expected)
            # A release whose gate ran no scenarios says so, as Entregas does.
            start = text.index("Cada entrega guarda una copia")
            ends = [i for i in (text.find("Qué puede tocar", start), text.find("Reglas que hace cumplir", start)) if i > 0]
            releases = text[start:min(ends) if ends else len(text)]
            self.assertNotIn("0 de 0", releases)
            self.assertNotIn("0 de 0 reglas", text)

    def test_agent_debt_is_grouped_by_rule(self) -> None:
        grouped = 0
        for (client, slug), payload in self.agents.items():
            debt = [d for d in payload.get("debt") or [] if d.get("rule")]
            rules = Counter(d["rule"] for d in debt)
            if not any(n > 1 for n in rules.values()):
                continue
            grouped += 1
            text = self.text(f"/cliente/{client}/agente/{slug}")
            for rule, n in rules.items():
                if n > 1:
                    nodes = all(d.get("node") for d in debt if d["rule"] == rule)
                    self.assertIn("· " + plural(n, "nodo", "nodos") if nodes else "· " + plural(n, "falla", "fallas"), text)
            rows = text[text.index(DEBT_LEAD):text.index(DEBT_FOOT)].count("desde ")
            self.assertEqual(rows, len(rules))
            self.assertLess(rows, len(debt))
        self.assertTrue(grouped, "the demo board has an agent with several findings of one rule")

    def test_open_jobs(self) -> None:
        for client, state in self.states.items():
            for job in state["jobs"]:
                expected = [job["title"], job["id"], "Recorrido", "La evidencia"]
                if job["status"] != "active":
                    expected += ["Se responde en Claude", "El tablero no aprueba nada"]
                self.text(f"/cliente/{client}/trabajo/{job['id']}", expected)

    def test_the_weight_is_said_as_a_route(self) -> None:
        words = {"fast": "liviano", "standard": "estándar", "full": "completo"}
        for client, state in self.states.items():
            for job in state["jobs"]:
                if job.get("weight") in words:
                    self.text(f"/cliente/{client}/trabajo/{job['id']}", ["recorrido " + words[job["weight"]]])

    def test_a_client_with_no_agents_names_its_brief_documents(self) -> None:
        names = {"business": "Negocio", "audience": "A quién le habla", "operations": "Cómo opera", "systems": "Sistemas",
                 "voice": "Voz", "status": "Estado actual", "glossary": "Glosario"}
        seen = 0
        for slug, state in self.states.items():
            if state["agents"]:
                continue
            seen += 1
            dom = self.doms["/cliente/" + slug]
            text = self.text("/cliente/" + slug, ["Ver el detalle de cada documento"])
            card = text[text.index("documentos confirmados"):text.index("Ver el detalle de cada documento")]
            for b in state["brief"]:
                self.assertIn(names[b["key"]], card)
            self.assertIn('id="brief-h" tabindex="-1"', dom)
        self.assertTrue(seen, "the demo board has a client with no agents")

    def test_a_job_tab_starts_with_its_title(self) -> None:
        routes = [(f"/cliente/{c}/trabajo/{j['id']}", j) for c, s in self.states.items() for j in s["jobs"]]
        routes += [(f"/cliente/{c}/trabajo/{r['id']}?w={w}", r) for c, w, r in self.weeks]
        for route, job in routes:
            self.assertTrue(title_of(self.doms[route]).startswith(job["title"] + " · "), route)

    def test_a_passed_gate_shows_no_failure_rows(self) -> None:
        passed = 0
        jobs = [(f"/cliente/{c}/trabajo/{j['id']}", j) for c, s in self.states.items() for j in s["jobs"]]
        jobs += [(f"/cliente/{c}/trabajo/{r['id']}?w={w}", r) for c, w, r in self.weeks]
        for route, job in jobs:
            ev = job.get("evidence") or {}
            findings = [f for f in (ev.get("structure") or {}).get("findings") or [] if f.get("severity") == "error"]
            if not ev.get("pass") or not findings:
                continue
            passed += 1
            card = gate_card(self.doms[route])
            self.assertNotIn("shape tone-bad", card, route)
            self.assertIn(plural(len(findings), "falla que ya estaba quedó anotada", "fallas que ya estaban quedaron anotadas"), page_text(card))
        self.assertTrue(passed, "the demo board has a passed gate with findings")

    def test_finished_jobs(self) -> None:
        self.assertTrue(self.weeks, "the demo board has finished jobs")
        for client, week, record in self.weeks:
            self.text(f"/cliente/{client}/trabajo/{record['id']}?w={week}", [record["title"], "Cómo terminó", "Recorrido"])

    def test_unknown_route(self) -> None:
        self.text("/no/existe", ["Esa página no está", "Volver a Hoy"])

    def test_no_board_yet(self) -> None:
        empty = self.root / "empty"
        empty.mkdir()
        shutil.copyfile(INDEX, empty / "index.html")
        text = page_text(dump_dom(empty, "/"))
        self.assertIn("Todavía no hay tablero", text)
        self.assertIn("agentfactory dashboard --open", text)
        self.assertNotIn("Algo falló", text)

    def test_no_clients_yet(self) -> None:
        board = self.root / "first"
        board.mkdir()
        shutil.copyfile(INDEX, board / "index.html")
        shutil.copyfile(self.board / "version.js", board / "version.js")
        ws = dict(self.ws, clients=[], demo=False)
        write_call(board / "workspace.js", "__af_workspace", ws)
        text = page_text(dump_dom(board, "/"))
        self.assertIn("Empecemos por tu primer cliente", text)
        self.assertIn("/agentfactory:new-client", text)
        self.assertNotIn("datos de ejemplo", text)
        self.assertNotIn("Algo falló", text)

    def test_a_broken_workspace_file_is_a_state_not_a_crash(self) -> None:
        board = self.root / "broken"
        shutil.copytree(self.board, board)
        (board / "workspace.js").write_text('__af_workspace({"schema": 1, ', encoding="ascii")
        text = page_text(dump_dom(board, "/"))
        self.assertIn("No pude leer el tablero", text)
        self.assertIn("agentfactory board rebuild", text)
        self.assertNotIn("Algo falló", text)

    def test_a_job_whose_folder_is_gone_keeps_only_its_result(self) -> None:
        # SPEC 16.6: without the job folder the record keeps pass, mode, risk, at, counts and exam.
        gone = [(c, w, r) for c, w, r in self.weeks
                if r.get("evidence") and not isinstance(r["evidence"].get("changes"), list)
                and any(r["evidence"].get("counts", {}).get(k) for k in ("nodes_changed", "files_changed"))]
        self.assertTrue(gone, "the demo board has a finished job whose folder is gone")
        for client, week, record in gone:
            route = f"/cliente/{client}/trabajo/{record['id']}?w={week}"
            text = self.text(route, [CHANGES_GONE, GATE_GONE])
            self.assertNotIn(NOTHING_CHANGED, text, route)

    def test_a_change_list_says_nothing_changed_only_when_the_counts_do(self) -> None:
        board = self.root / "changes"
        shutil.copytree(self.board, board)
        client, week, record = next((c, w, r) for c, w, r in self.weeks
                                    if r.get("evidence") and isinstance(r["evidence"].get("changes"), list)
                                    and r["evidence"]["changes"])
        path = board / "c" / client / "w" / (week + ".js")
        _, _, payload = read_call(path)
        job = next(j for j in payload["jobs"] if j["id"] == record["id"])
        route = f"/cliente/{client}/trabajo/{job['id']}?w={week}"

        job["evidence"]["changes"] = []
        write_call(path, "__af_week", client, week, payload)
        text = page_text(dump_dom(board, route))
        self.assertIn(CHANGES_NOT_ON_BOARD, text)
        self.assertNotIn(NOTHING_CHANGED, text)
        self.assertNotIn(CHANGES_GONE, text)

        job["evidence"]["changes"] = None
        job["evidence"]["counts"] = {"nodes_changed": 0, "files_changed": 0}
        write_call(path, "__af_week", client, week, payload)
        text = page_text(dump_dom(board, route))
        self.assertIn(NOTHING_CHANGED, text)
        self.assertNotIn(CHANGES_GONE, text)

    def test_data_is_text_and_unknown_ids_show_as_they_are(self) -> None:
        board = self.root / "hostile"
        shutil.copytree(self.board, board)
        client = next(iter(self.states))
        path = board / "c" / client / "state.js"
        slug, state = read_call(path)
        job = state["jobs"][0]
        job["title"] = "<img src=x onerror=alert(1)>"
        job["reason"] = "<b>negrita</b>"
        job["type"] = "alien"
        state["client"]["summary"] = "<script>alert(2)</script>"
        write_call(path, "__af_client", slug, state)
        dom = dump_dom(board, f"/cliente/{client}/trabajo/{job['id']}")
        self.assertNotIn("<img src=x", dom)
        self.assertNotIn("<b>negrita", dom)
        visible = page_text(dom)
        self.assertIn("<img src=x onerror=alert(1)>", visible)
        self.assertIn("alien", visible)
        self.assertNotIn("Algo falló", visible)
        home = dump_dom(board, f"/cliente/{client}")
        self.assertNotIn("<script>alert(2)", home)
        self.assertIn("<script>alert(2)</script>", page_text(home))


if __name__ == "__main__":
    unittest.main()
