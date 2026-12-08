# Flow: adopt

Family: project · Changes n8n: no · Minimum weight: full · Requires: none (bootstrap flow) · Gate: audit (rule `no-workflow-changes`) · Human approval: always

The common procedure is in `orchestrator/PROTOCOL.md`. This file covers only what is specific to adopting an agent that already runs.

Preflight runs in discovery mode here: it never blocks, it only reports what exists. This is the flow that turns an agent built outside the factory into one the factory can work on.

## When to use

- An AI agent or automation already exists in n8n, built by the owner or someone else, and the owner wants the factory to maintain it from now on.
- Run it once per agent, and again after a long gap or a big manual change in n8n that makes the folder wrong.

## When another flow fits better

- Nothing exists yet: `new-agent`.
- The agent is already in the factory and only some facts changed: `/agentfactory:context`, or a change flow.
- The owner wants to know what is wrong with an agent that is already adopted: `review`.
- The owner wants to onboard the business without looking at any agent yet: `new-client`.
- The owner wants a missing test door, alerts or channel checklist added: that is a change, so a job of its own after adoption (see "Specific exits").

## What makes this flow different

- **It reads, documents and audits; it never changes n8n.** The gate refuses any draft-changing or settings-changing call during the job (`no-workflow-changes`), and the builder here writes the agent folder only.
- **The client folder may not exist yet.** In that case the orchestrator creates it first (`client init`) and writes a draft brief inferred from the agent, every inferred statement marked `(unconfirmed)`.
- **Discovered, not invented.** Every finding names the workflow and node that prove it. The factory tells the owner what it found and asks only what n8n cannot say.
- **Debt is recorded honestly.** Structure errors found in the published version are written to `debt.json` by the CLI: shown always, never blocking later jobs, shrinking as jobs fix them.
- **Release 1 is the baseline.** `deliver record` writes release 1 with kind `adopted` and a snapshot of the live exports. Every later diff and every rollback starts from it.
- **No test door.** An adopted customer-facing agent has none. Its behavior scenarios cannot run yet (the exam skips them), and the first change job for it is the one that adds the door.
- **Prompts leave the canvas.** The system prompt and tool descriptions are extracted into `prompts/` so they can be reviewed and versioned; from now on those files are the source of truth.

## Who runs what

| Stage | Runs |
|---|---|
| preflight | script, driven by the orchestrator (client, connector) |
| explore | `explorer`: fetch duty (then the orchestrator runs `agent init`, `agent bind`, `job set --agent`), then the discovery inventory |
| understand | `analyst`, then the orchestrator interviews the owner |
| specify | `analyst`: draft rules and draft scenarios |
| build | `builder`: the agent folder only |
| verify | script only (`agentfactory gate`): no role agent runs in `audit` mode |
| review | `workflow-reviewer`, `prompt-reviewer`, `security-reviewer` |
| deliver, learn | script and orchestrator |

## Required context

Nothing is required. Preflight reports which brief files exist and which are missing; they are drafted from the agent and the interview during this flow.

## Stages

### Full

`preflight → explore → understand → specify → build → verify → review → deliver → learn`

This flow has only the full plan, because it always reads everything the agent is made of.

- **preflight** — Discovery mode. If the client folder is missing, `client init`. The orchestrator binds the connector, probes the instance, and asks the owner which workflows make up the agent (by name or id): the main workflow, its sub-workflows, its error workflow, utilities. A workflow the connector cannot open must be made available to MCP by the owner in n8n.
- **explore** — First the binding (`orchestrator/PROTOCOL.md` §6): the `explorer` does the fetch duty, finding the workflows by the names or ids the owner gave (`search_workflows`, then `get_workflow_details` at level `full` for each, and `get_workflow_version` for the published version when it differs from the draft). The orchestrator then proposes the archetype (`customer-chat`, `internal-assistant`, `ai-automation`, `other`), runs `agentfactory agent init --slug S --name N --archetype A`, binds each workflow with `agentfactory agent bind --agent S --key K --role R --workflow-id ID`, attaches the agent with `agentfactory job set <id> --agent S`, and runs `export take --as start` and `export outline`. Then the explorer writes `impact.md` as a discovery inventory from the outlines: nodes by canvas section, entry points and how they are verified, tools with their effect, the model and memory, where prompts live, the data stores, how handoff to a person works, the settings, what is published versus draft, a summary of recent production executions, and what it could not read. It records configuration by node and parameter name, never a credential or a customer's data.
- **understand** — The `analyst` turns `impact.md` into `understanding.md`: what the agent does in plain words, drafts of each brief file under its required headings with inferred statements marked `(unconfirmed)`, and the questions only the owner can answer. The orchestrator then interviews the owner with `knowledge/business/interview-guide.md`, leading with the inferred draft ("From the prompt and the tools this looks like a sales assistant for property inquiries; is that right?"), and writes the client's brief files as `status: draft`, `source: inferred` or `mixed`. If `dirty_draft` is not empty, the owner says first what those unpublished changes are.
- **specify** — The `analyst` writes `spec.md`, which is a description of today's behavior rather than a plan, and the files that go with it: draft rules (`rules/BR-<NNN>-<slug>.md`, `status: proposed`, each citing the prompt section or node where it lives) and draft scenarios (`tests/SC-<NNN>-<slug>.md`, `status: draft`), including the archetype's base scenarios. The spec lists which base ids are covered and which are not. The rule files start from `rules/BR-000-template.md`. Nothing is `active` until the owner confirms it; the orchestrator then sets it and runs `agentfactory rules index`.
- **build** — The `builder` writes only inside the agent folder and touches nothing in n8n. It fills `agent.json` (workflows, `ai` declarations with their pointers, `entry`, `credentials_required`, `customer_facing`, `channels`; `test_door` is `null`), writes `design.md` (pipeline, model, tools, data, memory, handoff), and extracts prompts and tool descriptions with `agentfactory prompts sync --agent S --from-export <live export>`. `go-live.md` is filled from what is known. It runs `agentfactory prompts check` before reporting. The declarations are read from what the connector returned and what the export shows, never from memory or from the node names alone.
- **verify** — `agentfactory gate` in `audit` mode, no exam. The structure check runs on the live export of every published workflow (on the draft when a workflow is unpublished) and no finding fails the gate: the findings are the audit. Risk stays `unknown`. The only rule that can fail is `no-workflow-changes`.
- **review** — Lenses `workflow`, `prompt` and `security`. Because this is an audit flow, a recorded verdict of either kind is enough to move on: the findings are the deliverable. `workflow-reviewer` also checks that the declarations in `agent.json` are truthful. The orchestrator consolidates the findings into `review-report.md` (`stages/review.md`) and summarizes them for the owner in plain language.
- **deliver** — Allowed only after the owner's approval, recorded with `agentfactory job approve <id> --by NAME` when the owner said so. `agentfactory deliver` answers `record`. `agentfactory deliver record <id>` writes release 1 (kind `adopted`, snapshot of the live exports), sets `adopted: true`, `status: live` and the published versions in `agent.json`, and writes `debt.json` from the structure errors of the published version. When the adopted workflow is not published, no release is written and the agent stays `draft`.
- **learn** — `agentfactory context touch <key> --confirm` for each brief file the owner confirmed; `rules index` and `rules check`; every finding worth its own job goes to the queue with `agentfactory queue add "…" --type <flow>` (a missing test door is usually a `capability`); `agentfactory checkpoint`.

## Gate

Mode `audit` with the rule `no-workflow-changes`: no capture of a draft-changing or settings-changing call exists for the agent's workflows during the job, and every draft export has the hash of its start export. No exam runs. Steps of the gate that judge change (diff, attribution, risk) are skipped, which is why risk stays `unknown`.

## Reviews

`workflow` always, plus `prompt` and `security` as this flow's extra reviews. The `conversation` lens does not run: there is no test door and no behavior to exercise.

## Approval

Always. The owner's approval is their review of what the factory wrote and of the audit findings. It is recorded only when the owner says so in the conversation.

## Deliverables

- `clients/<slug>/agents/<agent>/`: `agent.json`, `design.md`, `go-live.md`, `prompts/`, draft rules and scenarios, release 1 and its snapshot, `debt.json`.
- A client brief at least in draft.
- `review-report.md` with the audit findings; `delivery.md` listing every file written and every statement still unconfirmed; `learnings.md`; queue entries for the findings.

## Specific exits

- The owner is not available for the interview: `needs-info` with the open questions ordered by importance.
- The workflow and the owner disagree (for example the owner says the agent hands off to a person and no node does): record both and ask which is true; never choose silently.
- The workflow is not published: continue; the agent stays `draft` and no release is written.
- A customer-facing agent with no test door: deliver anyway, and tell the owner plainly that every later change will skip behavior scenarios, which makes it red, until a job adds the door.
- The structure check finds many errors: that is expected. They become debt, not a reason to stop.
- Someone edits the workflow in n8n while the job runs: the gate fails `no-workflow-changes`. Take a fresh start export and rerun the job; do not paper over it.
