"""Evidence: what the CLI derives from captures for one scenario run (SPEC section 8.1).

No command of its own. ``exam record`` is the only writer of evidence files;
this module reads captures, accepts or refuses them, builds turns and computes
the ``Then`` checks.

Reading one execution (a ``get_workflow_execution`` capture taken with
``includeData: true``, or the run data inline in a ``test_workflow`` response):

* ``status``, ``started_at``, ``stopped_at`` from ``execution``;
* ``nodes_ran``: the keys of ``data.resultData.runData``;
* ``tools_called``: declared tools whose node has a run with ``executionStatus: success``;
* ``replies``: for each output item of ``test_door.capture_node``, ``json[reply_field]``;
* ``usage``: summed over ``ai.model_nodes`` and ``ai.agent_nodes``; per run entry
  ``metadata.tokenUsage`` (``inputTokens``, ``outputTokens``), else ``tokenUsage``
  (``promptTokens``, ``completionTokens``) inside the output items; nothing found
  -> every value null and ``source: null``;
* ``error``: name, message and the failing node's name, never the node definition.

Acceptance (last paragraph of 8.1): the capture of the call that started the
execution is found by the input the CLI dictated; the execution belongs to the
workflow that call named; it ended; it was not already used by another run.

The fetch of the execution is found by what the capture says, never by its file
name: the connector's ``get_workflow_execution`` takes ``workflowId`` *and*
``executionId``, so the recorder names the file after the workflow
(``captures.key_for_input``), while an input with the execution id alone (an
older import) is named after the execution. Either way the capture is the one
whose response carries the execution id (SPEC 7.2).

Check result (one per ``Then`` line, plus the implied ``status: success``)::

    {"check": "tool_called", "value": "derivar_a_humano", "scope": "any" | "all" | "turn 2",
     "result": "pass" | "fail" | "unknown", "detail": "..."}

``unknown`` is only produced by ``max_tokens`` when usage is not known; it never fails.

API: :func:`run_data_of`, :func:`execution_meta`, :func:`read_execution`,
:func:`node_items`, :func:`usage_of`, :func:`usage_total`, :func:`accept`,
:func:`build_turn`, :func:`evaluate_checks`, :func:`then_passed`,
:func:`judge_entries`, :func:`compute_pass`, :func:`evidence_doc`,
:func:`evidence_path`, :func:`write_evidence`, :func:`load_evidence`,
:func:`used_identities`.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
from pathlib import Path
from typing import Any

from . import captures
from .errors import Refused
from .util import atomic_write_json, posix, read_json, utc_now_iso

EVIDENCE_VERSION = 1
RUNNING = ("new", "running", "waiting", "unknown")
#: Keys that hold a cache-read count, wherever a usage object carries one.
CACHE_KEYS = ("cacheReadInputTokens", "cacheReadTokens", "cache_read_input_tokens", "cachedTokens",
              "cacheRead")


# ---------------------------------------------------------------------------
# Reading an execution


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def run_data_of(response: Any) -> dict[str, list[Any]]:
    """``runData`` of an execution response, or of a ``test_workflow`` response carrying it inline."""
    response = _dict(response)
    candidates = [
        _dict(_dict(response.get("data")).get("resultData")).get("runData"),
        _dict(response.get("resultData")).get("runData"),
        response.get("runData"),
        _dict(_dict(_dict(response.get("execution")).get("data")).get("resultData")).get("runData"),
    ]
    for value in candidates:
        if isinstance(value, dict):
            return {str(k): (v if isinstance(v, list) else []) for k, v in value.items()}
    return {}


def _result_data(response: Any) -> dict[str, Any]:
    response = _dict(response)
    for value in (_dict(response.get("data")).get("resultData"), response.get("resultData"),
                  _dict(_dict(response.get("execution")).get("data")).get("resultData")):
        if isinstance(value, dict):
            return value
    return {}


def has_run_data(response: Any) -> bool:
    response = _dict(response)
    return any(isinstance(v, dict) for v in (
        _dict(_dict(response.get("data")).get("resultData")).get("runData"),
        _dict(response.get("resultData")).get("runData"), response.get("runData"),
        _dict(_dict(_dict(response.get("execution")).get("data")).get("resultData")).get("runData")))


def _error_of(response: Any) -> dict[str, Any] | None:
    error = _result_data(response).get("error")
    if not isinstance(error, dict):
        return None
    node = error.get("node")
    node_name = node.get("name") if isinstance(node, dict) else (node if isinstance(node, str) else None)
    return {"name": error.get("name"), "message": error.get("message"), "node": node_name}


def execution_meta(response: Any) -> dict[str, Any]:
    """``{"id", "workflow_id", "status", "started_at", "stopped_at", "ended"}`` of an execution response.

    For an inline ``test_workflow`` result with no ``execution`` object, the
    status comes from the response itself (``status``, ``success``, or the
    presence of an error) and the run counts as ended: that call waits.
    """
    response = _dict(response)
    execution = response.get("execution")
    if isinstance(execution, dict):
        status = execution.get("status")
        stopped = execution.get("stoppedAt")
        if isinstance(status, str) and status:
            ended = status not in RUNNING
        else:
            ended = bool(stopped)
            status = None if not stopped else ("error" if _error_of(response) else "success")
        return {"id": str(execution["id"]) if execution.get("id") is not None else None,
                "workflow_id": str(execution["workflowId"]) if execution.get("workflowId") is not None else None,
                "status": status, "started_at": execution.get("startedAt"), "stopped_at": stopped, "ended": ended}
    status = response.get("status") if isinstance(response.get("status"), str) else None
    if status is None:
        if response.get("success") is False or _error_of(response):
            status = "error"
        elif response.get("success") is True or has_run_data(response):
            status = "success"
    return {"id": None, "workflow_id": str(response["workflowId"]) if response.get("workflowId") else None,
            "status": status, "started_at": response.get("startedAt"), "stopped_at": response.get("stoppedAt"),
            "ended": status is not None and status not in RUNNING}


def node_items(response: Any, node: str) -> list[Any]:
    """Every output item (``item.json``) of ``node`` across its runs and outputs."""
    out: list[Any] = []
    for entry in run_data_of(response).get(node, []):
        main = _dict(_dict(entry).get("data")).get("main")
        if not isinstance(main, list):
            continue
        for output in main:
            if not isinstance(output, list):
                continue
            for item in output:
                if isinstance(item, dict) and "json" in item:
                    out.append(item["json"])
    return out


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _cache(obj: dict[str, Any]) -> int | None:
    for key in CACHE_KEYS:
        if _int(obj.get(key)) is not None:
            return obj[key]
    return None


def usage_of(response: Any, nodes: list[str]) -> dict[str, Any]:
    """Token usage summed over ``nodes`` (SPEC 8.1). All null and ``source: null`` when nothing is found."""
    total_in = total_out = total_cache = 0
    found_in = found_out = found_cache = False
    sources: set[str] = set()
    run_data = run_data_of(response)
    for node in dict.fromkeys(nodes):
        for entry in run_data.get(node, []):
            entry = _dict(entry)
            meta = _dict(_dict(entry.get("metadata")).get("tokenUsage"))
            if meta and (_int(meta.get("inputTokens")) is not None or _int(meta.get("outputTokens")) is not None):
                sources.add("metadata.tokenUsage")
                if _int(meta.get("inputTokens")) is not None:
                    total_in += meta["inputTokens"]
                    found_in = True
                if _int(meta.get("outputTokens")) is not None:
                    total_out += meta["outputTokens"]
                    found_out = True
                if _cache(meta) is not None:
                    total_cache += _cache(meta)
                    found_cache = True
                continue
            main = _dict(entry.get("data")).get("main")
            for output in main if isinstance(main, list) else []:
                for item in output if isinstance(output, list) else []:
                    usage = _dict(_dict(_dict(item).get("json")).get("tokenUsage"))
                    if not usage:
                        continue
                    prompt, completion = _int(usage.get("promptTokens")), _int(usage.get("completionTokens"))
                    if prompt is None and completion is None:
                        continue
                    sources.add("tokenUsage")
                    if prompt is not None:
                        total_in += prompt
                        found_in = True
                    if completion is not None:
                        total_out += completion
                        found_out = True
                    if _cache(usage) is not None:
                        total_cache += _cache(usage)
                        found_cache = True
    if not sources:
        return {"input": None, "output": None, "cache_read": None, "source": None}
    source = sources.pop() if len(sources) == 1 else "mixed"
    return {"input": total_in if found_in else None, "output": total_out if found_out else None,
            "cache_read": total_cache if found_cache else None, "source": source}


def usage_total(usage: dict[str, Any] | None) -> int | None:
    """Input plus output tokens, or None when usage is unknown."""
    usage = usage or {}
    values = [usage.get("input"), usage.get("output")]
    if all(v is None for v in values):
        return None
    return sum(v for v in values if isinstance(v, int))


def read_execution(response: Any, agent: dict[str, Any]) -> dict[str, Any]:
    """The facts of one turn read from an execution response (no acceptance checks here)."""
    meta = execution_meta(response)
    run_data = run_data_of(response)
    ai = _dict(agent.get("ai"))
    tools_called = []
    for tool in ai.get("tools") or []:
        if not isinstance(tool, dict) or not tool.get("name"):
            continue
        node = tool.get("node") or tool["name"]
        if any(_dict(entry).get("executionStatus") == "success" for entry in run_data.get(node, [])):
            tools_called.append(tool["name"])
    replies: list[str] = []
    door = agent.get("test_door")
    if isinstance(door, dict) and door.get("capture_node"):
        field = door.get("reply_field") or "text"
        for item in node_items(response, door["capture_node"]):
            if isinstance(item, dict) and item.get(field) is not None:
                value = item[field]
                replies.append(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))
    nodes = [n for n in list(ai.get("model_nodes") or []) + list(ai.get("agent_nodes") or []) if isinstance(n, str)]
    return {"status": meta["status"], "started_at": meta["started_at"], "stopped_at": meta["stopped_at"],
            "replies": replies, "tools_called": tools_called, "nodes_ran": list(run_data),
            "usage": usage_of(response, nodes), "error": _error_of(response)}


def build_turn(n: int, input_value: Any, execution_id: str | None, facts: dict[str, Any],
               capture: str | None) -> dict[str, Any]:
    """One entry of ``turns`` in the order of SPEC 8.1."""
    return {"n": n, "input": input_value, "execution_id": execution_id, "status": facts.get("status"),
            "started_at": facts.get("started_at"), "stopped_at": facts.get("stopped_at"),
            "replies": list(facts.get("replies") or []), "tools_called": list(facts.get("tools_called") or []),
            "nodes_ran": list(facts.get("nodes_ran") or []), "usage": facts.get("usage"),
            "error": facts.get("error"), "capture": capture}


def node_outputs(response: Any, nodes: list[str]) -> dict[str, str]:
    """``{node: JSON of its output items}`` for the nodes ``node_output_contains`` checks name."""
    out = {}
    run_data = run_data_of(response)
    for node in nodes:
        if node in run_data:
            out[node] = json.dumps(node_items(response, node), ensure_ascii=False, sort_keys=True)
    return out


# ---------------------------------------------------------------------------
# Acceptance


def used_identities(job_dir: Path) -> tuple[set[str], set[str]]:
    """``(execution ids, capture paths)`` already used by any run of the job (every exam, baselines)."""
    raw = Path(job_dir) / "raw"
    ids: set[str] = set()
    paths: set[str] = set()
    files = list((raw / "evidence").glob("**/*-run*.json")) + list((raw / "exams").glob("*/evidence/**/*-run*.json"))
    for path in files:
        doc = load_evidence(path)
        for turn in (doc or {}).get("turns") or []:
            if isinstance(turn, dict):
                if turn.get("execution_id"):
                    ids.add(str(turn["execution_id"]))
                for key in ("capture", "call_capture"):
                    if turn.get(key):
                        paths.add(str(turn[key]))
    return ids, paths


def _parse(value: Any) -> _dt.datetime | None:
    from .util import parse_iso

    return parse_iso(value)


def _fetch_call(workflow_id: str, execution_id: str) -> str:
    """The fetch a tester must make, as the refusals name it: the connector's tool takes both ids."""
    return f"get_workflow_execution with workflowId {workflow_id}, executionId {execution_id} and includeData: true"


def accept(ws: Any, call: dict[str, Any], execution_id: str | None = None, used_ids: set[str] | None = None,
           used_paths: set[str] | None = None, since: Any = None) -> dict[str, Any]:
    """Find and accept the evidence of one dictated call. Raises :class:`Refused` when it cannot.

    Returns ``{"execution_id", "response", "capture" (relative path of what the turn
    was read from), "call_capture", "imported"}``.
    """
    used_ids = used_ids or set()
    used_paths = used_paths or set()
    tool = call["tool"]
    tool_input = call["input"]
    since_dt = _parse(since)
    if since_dt is not None:
        since_dt = since_dt - _dt.timedelta(seconds=1)
    call_ref = None
    for ref in captures.iter_captures(ws, tool=tool, key=captures.key_for_input(tool_input), since=since_dt):
        if captures.input_equals(ref.input, tool_input) and ref.rel not in used_paths:
            call_ref = ref
            break
    if call_ref is None:
        raise Refused(f"No capture of the dictated {tool} call was found.",
                      fix="Make exactly the call `exam next` gave, with exactly that input, then run `exam record` "
                          "again. If the recorder missed it, import the saved result with `captures import`.")
    if not call_ref.ok:
        raise Refused(f"The dictated {tool} call failed (capture {call_ref.rel}).",
                      fix="Make the same call again (ask `exam next` for it), then run `exam record`.")
    workflow_id = str(tool_input.get("workflowId"))
    found_id = execution_id or captures.execution_id_of(call_ref)
    if found_id is None and tool == "test_workflow" and has_run_data(call_ref.response):
        meta = execution_meta(call_ref.response)
        if meta["workflow_id"] and meta["workflow_id"] != workflow_id:
            raise Refused(f"The test_workflow result belongs to workflow {meta['workflow_id']}, not {workflow_id}.")
        return {"execution_id": None, "response": call_ref.response, "capture": call_ref.rel,
                "call_capture": call_ref.rel, "imported": call_ref.data.get("imported") is True}
    if found_id is None:
        raise Refused(f"The {tool} result does not say which execution it started.",
                      fix="Find the execution id (search_workflow_executions) and run `exam record --execution <id>`.")
    found_id = str(found_id)
    if found_id in used_ids:
        raise Refused(f"Execution {found_id} was already used by another run.",
                      fix="Make the dictated call again; one execution counts for one step only.")
    exec_ref = None
    partial = None
    # No key: the file name is the workflow id for a real fetch and the execution id for an old one. What
    # selects the capture is its tool and the execution id in its response. The execution was started by the
    # dictated call, so its fetch is no older than that call: the scan starts where the call lookup does.
    for ref in captures.iter_captures(ws, tool="get_workflow_execution", since=since_dt):
        if not ref.ok or ref.rel in used_paths:
            continue
        response = ref.response
        meta = execution_meta(response)
        if meta["id"] != found_id:
            continue
        if ref.input.get("includeData") is not True or not has_run_data(response):
            partial = partial or ref
            continue
        exec_ref = ref
        break
    if exec_ref is None:
        if partial is not None:
            raise Refused(f"Execution {found_id} was fetched without its data.",
                          fix=f"Fetch it with {_fetch_call(workflow_id, found_id)}.")
        raise Refused(f"No capture of execution {found_id} with its data.",
                      fix=f"Wait for it to end, then call {_fetch_call(workflow_id, found_id)}, and run "
                          "`exam record` again.")
    meta = execution_meta(exec_ref.response)
    if meta["workflow_id"] != workflow_id:
        raise Refused(f"Execution {found_id} belongs to workflow {meta['workflow_id']}, not to {workflow_id}, "
                      "which the dictated call named.",
                      fix="Pass the execution id of the dictated call, or make the dictated call again.")
    if not meta["ended"]:
        raise Refused(f"Execution {found_id} has not ended (status {meta['status']}).",
                      fix=f"Wait for it to end, fetch it again with {_fetch_call(workflow_id, found_id)}, then run "
                          "`exam record`.")
    return {"execution_id": found_id, "response": exec_ref.response, "capture": exec_ref.rel,
            "call_capture": call_ref.rel,
            "imported": exec_ref.data.get("imported") is True or call_ref.data.get("imported") is True}


# ---------------------------------------------------------------------------
# Then checks


def _norm(text: str) -> str:
    return " ".join(str(text).split()).casefold()


def _step_value(check: dict[str, Any], turn: dict[str, Any], outputs: dict[str, str]) -> tuple[str, str]:
    """``("pass" | "fail" | "unknown", detail)`` of one check against one turn, before polarity scope logic.

    For negative checks the value returned is already the negative check's own
    verdict on that turn (``tool_not_called`` passes when the tool was not called).
    """
    name = check["check"]
    parsed = check.get("parsed") or {}
    n = turn.get("n")
    if name in ("tool_called", "tool_not_called"):
        hit = parsed.get("name") in (turn.get("tools_called") or [])
        if name == "tool_called":
            return ("pass", f"called in turn {n}") if hit else ("fail", f"not called in turn {n}")
        return ("fail", f"called in turn {n}") if hit else ("pass", f"not called in turn {n}")
    if name in ("node_ran", "node_not_ran"):
        hit = parsed.get("name") in (turn.get("nodes_ran") or [])
        if name == "node_ran":
            return ("pass", f"ran in turn {n}") if hit else ("fail", f"did not run in turn {n}")
        return ("fail", f"ran in turn {n}") if hit else ("pass", f"did not run in turn {n}")
    replies = [str(r) for r in turn.get("replies") or []]
    if name in ("reply_contains", "reply_not_contains"):
        needle = _norm(parsed.get("text", ""))
        hit = any(needle in _norm(reply) for reply in replies)
        if name == "reply_contains":
            return ("pass", f"found in turn {n}") if hit else ("fail", f"not in the replies of turn {n}")
        return ("fail", f"found in turn {n}") if hit else ("pass", f"not in the replies of turn {n}")
    if name in ("reply_matches", "reply_not_matches"):
        pattern = re.compile(parsed.get("pattern", ""), re.IGNORECASE)
        hit = any(pattern.search(reply) for reply in replies)
        if name == "reply_matches":
            return ("pass", f"matched in turn {n}") if hit else ("fail", f"no reply of turn {n} matches")
        return ("fail", f"matched in turn {n}") if hit else ("pass", f"no reply of turn {n} matches")
    if name == "replies_count":
        count, op, want = len(replies), parsed.get("op", "=="), parsed.get("n", 0)
        ok = count <= want if op == "<=" else count >= want if op == ">=" else count == want
        return ("pass" if ok else "fail"), f"{count} repl{'y' if count == 1 else 'ies'} in turn {n}"
    if name == "node_output_contains":
        node, text = parsed.get("node"), parsed.get("text", "")
        if node not in (turn.get("nodes_ran") or []) or node not in outputs:
            return "fail", f"{node} did not run in turn {n}"
        return ("pass", f"found in the output of {node} in turn {n}") if text in outputs[node] else \
            ("fail", f"not in the output of {node} in turn {n}")
    if name == "max_tokens":
        total = usage_total(turn.get("usage"))
        if total is None:
            return "unknown", f"token usage of turn {n} is unknown"
        return ("pass" if total <= parsed.get("n", 0) else "fail"), f"{total} tokens in turn {n}"
    if name == "status":
        status = turn.get("status")
        return ("pass" if status == parsed.get("status") else "fail"), f"turn {n} ended {status}"
    return "fail", f"unknown check {name}"


def _scope_label(check: dict[str, Any]) -> str:
    return f"turn {check['turn']}" if check.get("turn") is not None else check.get("scope") or "any"


def evaluate_check(check: dict[str, Any], turns: list[dict[str, Any]],
                   outputs: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """Evaluate one parsed ``Then`` check over the turns of a run, with its scope and polarity."""
    outputs = outputs or [{} for _ in turns]
    label = _scope_label(check)
    base = {"check": check["check"], "value": check.get("value"), "scope": label}
    if check.get("turn") is not None:
        index = check["turn"] - 1
        if index >= len(turns):
            return {**base, "result": "fail", "detail": f"the run has no turn {check['turn']}"}
        result, detail = _step_value(check, turns[index], outputs[index] if index < len(outputs) else {})
        return {**base, "result": result, "detail": detail}
    if not turns:
        return {**base, "result": "fail", "detail": "the run has no turns"}
    verdicts = [_step_value(check, t, outputs[i] if i < len(outputs) else {}) for i, t in enumerate(turns)]
    if label == "all":
        failing = [d for r, d in verdicts if r == "fail"]
        if failing:
            return {**base, "result": "fail", "detail": "; ".join(failing)}
        unknown = [d for r, d in verdicts if r == "unknown"]
        if unknown:
            return {**base, "result": "unknown", "detail": "; ".join(unknown)}
        return {**base, "result": "pass", "detail": "holds in every turn"}
    passing = [d for r, d in verdicts if r == "pass"]
    if passing:
        return {**base, "result": "pass", "detail": passing[0]}
    unknown = [d for r, d in verdicts if r == "unknown"]
    if unknown:
        return {**base, "result": "unknown", "detail": "; ".join(unknown)}
    return {**base, "result": "fail", "detail": "; ".join(d for _, d in verdicts)}


def evaluate_checks(then: list[dict[str, Any]], turns: list[dict[str, Any]],
                    outputs: list[dict[str, str]] | None = None) -> list[dict[str, Any]]:
    """Every ``Then`` check, plus the implied ``status: success`` of each step (SPEC 5.8).

    A step is exempt from the implied check when a ``[turn N] status`` check
    names it; an unscoped ``status`` check exempts every step.
    """
    results = [evaluate_check(check, turns, outputs) for check in then]
    status_checks = [c for c in then if c["check"] == "status"]
    if any(c.get("turn") is None for c in status_checks):
        return results
    exempt = {c["turn"] for c in status_checks}
    covered = [t for t in turns if t.get("n") not in exempt]
    if not covered:
        return results
    failing = [f"turn {t.get('n')} ended {t.get('status')}" for t in covered if t.get("status") != "success"]
    results.append({"check": "status", "value": "success", "scope": "all", "result": "fail" if failing else "pass",
                    "detail": ("implied: " + "; ".join(failing)) if failing else "implied: every step ended success"})
    return results


def then_passed(checks: list[dict[str, Any]]) -> bool:
    return all(c.get("result") != "fail" for c in checks)


def judge_entries(questions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"q": q["q"], "question": q["question"], "answer": None, "quote": None} for q in questions]


def compute_pass(then_pass: bool | None, judge: list[dict[str, Any]]) -> bool | None:
    """False when a check failed or a Judge answer is ``no``; None while answers are missing; else True."""
    if then_pass is False:
        return False
    if any(entry.get("answer") == "no" for entry in judge):
        return False
    if then_pass is None or any(entry.get("answer") != "yes" for entry in judge):
        return None
    return True


# ---------------------------------------------------------------------------
# Evidence files


def evidence_path(job_dir: Path, scenario: str, run: int, phase: str = "exam") -> Path:
    folder = Path(job_dir) / "raw" / "evidence"
    if phase == "baseline":
        folder = folder / "baseline"
    return folder / f"{scenario}-run{run}.json"


def evidence_doc(job_id: str, scenario: dict[str, Any], run: int, phase: str, user: str | None,
                 turns: list[dict[str, Any]], imported: bool, now: _dt.datetime | None = None,
                 outputs: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """The evidence document of SPEC 8.1 for one complete run."""
    from .util import iso

    checks = evaluate_checks(scenario.get("then") or [], turns, outputs)
    then_pass = then_passed(checks)
    judge = judge_entries(scenario.get("judge") or [])
    return {"v": EVIDENCE_VERSION, "job": job_id, "scenario": scenario["id"], "run": run,
            "level": scenario.get("level"), "phase": phase, "user": user, "turns": turns, "checks": checks,
            "then_pass": then_pass, "judge": judge, "pass": compute_pass(then_pass, judge),
            "imported": bool(imported), "recorded_at": iso(now) if now else utc_now_iso()}


def write_evidence(job_dir: Path, doc: dict[str, Any]) -> Path:
    path = evidence_path(job_dir, doc["scenario"], doc["run"], doc.get("phase") or "exam")
    atomic_write_json(path, doc)
    return path


def load_evidence(path: Path) -> dict[str, Any] | None:
    try:
        data = read_json(path)
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def rel_to(path: Path, base: Path) -> str:
    try:
        return posix(Path(path).relative_to(base))
    except ValueError:
        return posix(path)
