---
id: "0003"
title: "Context before action: preflight is rule zero"
status: accepted
date: 2026-12-07
---

## Context

Work done without understanding the business is expensive in quiet ways: an agent that promises what the business does not offer, a fix that breaks an unwritten rule, a scenario that guesses who the customer is. When a role agent hits a gap it fills it with something plausible. Asking at the moment a gap appears scatters the interview across jobs, and a role agent's contract (one file, one line back) leaves it no room to ask.

## Decision

Every flow begins with `preflight`, a script that inspects the client against the flow's `requires` in `flows/flows.json` (and `requires_if_customer_facing`). When a required item is missing or partial, the flow stops, the owner is told exactly what is missing, and the orchestrator runs the business interview. Items that are only `draft` or `stale` produce warnings and questions, not a block. "Not known yet" is a valid answer, recorded under `unknown`. The bootstrap flows, `new-client` and `adopt`, run preflight in discovery mode, which never blocks.

## Alternatives considered

- **Warn and proceed.** No friction, but warnings are ignored and the cost comes back as rework.
- **Ask lazily.** Each role agent asks when it meets a gap. Interviews fragment, repeat per job and leave no durable result.
- **A one-time setup wizard.** Fine on day one, but the business changes while the files do not.
- **Infer everything and never interview.** Fast, but who pays, what is out of scope and what is non-negotiable are not in n8n, and guesses would be treated as facts.

## Consequences

- Every job starts from the same minimum shared understanding.
- The owner is interviewed once and later asked only "is this still true?" when a file goes stale (`review_after_days`).
- First use has friction: there is an interview before the first job.
- Preflight checks that sections have content, not that the content is true; the owner's confirmation guards against low-effort answers.
- Required headings are an exact-text contract that scripts and templates share.
