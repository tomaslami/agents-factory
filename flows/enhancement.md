# Flow: enhancement

Family: build · Changes n8n: yes · Minimum weight: fast · Requires: business, operations, rules, n8n, agent (plus audience and voice when the agent is customer facing) · Gate: by-risk · Human approval: policy

The common procedure is in `orchestrator/PROTOCOL.md`. This file covers only what is specific to changing behavior that already exists.

## When to use

The agent works as built, and the owner wants it to work differently: new opening hours, a different handoff time, a shorter reply for one question, a new field captured in an existing step, another threshold. There is current behavior to compare with, so the spec is the **delta**: from this to that.

## When another flow fits better

- The agent does something wrong by its own rules: `bugfix`.
- The agent must be able to do something new (a tool, a channel, an intent, a knowledge base): `capability`.
- The change is a policy that must hold everywhere, such as "never quote prices outside business hours": `business-rule`.
- Only persona, tone or message style: `voice`.
- Same behavior on a cleaner structure: `refactor`.
- A new model, node version or external API: `upgrade`.
- A schema change or a bulk correction of stored data: `data-migration`.

## What makes this flow different

- **The delta is the spec.** The current behavior is read from the agent's `design.md`, prompts and scenarios, never assumed.
- **It scales hardest of any flow.** Changing the text in an approved configuration node is `fast`: no spec, no explore, no review. Changing how a prompt routes between tools is `standard`. Touching an external or irreversible tool, or an entry node, is red and therefore `full`.
- **A scenario that encodes the old behavior must change with it.** Changing or removing a scenario is a yellow change, and a scenario left with fewer checks is yellow too, so the owner is told which old expectations are being replaced and why.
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

`business`, `operations`, `rules`, `n8n` and `agent`; with a customer-facing agent also `audience` and `voice`. `systems` is not required unless the change touches an integration.

## Stages

### Fast

`preflight → understand → build → verify → deliver → learn`

For a green change of at most 5 nodes and 3 files, typically a value in a configuration node the `risk-map.json` marks green.

- **understand** — `understanding.md` is the whole spec: the delta in one or two sentences, where it lives, which existing scenario already covers it and still holds, and an honest estimate. If an existing scenario must change, this is not a fast job: create it as standard.
- **build** — The `builder` makes the change and updates the files it touches.
- **verify** — The gate: a light exam on a live agent. No review stage exists in this plan; if the gate finds the change is bigger than green, it upgrades the weight and inserts the stages of the heavier plan that come after verify, which includes `review`.
- **learn** — The brief and `design.md` are corrected if they described the old behavior.

### Standard

`preflight → understand → specify → explore → build → verify → review → deliver → learn`

- **understand** — The request as a delta against current behavior, conflicts with rules, open questions, size and risk.
- **specify** — `spec.md` as "currently X; after this, Y", plus scenarios that pin the new behavior and, where the old expectations disappear, the scenario changes listed explicitly. The owner confirms; confirmed scenarios become `active`.
- **explore** — `impact.md`: the nodes, prompt sections and tools involved, the rules and scenarios that mention them.
- **build** — As in fast, on the larger change, with `build.md` recording what changed and why.
- **review** — Lenses as computed below.
- **learn** — Brief, rules, `design.md` and scenarios updated.

### Full

`preflight → understand → decide → specify → explore → build → verify → review → deliver → learn`

The same as standard, with `decide`: the `architect` records how the change fits the design and an ADR when it is durable. Chosen by the script on red risk or more than 25 changed nodes. The orchestrator uses the stronger model for the `builder`.

## Gate

Mode `by-risk`, no extra rules. A light exam suffices when the agent is `live` and the risk is green or yellow; otherwise a full exam. A light exam runs the scenarios tagged `smoke`, those whose tag is in the job's `areas`, and those this job added or changed. The orchestrator sets `areas` with `agentfactory job set <id> --areas a,b`.

## Reviews

`workflow` always; `prompt` when a prompt or tool file changed, a tool was added or removed, or a model node changed; `security` when the risk is red; `conversation` when the agent is customer facing, the risk is yellow or red and a test door exists. No extras. In the fast plan there is no review stage.

## Approval

`policy`: published without a person only when the gate passes and the risk is in the client's `publish.auto_publish_risks`, with no skipped behavior scenario, no imported evidence and no changed `sub` workflow. With the default empty list the owner approves every publication, which for a fast change is one sentence.

## Deliverables

- The change, published (or held, if the agent was never published and its channel checklist is incomplete).
- Updated files, a release and its snapshot, `delivery.md`, `learnings.md`.

## Specific exits

- The owner cannot say what the new behavior should be: `needs-info`; or `decision` when the question is which option.
- The "enhancement" is really a new capability or a policy: reroute, and say why.
- A dirty draft at the start: the owner says what those unpublished changes are before anything else.
- The gate fails: back to `build` with the exact reasons, until attempts are exhausted and the job is `blocked`.
