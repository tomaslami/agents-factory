---
id: "0015"
title: "One draft, one job"
status: accepted
date: 2026-12-07
---

## Context

An n8n workflow has a single draft. Two jobs that edit it at once would overwrite each other, and the second job's exam would examine a mixture. Unlike code in git, there are no branches to isolate work, and no merge to reconcile it afterwards.

## Decision

In a flow that changes n8n, a job holds the draft of its agent from the moment it enters `build` (or `verify` in a plan with no `build`) until it leaves `deliver` or reaches a terminal status. Entering is refused (exit 2) while another job holds the draft of the same agent. Jobs of different agents may overlap. A workflow whose draft holds unpublished changes at the start of a job is dirty: the CLI lists it in `dirty_draft` and the orchestrator asks the owner what those changes are before going on. A job's gated version id is what is published, so an edit made to the draft after the gate does not go live and shows up as a dirty draft in the next job.

## Alternatives considered

- **Several jobs per agent in parallel.** Faster, but the exam of one would run on the changes of another.
- **A copy of the workflow per job.** Isolation, but copies share credentials and triggers, duplicate webhook paths and have to be merged by hand.
- **No rule, only care.** It fails the first time the owner edits in the editor while a job runs.

## Consequences

- A second request for the same agent waits, which the owner sees in `status`.
- Edits made by hand in n8n are not prevented; the gate's fresh-read check and the attribution step catch them.
- The rule is simple enough to be enforced in the state script and explained in one sentence.
