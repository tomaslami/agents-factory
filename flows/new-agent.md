# Flow: new-agent

Family: build · Changes n8n: yes · Minimum weight: full · Requires: business, operations, systems, rules, n8n (plus audience and voice when the agent is customer facing) · Gate: full · Human approval: always

The common procedure is in `orchestrator/PROTOCOL.md`. This file covers what is specific to building an agent from zero, and defines the eleven guided steps the owner sees.

## When to use

The owner wants something that does not exist yet: a chat agent for customers, an assistant for the team, an automation that uses a model to read, classify or write. The client is already onboarded.

## When another flow fits better

- The client is not onboarded yet: `new-client`.
- An agent for this need already exists and runs: `capability` (a new tool, channel, intent or knowledge base) or `enhancement` (different behavior).
- The agent exists in n8n but not in the factory: `adopt`.
- The owner is still choosing between approaches: `decision` first, then come back.
- An agent was built and held, and now needs its first publication: `go-live`.

## What makes this flow different

- **The simplest design wins.** The `architect` decides first whether this needs an agent at all or a fixed workflow does the job, and puts a model call only where judgment is needed; routing, thresholds, retries and approvals stay in fixed logic.
- **The exam is written before the build.** The owner confirms, in plain sentences, what the agent must do when a customer asks for something; those sentences become scenarios that nothing can change after the exam plan is frozen.
- **The factory builds in the draft and publishes nothing to test.** Tests run through the test door on the draft. A workflow goes live only at delivery, on the exact version the gate approved.
- **Some things only a person can do.** Credentials are created in n8n by their owner; channel steps (a number, a verified business, a webhook) are done in the provider's own pages. The factory checks what it can and records the rest in `go-live.md`.
- **Almost always red.** Credentials, live entry nodes, the test door and the first publication of a customer-facing agent are all red changes. Expect the full exam, the `security` review and the owner's approval.
- **Publish or hold.** If the channel checklist is not complete, the agent is built and examined but held; `go-live` publishes it later.
- A request that fits no archetype is still built (archetype `other`, which has no base scenarios). The `architect` says so in `decision.md`, and the orchestrator asks the owner for more explicit confirmations at the stops: each scenario and each tool's effect one by one.

## Who runs what

| Stage | Runs |
|---|---|
| preflight | script |
| understand | `analyst` |
| decide | `architect` |
| specify | `analyst` |
| build | `builder` (the orchestrator uses the stronger model: this flow is `full` weight) |
| verify | `tester`, `judge`, then the script (`agentfactory gate`) |
| review | `workflow-reviewer`, `prompt-reviewer`, `security-reviewer`, and `conversation-qa` when the agent is customer facing and has a test door |
| deliver, learn | script and orchestrator |

## Required context

`business`, `operations`, `systems`, `rules` and `n8n`; with a customer-facing agent also `audience` and `voice`. `rules` needs at least one valid rule file: if the owner has stated none yet, the interview writes the first ones before the job goes on. `agent` is not required: this flow creates the agent (`agent init`, then `job set --agent`).

## Stages

### Full

`preflight → understand → decide → specify → build → verify → review → deliver → learn`

- **preflight** — Rule zero. If anything required is missing, the factory stops and runs the interview.
- **understand** — `understanding.md`: the request restated against the brief, the numbers the owner expects before and after, what is out of scope, when the agent must hand off to a person, how this is done today, conflicts with rules, open questions, and an estimate of size and risk.
- **decide** — `decision.md`: agent or fixed workflow, archetype, the tools with their effect (`read`, `write`, `external`, `irreversible`) and which need human approval, data and memory, model and why, handoff, the test door's kind, the channel, the credential types needed, and the estimated monthly cost with the assumptions behind it. A new ADR when the decision is durable. The design is built so that a successful prompt injection does not matter: fixed-parameter tools, least-privilege data access, customer identity taken from the channel and never from the model, human approval on irreversible actions.
- **specify** — `spec.md` and the scenario files. The `analyst` writes behavior in plain words, covers every base scenario of the archetype (or asks the owner for a waiver recorded as a decision), and writes each scenario as `status: draft`. The orchestrator runs `agentfactory scenarios check --agent S`, presents the scenarios to the owner, and sets the confirmed ones to `active`. Errors (format, grammar, rule links, base coverage) go back to the analyst; unresolved references (a tool or node not declared in `agent.json` yet, a fixture that does not exist yet) are expected before the build and are resolved by it, because `exam plan` refuses a scenario that still has one.
- **build** — The `builder` creates the workflows in the draft, the prompts, the data schema and the test door; fills `agent.json` so every declaration is true; keeps prompt files and canvas equal; gives every `update_workflow` a `versionName`; runs `test_workflow` on the plumbing scenarios; never publishes. It ends by fetching the draft at level `full` so `export take --as draft` works. Parameter names, node versions and SDK syntax come from the connector at build time, never from memory.
- **verify** — `exam plan`, `exam begin`, the `tester` runs the loop `exam next` dictates, `exam end`, `exam transcripts`, the `judge` answers, `exam judge`, then `agentfactory gate`. Plumbing scenarios first, then behavior. On a failure the orchestrator sends the exact reasons back to `build` (`job back --to build --reason "…"`); after the allowed attempts the job is `blocked`.
- **review** — Lenses `workflow` (always), `prompt` and `security` (extra reviews of this flow), `conversation` when the agent is customer facing and has a test door. On `Verdict: changes` the job goes back to `build`.
- **deliver** — Needs the owner's approval first. `agentfactory deliver` answers `publish`, or `hold` when the channel checklist is incomplete. See "Publish or hold" below.
- **learn** — The brief, rules, decisions, `design.md` and scenarios touched are brought up to date; `agentfactory rules index`; the first release exists; `agentfactory checkpoint`. This flow has no post-delivery check, but when the agent went live the orchestrator adds a queue item to look at its first real traffic.

## The eleven guided steps

The owner sees these steps, in the client's language and without jargon, with the current step and the next one always stated. Five of them are stops where the factory waits for a person. A step can send the job back; the factory says so instead of silently redoing work.

| Step | What the owner sees | Stage | Stop |
|---|---|---|---|
| 1 | **Check.** The client is onboarded, n8n is connected, what is missing is named | preflight | |
| 2 | **What it should do.** The expected result as a before-and-after number, what is out of scope, when to hand off to a person, how things work today | understand | |
| 3 | **Proposal.** What the agent will be and do, in plain language, with the estimated monthly cost and what it depends on. The owner agrees, changes or drops it | decide | **stop** |
| 4 | **The exam.** "When the customer asks X, the agent does Y", including the standard cases for this kind of agent. The owner confirms or corrects each | specify | **stop** |
| 5 | **What only you can do.** Credentials to create in n8n and channel steps, one by one; each is verified (`list_credentials`, `n8n probe`, `preflight`) or confirmed by the owner and recorded in `go-live.md` | end of specify | **stop** |
| 6 | **Build.** The factory builds in the draft; nothing is published | build | |
| 7 | **Exam result.** How many situations were tried, which failed and why, in plain language | verify | |
| 8 | **Review findings.** What the reviewers found and what was fixed; anything unresolved is shown | review | |
| 9 | **Try it yourself.** The owner talks to the agent through the test door and says whether it is right | end of review | **stop** |
| 10 | **Publish or hold.** The owner approves; the factory publishes or holds depending on the channel checklist | deliver | **stop** |
| 11 | **What was learned.** The brief and rules updated, the next suggestions queued | learn | |

How the steps map to the plan:

- Step 5 sits between `specify` and `build`, before the stage advances, so the job does not hold the draft while it waits for the owner. If a credential type is missing, the job stays in `specify` as `needs-info --kind owner-step`.
- Step 9 sits at the end of `review`, after every lens passed and before the approval. If the owner finds a problem, the orchestrator records it and sends the job back to `build`. If the agent has no test door (an automation with no customer), the owner instead walks through a sample execution in n8n's editor; the behavior scenarios were then skipped, which the exam report and the risk say plainly.
- Step 10 is `job approve`, recorded only when the owner says so in the conversation, followed by `deliver`.
- The stops for a person are steps 3, 4, 5, 9 and 10. Steps 1 and 2 stop only when something required is missing.

## Publish or hold

This flow reaches `deliver` on an agent that was never published. The result depends on the preflight item `channel` (`go-live.md` is `confirmed` and has no unchecked item):

- **Publish.** The channel checklist is complete. The orchestrator calls `publish_workflow` once per workflow `deliver` lists, in the order `error`, `sub`, `main`, always with the listed `versionId`, fetches each workflow again, and runs `agentfactory deliver record <id>`. A release is written; the agent becomes `live`.
- **Hold.** The checklist is incomplete. `agentfactory deliver hold <id>` writes a release of kind `held` with its snapshot and sets the agent to `ready`. The owner is told exactly which checklist items remain; `go-live` publishes later.

## Gate

Mode `full`, no extra rules: a full exam of every active scenario is required, plus the structure check. The first publication of a customer-facing agent and a skipped behavior exam both count as red. Settings on an agent that is not `live` are set freely by the builder; nothing is in production yet.

## Reviews

`workflow` always; `prompt` and `security` as extra reviews; `conversation` when the agent is customer facing and has a test door. A prompt review is always needed because a new agent has a new prompt.

## Approval

Always. The owner approves the delivery whether it ends in publication or in a hold, and only in the conversation.

## Deliverables

- Workflows in n8n: published, or held in the draft.
- The agent folder: `agent.json`, `design.md`, `go-live.md`, `prompts/`, `data/`, `tests/`, a release (kind `release` or `held`) and its snapshot.
- Rules and ADRs created along the way.
- `delivery.md` and `learnings.md`.

## Specific exits

- The architect finds that a fixed workflow does the job: say so, and build it as an automation (`ai-automation` with no model, or `other`) only if the owner agrees.
- A required credential type is missing in n8n: `needs-info --kind owner-step`; the owner creates it in n8n and the factory re-probes.
- The channel needs an approval from the provider that takes days: build and hold; this is normal.
- The owner does not confirm the scenarios: the job stays in `specify` as `waiting-human --kind exam`; the factory does not build against an exam the owner has not read.
- The request is really two agents: `job split`.
- Attempts exhausted: `blocked` with the last reasons; what was built stays in the draft, unpublished.
