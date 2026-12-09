---
id: "0017"
title: "Fixes from the first real client session: what ships and what waits"
status: accepted
date: 2026-12-09
---

## Context

The first real client session ran a full pass of the factory on an adopted agent and left a list of findings. Most were not bugs of one line: several were moves the factory did not have (a manual scenario that nobody could run had no honest answer, a scenario could not be excused, a known-failing scenario failed every unrelated job), and a few came from tests that used a simpler input shape than the real connector's. The owner went through the list and asked for the defects and the missing moves to be fixed, and for what is left to be written down instead of forgotten.

## Decision

**Ships in this change** (each with a test that fails without it; the contract is in `docs/SPEC.md`):

- A manual scenario nobody can run is recorded `not-run` with the owner's reason: not a pass, not a failure; the behavior counts as untested, the risk is red, the gate warns with the reason (§8.2, §8.6).
- A scenario can be `paused` under an accepted decision (`scenarios pause` / `resume`), and a known-failing scenario can be marked under an accepted decision (`debt mark-scenario` / `unmark-scenario`); the gate warns every time and asks to remove the mark when it passes (§5.8, §8.5, §8.6).
- `scenarios check` no longer fails on base coverage that known debt already names; `exam plan` reports red risk with `risk_estimate` when a scenario has no test door.
- `checkpoint --job` takes only what its own job may take and reports `held_back`; `--also` names a held file on purpose (§5.1). The personal-data scan ignores reserved example domains and groups its warnings by file. `queue next --line` lets the owner choose the order. A cut slug does not end in a connecting word.
- A new warning rule `schedule-timezone`: a schedule trigger that fires at clock times needs the workflow's time zone (§8.4). Its tests use the connector's own shapes, including the defaults n8n leaves out of an export.
- The orchestrator answers a question about production from metadata only (§3.1 of the protocol); the architect lists obligations nobody asked for and the orchestrator shows each to the owner; the status of the hooks after a real session is written down.

**Waits** (no code until a second real session shows the need):

- A dedicated command that summarizes executions (by day, hour, status). Today the orchestrator counts the result of `search_workflow_executions` itself, following the recipe in the protocol; a command would make the count repeatable and testable, but it needs the connector's page limits observed first.
- A warning when a job runs on a different plugin version from the one it started on. The plugin was updated under a running job once and the owner of that session chose to keep the old command line to the end; nothing broke, so the warning waits for a second case.
- Confirming that the guard denies a call on Windows. It needs a supervised probe on a throwaway managed workflow (a `publish_workflow` with no job at `deliver`, which must be denied); until it is seen the guard is built, tested and unproven (`hooks/README.md`).

**Not changed, on purpose:** `test_workflow` is not guarded: it runs the draft, never production, and the spec says why in its note on the guard; a plugin update is the owner's to make between jobs; `unresolved` fixtures before build stay a warning by design; `--kind` on `job set-status` already exists; the checkpoint stays per client, not per workspace.

## Alternatives considered

- **Fix only the defects and leave the missing moves.** The next client would hit the same wall: a scenario that cannot run would be removed or weakened by whoever is in a hurry.
- **Let a job pause or excuse its own scenario.** Quick, but it would be the factory grading its own work; both moves need a decision the owner accepted.
- **Hold back other jobs' files by default, with no `--job`.** It would make a plain `checkpoint` silently skip work; without `--job` nothing is held back.
- **Build the executions command and the version-mix warning now.** More surface to test for cases seen once.

## Consequences

- The gate has more warnings, never fewer failures hidden: every excuse stays visible until someone removes it.
- A `paused` or marked scenario is the owner's decision on record, and the diff reports a pause as a retirement (yellow).
- Two jobs of one client can run side by side without one committing the other's unfinished draft.
- The items that wait are written here, so a later session starts from this list and not from memory.
