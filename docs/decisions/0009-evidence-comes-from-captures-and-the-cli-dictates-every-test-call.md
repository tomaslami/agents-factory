---
id: "0009"
title: "Evidence comes from captures, and the CLI dictates every test call"
status: accepted
date: 2026-12-07
---

## Context

An exam is only worth something if the agent that built the change cannot influence it. If a role agent runs the tests and reports the outcome, the result is its own account. If it chooses which calls to make, it can pick the ones that pass. Copying a hundred-node workflow or a long execution through a model also corrupts it.

## Decision

Scenarios are frozen when the exam plan is written, and the builder cannot edit them afterwards. `exam next` answers with the next call to make, complete with its input; the `tester` makes exactly that call, waits, fetches the execution and runs `exam record`. The CLI finds the capture of the dictated call, checks that the execution belongs to the workflow that call named and was not used before, and builds the evidence itself. Nothing in an evidence file is copied from a role agent's text. Exports are made from captures too, and a capture also tells the CLI who made a call (`agent_type`), which the gate uses to attribute draft changes to the builder.

## Alternatives considered

- **The tester reports results.** Simple, but unverifiable.
- **The CLI calls n8n itself.** Strong evidence, but contradicts ADR 0007.
- **The role agent saves what it fetched.** A model would be copying data it can truncate or alter.

## Consequences

- The recorder hook is load-bearing; a large result may be truncated, which is why `captures import` exists and why the gate reports how much evidence was imported (imported evidence blocks auto-publication).
- Edits made in the n8n editor are not captured, so the gate and the exam ask for a fresh read of the draft's version id where it matters.
- The tester is simple and replaceable: it follows instructions and has no judgment to get wrong.
