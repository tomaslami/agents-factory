# Flow: data-migration

Family: maintain · Changes n8n: yes · Minimum weight: full · Requires: systems, n8n, agent · Gate: full · Human approval: always · Post-delivery check: yes

The common procedure is in `orchestrator/PROTOCOL.md`. This file covers only what is specific to schema and data changes.

## When to use

The agent's data has to change shape: a new column or table, a renamed field, a type change, a backfill of existing rows, a bulk correction, a change in what an n8n data table holds. The agent's workflows have to follow.

## When another flow fits better

- The agent only needs to read a different place in a schema that already exists: `enhancement`.
- A single wrong record: the owner fixes it by hand; this flow is for changes of structure or of many records.
- A new capability that needs a new table: `capability` for the capability, and this flow first for the table.
- The question is which database to use: `decision`.

## What makes this flow different

- **Always treated as red.** Any change to a data file (`data/schema.sql`, `data/migrations/`) is a red change, so the weight is full, the security review runs and a person approves.
- **The factory never applies a migration to a client's database on its own.** It writes the forward and the rollback scripts, and applying them is a step the owner does, by running in n8n the `utility` workflow the builder prepared. No role agent executes it in v0.1.
- **Additive first.** The expand-and-contract order: add what is new without removing anything; deploy the workflow that works with both shapes; backfill; only in a later job, once the new version has run, remove the old. This job covers one step of that sequence and says which.
- **A way back is part of the deliverable.** Every forward script has a rollback script, written and read before the forward one is applied.
- **Tests touch only the test tenant.** Scenarios run against test data; reading rows of a client's data table is allowed only for the test tenant, and writes to n8n data tables on a live agent need `job approve --scope settings` first.
- **No customer data in the folder.** Scripts hold structure and rules, never real rows; sample data is invented.

## Who runs what

| Stage | Runs |
|---|---|
| preflight | script |
| understand, specify | `analyst` |
| decide | `architect` |
| explore | `explorer` |
| build | `builder` |
| verify | `tester`, `judge`, then the script |
| review | `workflow-reviewer`, `security-reviewer`, plus lenses as computed below |
| deliver, learn | script and orchestrator |

## Required context

`systems` (where the data lives), `n8n` and `agent`. `systems.md` must say which database holds the data and who administers it.

## Stages

### Full

`preflight → understand → decide → specify → explore → build → verify → review → deliver → learn`

This flow has only the full plan.

- **understand** — The request against `systems.md`, `design.md` and the rules: which data changes, how many records approximately, who depends on it (workflows, tools, prompts that mention fields), and what the owner will do if it goes wrong.
- **decide** — The `architect` picks the strategy: the order of additive steps, whether the workflow runs on both shapes for a while, how the backfill works and how large batches are, how long the old shape stays, and the cost or downtime if any. An ADR when the choice is durable.
- **specify** — `spec.md` with the target schema, the steps of this job, the checks the owner can run on their database after applying (row counts, null counts), and scenarios for the agent's behavior across the change. The owner confirms.
- **explore** — `impact.md`: every node, tool, prompt and scenario that reads or writes the affected data, read from the outlines.
- **build** — The `builder` updates `data/schema.sql`, writes `data/migrations/<NNN>-<slug>.sql` (forward) and `data/migrations/<NNN>-<slug>.down.sql` (rollback), builds a `utility` workflow that applies the forward script when the owner runs it (never published), changes the agent's workflows to work with the new shape, and declares the utility workflow in `agent.json`, binding it with `agentfactory agent bind --agent S --key K --role utility --workflow-id ID` as it does every workflow it creates.
- **verify** — A full exam, then `agentfactory gate`, on the test tenant.
- **review** — `workflow`, `security` (this flow's extra review) and, when they apply, `prompt` and `conversation`. The security reviewer checks that the migration does not widen access and that the rollback script really undoes the forward one.
- **deliver** — Needs the owner's approval first. The order matters: the owner reads both scripts, applies the forward script (additive step) through the utility workflow and confirms the checks from `spec.md` in the conversation; only then is the approval recorded and the new workflow versions published. If the owner asks the factory to apply it, the orchestrator explains that in v0.1 the owner runs the utility workflow in n8n, and walks them through it.
- **learn** — The post-delivery check (below); `design.md`, the brief (`systems.md`) and the rules are updated; the contract step, if any, is queued as its own job (`agentfactory queue add "…" --type data-migration`).

## Gate

Mode `full`, no extra rules: a full exam and the structure check. Risk is red by definition of the change.

## Reviews

`workflow` always; `security` as this flow's extra review; `prompt` when a prompt or tool file changed; `conversation` when the agent is customer facing and has a test door.

## Approval

Always. The owner approves the delivery after the migration has been applied and checked.

## Post-delivery check

In `learn`, the orchestrator looks at production executions since publication (`search_workflow_executions`) and writes what it saw. It also asks the owner to confirm the checks on their database, because the factory cannot read client data.

## Deliverables

- Forward and rollback scripts under `data/migrations/`, an updated `data/schema.sql`, the utility workflow.
- The agent's workflows following the new shape, published after the migration was applied.
- A release and its snapshot, `delivery.md` (with how to go back), `learnings.md`.

## Specific exits

- The owner cannot say who administers the database or has no backup: stop. No migration goes ahead without a way to restore the data; `needs-info`.
- The change cannot be made additive: say so, and show the owner the downtime or risk; the architect's ADR records the owner's choice.
- The owner has not applied the script yet: the job waits in `waiting-human --kind owner-step`.
- The rollback script cannot undo a data loss (a dropped column): the contract step is refused until the owner confirms a backup in the conversation.
- Rolling the workflows back later does not roll data back: `rollback` says so in its `delivery.md`.
