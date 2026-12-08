---
id: "0016"
title: "The board is deferred to v0.2; the event log ships now"
status: accepted
date: 2026-12-07
---

## Context

The earlier software factory ships a board, a static page with no server that shows jobs, what waits for the owner and metrics. It is useful, but it is also a surface to design, translate and test, and it can be built from history later as long as the history exists. The first version of this factory has more risk elsewhere: the hooks, the connector facts that are not observed yet, and the exam.

## Decision

Version 0.1 has no board, and `dashboard/` stays empty. What ships is the event log: every entry appended to a job's `history` also appends one line to the client's `events.jsonl`, written when the job is saved, with the actor (`human` for approvals, `agent` otherwise), stage, status and risk; the line that ends a job also carries the job's final record and the counts and exam blocks of its last gate. The board will be a static page with no server, built from that history in v0.2. In v0.1, `status` answers from the CLI.

## Alternatives considered

- **Build the board now.** More to see, but it delays the parts that decide whether the factory is trustworthy.
- **No event log until the board exists.** Simpler, but history cannot be reconstructed afterwards.
- **A separate metrics store.** A second source of truth that can disagree with `job.json`.

## Consequences

- The first real jobs already produce the history the board will use.
- The event format is part of the contract and changes carefully.
- Until v0.2 the owner sees status in the conversation and can read `events.jsonl` or `job show` for detail.
