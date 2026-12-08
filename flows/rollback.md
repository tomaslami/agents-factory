# Flow: rollback

Family: fix · Changes n8n: yes · Minimum weight: fast · Requires: n8n, agent · Gate: restore (rule `draft-equals-snapshot`) · Human approval: always · Post-delivery check: yes

The common procedure is in `orchestrator/PROTOCOL.md`. This file covers only what is specific to returning production to an earlier release.

This is the fast lane: no specification, no exploration, no review stage, no exam. Its safety comes from a single deterministic check (the draft is byte-for-byte the content of an earlier release) and from a person approving the publication.

## When to use

The newest release of an agent is doing harm and the owner wants production back to a version that was known to work: a prompt change that makes replies worse, a node change that breaks a path, a release that should not have gone out.

## When another flow fits better

- The problem is a small, understood defect and a fix is as quick as an undo: `bugfix`.
- Production is failing in a way nobody understands yet: `incident` (and consider a rollback as the mitigation it recommends).
- The agent was never published or has only one release: there is nothing to go back to (see "Specific exits").
- The owner wants to compare releases without changing anything: `review`.

## What makes this flow different

- **n8n has no one-click rollback and keeps version history for a limited time.** The factory keeps its own snapshots: every release has the exports of every workflow and a copy of `agent.json`. A rollback restores the draft to that snapshot, either with `restore_workflow_version` when n8n still holds that version, or by rebuilding the draft from the snapshot file.
- **The gate has one rule.** `draft-equals-snapshot`: every draft export has the content hash of that workflow's snapshot in the release named in `rollback.json`. No exam runs, because the content is something that already passed its exam once.
- **Structure findings are reported, and only `prompts-match-files` can fail.** An older release may have structure problems the newer one fixed; that is not a reason to refuse an emergency return.
- **What does not roll back is said out loud.** Scenario files are not rolled back, and neither are workflow settings or data. The job's `delivery.md` states exactly what that leaves inconsistent (for example scenarios for a behavior the old release does not have).
- **A person always approves**, even at night, even when the owner is in a hurry.
- Unpublished changes in the draft are lost when the draft is restored. If `dirty_draft` is not empty, the orchestrator says so and asks before anything else.

## Who runs what

| Stage | Runs |
|---|---|
| preflight | script |
| understand | `analyst` |
| build | `builder` |
| verify | script only (`agentfactory gate`): no role agent runs in `restore` mode |
| deliver | script and orchestrator |
| learn | orchestrator |

## Required context

`n8n` and `agent`. The agent must have at least two releases in `releases.jsonl`, or one release that is not the current state.

## Stages

### Fast, standard and full

`preflight → understand → build → verify → deliver → learn`

The plan is the same at every weight, and the script keeps it.

- **understand** — `understanding.md` says what is wrong in production now, since which release, which release to return to and why that one (by default the one before the last), what the old release does differently in plain words, what will not roll back (settings, data, scenarios, anything customers already received), and what the owner should expect afterwards. The orchestrator then confirms the choice with the owner and, once they agree, runs `agentfactory rollback plan --job <id> [--release N]` to write `rollback.json` before advancing.
- **build** — The `builder` restores the draft of every non-utility workflow of the agent to the snapshot: with `restore_workflow_version` where n8n still has the version, otherwise by rebuilding the draft from the snapshot export through `update_workflow` (with a `versionName` such as "Rollback to release N"). It then runs `agentfactory rollback files --job <id>` to restore `agent.json` and the prompt files from the snapshot, and `agentfactory prompts check --job <id>`. It touches nothing else, and fetches the draft at level `full` at the end so that `export take --as draft` works.
- **verify** — `agentfactory gate` in `restore` mode. Pass means every draft equals the snapshot. Structure findings are listed.
- **deliver** — Needs the owner's approval first. `agentfactory deliver` answers `publish` for the workflows whose gated content differs from what is published, in the order `error`, `sub`, `main`; the orchestrator publishes exactly those versions and runs `agentfactory deliver record <id>`, which writes a release of kind `rollback` with `returns_to: <n>` and its snapshot.
- **learn** — The post-delivery check (below); `delivery.md` already lists what stays inconsistent, and `learnings.md` says why the bad release was bad. A follow-up job to fix the underlying problem is queued (`agentfactory queue add "…" --type bugfix`). `checkpoint`.

## Gate

Mode `restore`: no exam. The rule `draft-equals-snapshot` must hold. Structure findings are reported; only `prompts-match-files` can fail.

## Reviews

None: this plan has no review stage.

## Approval

Always. The owner approves the publication, in the conversation, after being told what returns and what does not.

## Post-delivery check

In `learn` the orchestrator looks at the production executions since the publication (`search_workflow_executions`) and writes what it saw: whether the harm stopped. With no traffic yet, it queues an item to look again.

## Deliverables

- Production on the earlier version, with a release of kind `rollback`.
- `delivery.md` listing what the rollback left inconsistent; `learnings.md`; a queued follow-up.

## Specific exits

- The agent has no earlier release, or n8n has lost the version and no snapshot exists: stop. A rollback needs a snapshot. Offer `bugfix`, or pausing the trigger in n8n, which is a manual step outside this flow.
- The chosen release's snapshot has a workflow that no longer exists in n8n (deleted or archived): `blocked`, and tell the owner exactly which one.
- The gate fails (`draft-equals-snapshot`): something differs from the snapshot, usually an edit made in n8n during the job. Back to `build` with the reasons; when the attempts are exhausted the job is `blocked`.
- Settings or data were changed by the bad release: say so in `delivery.md`; a settings change on a live agent still needs `job approve --scope settings`, and belongs in its own job.
