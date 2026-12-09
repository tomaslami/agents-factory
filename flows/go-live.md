# Flow: go-live

Family: ship · Changes n8n: yes · Minimum weight: full · Requires: business, operations, rules, n8n, agent, scenarios, credentials, channel (plus audience, voice and test-door when the agent is customer facing) · Gate: full (rule `no-workflow-changes`) · Human approval: always · Post-delivery check: yes

The common procedure is in `orchestrator/PROTOCOL.md`. This file covers only what is specific to the first publication of an agent that was built and held.

## When to use

An agent was built, examined and reviewed, and then held: its workflows exist in n8n as a draft and its release is of kind `held`. The owner has now finished what was missing, usually the channel steps, and wants it live.

## When another flow fits better

- The agent was never built: `new-agent` (which can also publish at its own end when everything is ready).
- The agent is already live and needs a change: the flow for that change.
- The agent is live and misbehaves: `bugfix`, `incident` or `rollback`.
- The draft needs changes before it can go live: a `bugfix` or `enhancement` job first (see "Specific exits").

## What makes this flow different

- **It builds nothing.** There is no `build` stage. The draft must be exactly what was held: the gate rule `no-workflow-changes` fails if any draft-changing call was made during the job or if the draft differs from its start export.
- **It is a checklist, then a full exam on the untouched draft, then a publication.** The checklist is `go-live.md`: the channel steps a person completes, the alert path, the handoff contacts. The exam is the full exam, run once more on the version that will be published, because time has passed since it was held.
- **Customer-facing agents need the test door.** A customer-facing agent must have one for this flow to run; without it the preflight item `test-door` is missing and the job does not start.
- **Everything the factory cannot verify, the owner confirms.** Items such as "the phone number is verified in the provider's pages" are confirmed by the owner in the conversation and recorded in `go-live.md`, which is only marked `confirmed` when no item is left unchecked.
- **When the gate fails the job is blocked**, because this flow has no `build` stage to send it back to. A fix job is opened instead.

## Who runs what

| Stage | Runs |
|---|---|
| preflight | script |
| understand | `analyst` |
| verify | `tester`, `judge`, then the script |
| review | `security-reviewer` |
| deliver | script and orchestrator |
| learn | orchestrator, which also makes the post-delivery check |

## Required context

`business`, `operations`, `rules`, `n8n`, `agent`, `scenarios`, `credentials` (every credential type the agent needs exists in n8n) and `channel` (`go-live.md` is confirmed with no unchecked item). For a customer-facing agent also `audience`, `voice` and `test-door`.

## Stages

### Full

`preflight → understand → verify → review → deliver → learn`

This flow has only the full plan.

- **preflight** — Rule zero. The expected missing item is `channel`; the orchestrator walks the owner through the unchecked items of `go-live.md`, one by one, in the client's language: what to do, where, how it will be verified. Each verified or confirmed item is recorded in `go-live.md` by the orchestrator, which sets `status: confirmed` when none is left. Then `n8n probe` and `preflight` run again.
- **understand** — `understanding.md` from the `analyst`: what has changed since the release was held (time, brief, rules), whether the handoff contacts and hours are still true, whether alerts reach a person (the error workflow is set and the owner receives its messages), the base scenarios still `active`, the debt, and any difference between `agent.json` and the draft. The `dirty_draft` list is checked here: unpublished changes that are not the held release's content stop the job.
- **verify** — A full exam of every active scenario on the untouched draft, then `agentfactory gate`. The structure check runs; new errors fail it, known debt does not. A customer-facing first publication is red by definition.
- **review** — `security` (this flow's extra review) and the lenses the gate computes, always including `workflow`; with a test door and a customer-facing agent at yellow or red, also `conversation` and, when prompts differ from the last gated state, `prompt`.
- **deliver** — Needs the owner's approval first. `agentfactory deliver` answers `publish`, or `hold` again if `channel` is no longer `present`. The orchestrator publishes each listed workflow, in the order `error`, `sub`, `main`, with the listed `versionId`, fetches them again, and runs `agentfactory deliver record <id>`. The agent becomes `live` with a release of kind `release`.
- **learn** — The post-delivery check (below); `design.md` and the brief's `status.md` say what is live today; `agentfactory checkpoint`.

## Gate

Mode `full` with the rule `no-workflow-changes`: a full exam of every active scenario is required, and no change to the draft is allowed since the job began.

## Reviews

`security` as the extra review; `workflow` always; `prompt` and `conversation` as the gate computes them.

## Approval

Always, in the conversation, after the owner has seen the exam result, the review findings and the checklist.

## Post-delivery check

In `learn` the orchestrator looks at production executions since publication (`search_workflow_executions`) and writes what it saw. A newly live customer channel often has no traffic for a while: then it adds a queue item to look again.

## Deliverables

- The agent live, with a release and its snapshot.
- `go-live.md` confirmed, `delivery.md`, `learnings.md`, the post-delivery check.

## Specific exits

- The gate fails (a scenario fails, a structure error is new, the draft changed): the job is set `blocked` with the exact reasons, and a fix job is queued (`agentfactory queue add "…" --type bugfix` or `enhancement`). A blocked job still holds the agent's draft, so cancel this job (`agentfactory job set-status <id> cancelled --reason "Fix job <id> replaces it"`) before the fix job enters build. The fix job reaches deliver on an agent that was never published, so its own delivery publishes the agent when the channel checklist is complete, or holds it again; only then does `go-live` start again.
- The owner cannot complete a checklist item: the job waits in `needs-info --kind owner-step`; nothing is published.
- An edit in n8n during the job: `no-workflow-changes` fails; start again from a fresh start export.
- The agent turns out to have been published already: `record` and nothing else; tell the owner.
