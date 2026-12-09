# Flow: upgrade

Family: maintain · Changes n8n: yes · Minimum weight: standard · Requires: systems, n8n, agent, scenarios · Gate: full · Human approval: always

The common procedure is in `orchestrator/PROTOCOL.md`. This file covers only what is specific to model, node-version and external API changes.

## When to use

Something the agent stands on is changing and the agent must move with it:

- the language model: a newer version, a different size, a different provider;
- a node: a newer type version, a replacement for a node that is being retired;
- an external API the agent calls: a new version, a changed field, a retirement notice;
- n8n itself, when the owner has upgraded the instance and some nodes behave differently.

## When another flow fits better

- The owner wants different behavior: `enhancement`.
- The owner is choosing between two models or providers and has not decided: `decision`, then come back.
- Something broke after n8n changed and customers are affected now: `incident`.
- The change is a new tool or channel: `capability`.

## What makes this flow different

- **Same behavior, different parts.** The aim is that the agent behaves as before on the new model or version, so the existing scenarios are the measure. Scenarios stay as they are; if a scenario must change because the new model cannot do what the old one did, the owner is told which expectation is being given up.
- **Full exam always.** The mode is `full`, whatever the risk. A model change can move behavior everywhere, so a light exam is not enough.
- **A person always approves.** There is no policy path.
- **Cost and speed change too.** The `understanding.md` states the expected change in cost per conversation and in response time, using `knowledge/architecture/cost.md` and `knowledge/architecture/model-selection.md`, and says what the owner pays or saves.
- **Parameter names and versions are asked live.** The builder reads the current node types and parameters from the connector at build time; the plugin stores no node data.
- **Model-related declarations are yellow.** Changes to `ai.model_nodes`, a node's type version and prompts are yellow; a credential swap (a new provider) is red.
- **Settings on a live agent** change only after a person approved that specific change (`job approve --scope settings`).

## Who runs what

| Stage | Runs |
|---|---|
| preflight | script |
| understand | `analyst` |
| explore | `explorer` |
| build | `builder` |
| verify | `tester`, `judge`, then the script |
| review | `workflow-reviewer`, `prompt-reviewer`, plus lenses as computed below |
| deliver, learn | script and orchestrator |

## Required context

`systems`, `n8n`, `agent` and `scenarios`. `systems.md` states which providers and integrations the agent depends on and their limits.

## Stages

### Standard and full

`preflight → understand → explore → build → verify → review → deliver → learn`

The plan is the same at both weights. The script picks full on red risk (for instance a new provider with a new credential) or more than 25 changed nodes, and the orchestrator then uses the stronger model for the `builder`.

- **understand** — What is changing, from where the owner knows it (a deprecation notice, a price change, a feature the new version offers), the deadline if any, what the agent depends on, the expected change in cost and speed, conflicts with rules (for example a rule that names a specific provider), and open questions.
- **explore** — `impact.md`: every node of the affected type or model, every prompt written for the old model (instructions that were workarounds for it), every scenario that exercises the affected path, and what the connector says about the new versions.
- **build** — The `builder` changes the nodes and parameters, adapts the prompts only as far as the new model needs (and says so in `build.md`), and keeps declarations true. It never loosens a scenario, a threshold or a check to get to green.
- **review** — `workflow` (always) and `prompt` (this flow's extra review), plus the lenses computed below. The `prompt-reviewer` reads the prompt with clean context for workarounds that no longer apply and instructions the new model reads differently.
- **learn** — `design.md` records the model and versions in use and why; the brief's `systems.md` is updated; assumptions in the client's own files that named the old model or version are corrected; `checkpoint`.

## Gate

Mode `full`, no extra rules: a full exam, the structure check, and every `Judge` answer. Judge calibration warnings are listed.

## Reviews

`workflow` always; `prompt` as the extra review (and also when a prompt or model changed, which is the case); `security` when the risk is red; `conversation` when the agent is customer facing, the risk is yellow or red and a test door exists.

## Approval

Always. The owner approves with the exam result, the cost change and any given-up expectation in front of them.

## Deliverables

- The upgraded workflows, published.
- An updated `design.md`; a release and its snapshot; `delivery.md` with cost and speed before and after; `learnings.md`.

## Specific exits

- The new model fails scenarios that cannot be met without loosening them: stop and show the owner; `decision` between staying and changing the expectation.
- The retirement date is near and the exam keeps failing: tell the owner the date and the options; do not skip the exam.
- The change needs new credentials: `needs-info --kind owner-step`; the owner creates them in n8n.
- The agent has no scenarios: this flow requires them; write them first (an `enhancement` job that only adds scenarios).
