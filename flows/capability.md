# Flow: capability

Family: build · Changes n8n: yes · Minimum weight: standard · Requires: business, operations, systems, rules, n8n, agent (plus audience and voice when the agent is customer facing) · Gate: by-risk · Human approval: policy

The common procedure is in `orchestrator/PROTOCOL.md`. This file covers only what is specific to adding a capability.

## When to use

An existing agent must be able to do something it cannot do today:

- a new **tool** (look up an order, create a booking, send a quote);
- a new **channel** (the same agent also answers on another messaging app);
- a new **intent** (a kind of question or task it must now handle, with its own path);
- a new **knowledge base** (documents or a table the agent reads to answer).

## When another flow fits better

- The agent does the thing today, but wrongly: `bugfix`.
- The agent does it, and the owner wants it done differently: `enhancement`.
- Only the way it talks changes: `voice`.
- The change is a policy that must hold everywhere: `business-rule`.
- There is no agent yet: `new-agent`.
- The capability needs a schema or bulk data change first: `data-migration`, then this flow.

## What makes this flow different

- **It adds a surface, so it adds risk.** A tool with effect `external` or `irreversible`, a new credential, a new live entry node and any change to the test door are red. A tool that only reads is yellow.
- **Every new tool is declared.** The builder adds it to `ai.tools` with its effect and, when needed, its approval; the description lives in `prompts/tools/<tool_name>.md` and equals the canvas.
- **The exam grows with the capability.** The new behavior gets scenarios before the build; the old scenarios must still pass.
- **The owner supplies what only the owner can.** A new credential is created in n8n by its owner; a new channel needs its own checklist items in `go-live.md`.
- A new channel does not need a second agent: it is a new entry into the same logic, with its own verification (`entry.verify`) and its own tenant handling.
- **Settings on a live agent** change only after a person approved that specific change (`job approve --scope settings`).

## Who runs what

| Stage | Runs |
|---|---|
| preflight | script |
| understand, specify | `analyst` |
| decide (full only) | `architect` |
| explore | `explorer` |
| build | `builder` |
| verify | `tester`, `judge`, then the script |
| review | `workflow-reviewer`, plus lenses as computed below |
| deliver, learn | script and orchestrator |

## Required context

`business`, `operations`, `systems`, `rules`, `n8n` and `agent`; with a customer-facing agent also `audience` and `voice`. A new channel also changes the preflight item `channel`: its checklist must be completed before publication, and `systems.md` is updated.

## Stages

### Standard

`preflight → understand → specify → explore → build → verify → review → deliver → learn`

- **understand** — The request against the brief and the agent's `design.md`: what exactly is new, what it touches, conflicts with rules, what the owner must provide (credentials, documents, contacts), open questions, size and risk estimate.
- **specify** — `spec.md` in plain language plus the scenarios for the new behavior, written as "when the customer asks X, the agent does Y", with what must never happen. The owner confirms them; confirmed scenarios become `active`.
- **explore** — `impact.md`: the nodes, tools, tables, rules and existing scenarios the capability touches, read from the outlines of the start export. For a new channel: the entry nodes, the verification, deduplication and tenant handling that would need a twin.
- **build** — The `builder` adds the capability in the draft, adds its prompt or tool file, updates `agent.json`, keeps declarations true, and reports in `build.md`. It never edits a scenario after the plan is frozen.
- **review** — Lenses as computed in "Reviews".
- **learn** — `design.md`, the brief (`systems.md` for a channel), rules and decisions updated in the same job; `checkpoint`.

### Full

`preflight → understand → decide → specify → explore → build → verify → review → deliver → learn`

The same as standard, with `decide`: the `architect` chooses how the capability fits (a tool or a sub-workflow; one agent or a second; where the data lives; what needs human approval) and writes an ADR when the decision is durable. The script picks full when the risk is red or the change exceeds 25 nodes, which a new tool with an external effect or a new channel usually does. The orchestrator uses the stronger model for the `builder`.

## Gate

Mode `by-risk`, no extra rules. A light exam is enough when the agent is `live` and the risk is green or yellow; red, or an agent that is not yet live, needs the full exam. A new capability is rarely green, so expect the full exam for anything with an external effect, a credential or a new entry.

## Reviews

`workflow` always; `prompt` when a prompt or tool file changed, a tool was added or a model node changed (a new tool always qualifies); `security` when the risk is red; `conversation` when the agent is customer facing, the risk is yellow or red and a test door exists. This flow adds none of its own.

## Approval

`policy`. The agent is published without a person only when the gate passes, the risk is in the client's `publish.auto_publish_risks`, no behavior scenario was skipped, no evidence was imported and no `sub` workflow changed. With the default empty list, the owner approves every publication. First publication of an agent that was never published is a publish-or-hold decision as in `new-agent`.

## Deliverables

- The capability in n8n, published or held.
- Updated `agent.json`, prompt files, `design.md`, scenarios, rules.
- A release and its snapshot; `delivery.md`; `learnings.md`.

## Specific exits

- The capability needs a credential that does not exist: `needs-info --kind owner-step`; the owner creates it in n8n.
- The capability is really a second agent: say so and `job split` or propose `new-agent`.
- A new tool with effect `irreversible` and no approval path: the design must add human approval or the owner signs a waiver recorded as an ADR; the factory does not build it without one.
- The agent has no test door: behavior scenarios are skipped and the risk is red; the owner decides whether this job also adds the door.
- The weight rises mid-job (the gate upgrades it): the stages of the heavier plan that come after the current one are inserted.
