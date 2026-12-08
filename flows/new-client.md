# Flow: new-client

Family: project · Changes n8n: no · Minimum weight: standard · Requires: none (bootstrap flow) · Gate: none · Human approval: none

The common procedure (job lifecycle, dispatch, loops, privacy) is in `orchestrator/PROTOCOL.md`. This file covers only what is specific to onboarding a client.

Preflight runs in discovery mode here: it never blocks, it only reports what exists. This is the flow that turns "a business" into a client folder the other flows can work on.

## When to use

- A business the factory has never worked for: no `clients/<slug>/` folder yet, or a folder with an empty brief.
- The owner has material to hand over (a business description, chat exports, price lists, documents) and wants it turned into a client brief.

## When another flow fits better

- The client already exists and some facts changed: no job is needed, use `/agentfactory:context`.
- The client already has an agent running in n8n that the factory should take over: `adopt`. It creates the client folder itself when it is missing, with a draft brief inferred from the agent. Run `new-client` first only when the owner wants the business interview before looking at any agent.
- The owner wants an agent built and the client is already onboarded: `new-agent`.
- The owner only wants a comparison of options: `decision`.

## What makes this flow different

- **No agent and no gate.** Nothing is built, nothing in n8n changes, and there is no verify stage. The result is the folder `context/`.
- **The brief is the product.** Seven documents in the client's language: business, audience, operations, systems, voice, status, glossary. Every later flow starts by reading all of them.
- **Interview first, inference second.** What the owner handed over is read before any question is asked, and the questions that remain are few, with options where possible. "Not known yet" is a valid answer and is recorded under `unknown`.
- **Inferred means unconfirmed.** A statement the factory inferred ends with `(unconfirmed)`; the file stays `status: draft` until the owner confirms it with their own words.
- **Opportunities are noted, not started.** Anything that looks automatable goes to the queue as a request. No agent is proposed in the middle of onboarding.
- **Anonymized sources.** Material the client handed over is anonymized before it is saved under `context/sources/`: no customer names, phone numbers, e-mail addresses or message text that identifies a person.

## Who runs what

| Stage | Runs |
|---|---|
| preflight | script, driven by the orchestrator |
| understand | `analyst` digests the material; the orchestrator interviews and writes the brief |
| explore | `explorer` inventories the client's n8n |
| learn | orchestrator |

## Required context

Nothing. Preflight only reports what is there. The factory does need an initialized workspace (`workspace init`) and, for the n8n inventory, the connector (see `orchestrator/PROTOCOL.md`, connector check).

## Stages

### Standard

`preflight → understand → explore → learn`

- **preflight** — Discovery mode. If the client folder does not exist, the orchestrator creates it with `agentfactory client init --name "<name>" [--slug S] [--language L]` after asking the owner for the name and the language the brief is written in. It then binds the connector and probes the instance (`n8n bind`, `n8n probe`).
- **understand** — The `analyst` reads whatever the owner handed over and writes `understanding.md`: what the business seems to be, drafts of each brief file under its required headings with inferred statements marked `(unconfirmed)`, contradictions inside the material, and the questions only the owner can answer, ordered by which required section they unlock. The orchestrator then interviews the owner with `knowledge/business/interview-guide.md` and writes the first versions of `business.md`, `audience.md`, `operations.md`, `voice.md`, `status.md` and `glossary.md` from the answers. If the owner has no material, the analyst step is short and the interview carries the stage.
- **explore** — The `explorer` inventories the client's n8n into `impact.md`: the workflows in the client's project or folder (id, name, published or not, trigger kind), the credential types present, the error workflow if any, and which workflows look like agents. It records what it could not open (a workflow the connector cannot reach must be made available to MCP by the owner in n8n). The orchestrator uses the inventory to write `systems.md`: where data lives, channels and their status, credentials present in n8n (types only, never names or secrets), integrations and limits. The orchestrator also records the client's n8n project, folder and shared error workflow in `project.json` with the owner's confirmation, and asks who approves publications (`publish.approvers`); `publish.auto_publish_risks` stays empty unless the owner chooses otherwise. Editing `project.json` is allowed here because no gate follows; in every other flow a change to it fails the gate.
- **learn** — The orchestrator shows each brief file to the owner, runs `agentfactory context touch <key> --confirm` only for the files the owner confirms, and drafts the client's first business rules as `rules/BR-<NNN>-<slug>.md` (`status: proposed` unless the owner stated them as firm), then `agentfactory rules index` and `agentfactory rules check`. Each automation opportunity found goes to the queue with `agentfactory queue add "…" --type new-agent` (or another flow). Last, `agentfactory checkpoint`.

### Full

`preflight → understand → explore → learn`

The same stages as standard. This flow has no changes to weigh, so the script normally answers `standard`; if it ever answers `full`, the orchestrator uses the stronger model for the `analyst` and has the `explorer` group `impact.md` by project folder.

## Gate

Mode `none`: no gate, no verify stage, no exam. The only checks are the preflight report at the start and `rules check` and `scan` at the end (`checkpoint` runs `scan` and refuses to commit while a secret finding exists).

## Reviews

None. The owner's confirmation of each brief file is the review.

## Approval

`none`. The owner's confirmation of the brief files (`context touch --confirm`) is the only approval, and the orchestrator records it only after the owner said so in the conversation.

## Deliverables

- `clients/<slug>/context/`: the seven documents (draft or confirmed), plus anonymized `sources/`.
- `rules/` with the first rules, and a regenerated `INDEX.md`.
- `project.json` with the n8n location and the approvers filled in.
- Queue entries for the opportunities found.
- `understanding.md`, `impact.md` and `learnings.md` in the job folder. There is no `delivery.md`: the folder `context/` is the result.

## Specific exits

- The owner cannot be interviewed now: `needs-info` with the open questions ordered by importance. Whatever was written stays `draft`.
- No connector is available: do the interview, leave `systems.md` partial, say how to connect n8n, and finish when the owner has done it.
- The material contains secrets or personal data: do not copy them into the folder; tell the owner what was left out and why.
- The client turns out to have an agent that already runs: finish the brief, then propose `adopt`.
