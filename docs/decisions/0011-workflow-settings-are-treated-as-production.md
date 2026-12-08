---
id: "0011"
title: "Workflow settings are treated as production"
status: accepted
date: 2026-12-07
---

## Context

A version of a workflow holds nodes, connections and node groups. Its settings (error workflow, caller policy, timeout, timezone, execution order, what is saved) belong to the workflow, and changing them takes effect at once, without a publication. The gate comes after the build, so it is too late to stop a settings change that has already happened to a live agent.

## Decision

On an agent that is not `live`, the builder sets settings freely, since nothing is in production. On a `live` agent, a settings change and any write to a production data table is first described to the owner in plain language by the orchestrator; only after `job approve --scope settings` may the builder make the call, and the guard denies it otherwise. The diff still reports the change (`workflow-settings`) and the gate still classifies it; settings that govern who may call the workflow, how it runs or when it runs are red. If a job that changed settings is later cancelled or blocked, those settings stay changed, and the orchestrator tells the owner exactly what stays.

## Alternatives considered

- **Treat settings as ordinary changes.** They would change production before anyone approved.
- **Forbid settings changes on live agents.** Safe, but several real fixes (an error workflow, a timeout) are settings.
- **Roll settings back automatically on failure.** Appealing, but the factory cannot be sure what the previous value governed in the meantime.

## Consequences

- One extra approval for a change that is sometimes trivial; this is deliberate.
- Whether a settings-only update creates a new draft version is not yet observed (it is among the open facts), so the factory stays on the careful side.
- The rollback flow does not roll settings back, and its `delivery.md` says so.
