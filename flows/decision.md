# Flow: decision

Family: decide · Changes n8n: no · Minimum weight: standard · Requires: business · Gate: none · Human approval: none

The common procedure is in `orchestrator/PROTOCOL.md`. This file covers only what is specific to recording a decision.

## When to use

The owner has a real choice to make and wants it examined and kept: one agent or two; a model call or fixed logic; which messaging channel first; build it in n8n or buy a tool; whether a rule should be hard-coded or left to the prompt; whether to keep a client's data in n8n tables or in an external database. The result is a written decision, with the alternatives and the reasons, that later jobs will read.

## When another flow fits better

- The choice is made and the owner wants it built: `new-agent`, `capability` or `enhancement`.
- The owner wants to add a business rule: `business-rule`.
- The owner wants an audit of what exists: `review`.
- The question is a fact about the business, not a choice: `/agentfactory:context`.

## What makes this flow different

- **It changes nothing.** No agent, workflow or file outside the client's `decisions/` folder is touched, and nothing in n8n.
- **The architect compares; the owner decides.** The `architect` lays out options with their costs, risks and what each would mean for this client at this size and stage. It recommends one, and the owner may choose another.
- **The simplest thing that works is the baseline.** Every comparison includes "do nothing" and "a fixed workflow with no model".
- **The record is the product.** The decision is filed as an ADR in the client's `decisions/`, with `enforced_by` pointing at the scenarios or structure rules that make it true when there are any.
- Numbers of `decisions/<NNNN>-<slug>.md` start at 0001; `0000-template` is a template and never a real entry.

## Who runs what

| Stage | Runs |
|---|---|
| preflight | script |
| understand | `analyst` |
| decide | `architect`, which may read from the connector |
| learn | orchestrator |

## Required context

`business`. Nothing else is required; the question may need more, and the orchestrator asks.

## Stages

### Standard and full

`preflight → understand → decide → learn`

The plan is the same at both weights.

- **understand** — `understanding.md` states the question in one sentence, what is already decided, the constraints from the brief and the rules, who is affected, what a good answer must achieve, and what is not known.
- **decide** — The `architect` writes `decision.md`: the options with advantages, drawbacks, rough monthly cost and effort, the recommendation, every obligation the choice puts on someone that nobody asked for (marked `(not asked for)`), and the ADR in final form with the headings Context, Decision, Alternatives considered, Consequences. The orchestrator presents the options to the owner in the client's language and records which one the owner chose and why, in the owner's words.
- **learn** — The orchestrator files the ADR as `decisions/<NNNN>-<slug>.md` (`status: accepted` only when the owner chose; `proposed` if the owner wants to think), updates the brief or rules the decision implies, and queues the work it opens with `agentfactory queue add "…" --type <flow>`. Last, `agentfactory checkpoint`.

## Gate

Mode `none`: no gate, no exam. The checks are the ADR's format (frontmatter and required headings) and `agentfactory scan` at checkpoint.

## Reviews

None.

## Approval

None required by the flow. The owner's own choice is the decision; the orchestrator never marks an ADR `accepted` without the owner having chosen.

## Deliverables

- `decision.md` in the job folder, and the ADR in `clients/<slug>/decisions/`.
- Queue entries for the work the decision opens; `learnings.md`.

## Specific exits

- The owner cannot decide: the ADR is filed as `proposed` with the open points, and the job ends. It does not guess.
- The decision conflicts with an existing ADR: say so; the new one marks the old one `superseded` only with the owner's agreement.
- The question turns out to be several: split with `job split`.
- A key fact is unknown and is cheap to learn: `needs-info`, and name the fact.
