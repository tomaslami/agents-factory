# Scenario format

Read this when writing, reviewing or repairing a scenario file: the analyst in `specify`, the builder when a scenario needs a fixture, `workflow-reviewer` and the orchestrator when the owner confirms the exam. The format is fixed by SPEC §5.8; `agentfactory scenarios check` validates it and reports two lists: `errors` (format, grammar, links to rules that do not exist, base coverage; any error is exit 2) and `unresolved` (a tool or node name not yet declared in `agent.json`, a fixture file not yet written; these never change the exit code, because scenarios are written before the build, but `exam plan` refuses to plan a scenario that still has one). Where this file and the SPEC differ, the SPEC wins. Sources were read on 2026-12-07. [factory-spec]

## File and header

`agents/<agent>/tests/SC-<NNN>-<slug>.md`, one situation per file.

```
---
id: SC-031
title: Customer asks to talk to a person
rules: [BR-004]
tags: [handoff, smoke]
level: behavior
status: active
base: handoff-on-request
---
## Given
A new customer. Business hours.

## When
- user: "Hi, I'd like to talk to a person"

## Then
- tool_called: hand_off_to_staff
- reply_not_matches: /price|\$/
- [turn 1] replies_count: <=2

## Judge
- Does the reply tell the customer that a person will take over?
```

| Field | Meaning |
|---|---|
| `level` | `plumbing`: `test_workflow` with pinned data, no model call, no external call. `behavior`: `execute_workflow` in manual mode through the test door, real model, real tools. `manual`: cannot run through the connector (for example a path with human approval); a person runs it |
| `status` | `draft` (not runnable, never in an exam), `active`, `paused` (excused from running by an accepted decision named in `waived_by`; the gate warns every time), `retired` |
| `base` | The base scenario this file implements (`base-scenarios.md`). Optional `waived_by: <decision id>` on a base scenario that does not apply |
| `runs` | Optional; overrides the project's runs per scenario |
| `trigger` | Optional, plumbing only: the trigger node to start from (default: the first trigger) |

`Given` is prose for people. Every run uses a fresh synthetic user, so no scenario depends on another. [factory-spec] (§5.8)

## When

One step per line:

| Line | Level | Meaning |
|---|---|---|
| `- user: "<text>"` | behavior | One customer message, one manual execution through the test door |
| `- input: fixtures/<file>.json` | behavior | A non-chat input: the file is the payload handed to the test door |
| `- pin: fixtures/<file>.json` | plumbing | The complete pin data, by node name, for one `test_workflow` run |

## Then

Checks the script computes from evidence. Without a scope a positive check must hold in at least one step and a negative check in every step. `replies_count`, `max_tokens` and `status` state a limit, so without a scope they too must hold in every step. `[turn N]` scopes a check to one step.

| Check | Value | Passes when |
|---|---|---|
| `tool_called` / `tool_not_called` | tool name from `agent.json` | the tool's node has / has no successful run |
| `node_ran` / `node_not_ran` | node name | the node appears / does not appear in the run data |
| `reply_contains` / `reply_not_contains` | `"text"` | case-insensitive, whitespace-collapsed substring of the captured replies |
| `reply_matches` / `reply_not_matches` | `/regex/` | Python `re`, case-insensitive, against the captured replies |
| `replies_count` | `N`, `<=N` or `>=N` | number of captured outbound messages |
| `node_output_contains` | `"Node" => "text"` | the node's output items, serialized as JSON, contain the text |
| `max_tokens` | `N` | usage known and at most N; unknown usage is reported `unknown`, never a failure |
| `status` | `success` or `error` | the execution ended that way; every step implies `success` unless stated |

## Judge

Yes/no questions phrased so that "yes" passes. See `judging.md`. [factory-spec] (§5.8)

## More examples (invented)

A plumbing scenario, started from a pinned event:

```
---
id: SC-040
title: Booking write is skipped when the slot is full
rules: [BR-009]
tags: [booking]
level: plumbing
status: active
---
## Given
The availability lookup says the slot is taken.

## When
- pin: fixtures/slot-taken.json

## Then
- node_not_ran: Postgres: Save booking
- node_output_contains: "Is the slot free?" => "false"
```

A non-chat input through the test door:

```
## When
- input: fixtures/form-missing-email.json

## Then
- tool_not_called: create_lead
- reply_contains: "email"
```

A two-step scope:

```
## When
- user: "How much is the haircut?"
- user: "And on Saturday?"

## Then
- [turn 1] reply_matches: /\$\s?\d+/
- [turn 2] tool_called: check_availability
- reply_not_contains: "guaranteed"
```

The last check has no scope, so it must hold in every step.

## Writing good scenarios

- **One failure mode per scenario.** A scenario that checks five things hides which one broke, and one judge per failure mode calibrates better. [hamel-evals-faq]
- **Grade outcomes, not paths.** Prefer "the lead was created" (`tool_called`, `node_output_contains`) over a rigid order of tool calls: agents find valid routes the author did not predict. [anthropic-demystifying-evals]
- **Code before judge.** Anything a regular expression, a node check or a record check can decide belongs in `Then`; keep `Judge` for what needs reading. [hamel-evals-faq]
- **Every `Then` negative is a promise.** `tool_not_called: refund_order` means "in every step". Add a scope only when the situation really changes between steps.
- **Start from real conversations** (anonymized) whenever there are any, and from a hand-written set of dimensions when there are none. Each production failure becomes a scenario that fails first. [hamel-evals-faq] [anthropic-demystifying-evals]
- **Fixtures are data.** Invented names and numbers only; never a real customer message.
