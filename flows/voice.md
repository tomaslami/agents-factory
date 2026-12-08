# Flow: voice

Family: build · Changes n8n: yes · Minimum weight: standard · Requires: business, audience, n8n, agent · Gate: by-risk · Human approval: policy

The common procedure is in `orchestrator/PROTOCOL.md`. This file covers only what is specific to persona, tone and message style.

## When to use

The owner wants the agent to sound different, or to sound right for the first time: a warmer tone, formal address, shorter messages, no emoji, a persona with a name, the vocabulary of the business, how it greets and closes, how it apologizes.

## When another flow fits better

- The agent says something false or forbidden: `bugfix`.
- The agent must follow a policy ("never promise a delivery date"): `business-rule`.
- The agent must do something new or do it differently: `capability` or `enhancement`.
- Who the audience is and how they write has changed: update the brief first with `/agentfactory:context`, then come back.

## What makes this flow different

- **A designer decides, not a builder.** The `conversation-designer` writes the voice from the brief: persona, tone, vocabulary, what the agent always and never does, example replies. The owner approves the examples before anything is built.
- **Voice is verified with conversations.** Scenarios here lean on `Judge` questions ("does the reply address the customer formally?") and on simple checks (`reply_not_matches` for forbidden words, `replies_count`). The `judge` answers from transcripts with clean context, and the `conversation-qa` lens plays difficult customers through the test door.
- **Voice must not change behavior.** The change is in the prompt (a yellow change) and sometimes in a message template; scenarios about facts, handoff and promises stay as they are and must still pass.
- **The brief follows.** `voice.md` is updated in the same job so that the next job starts from what is true.
- A voice is only as good as the examples. Real replies the client already likes are better than invented ones, anonymized before they are saved under `context/sources/`.

## Who runs what

| Stage | Runs |
|---|---|
| preflight | script |
| understand, specify | `analyst` |
| decide | `conversation-designer` (not the architect) |
| explore (full only) | `explorer` |
| build | `builder` |
| verify | `tester`, `judge`, then the script |
| review | `workflow-reviewer`, `prompt-reviewer`, `conversation-qa` |
| deliver, learn | script and orchestrator |

## Required context

`business`, `audience`, `n8n` and `agent`. `voice` is not required because this flow defines it; `operations` is not required unless the voice changes how handoff messages are worded.

## Stages

### Standard

`preflight → understand → decide → specify → build → verify → review → deliver → learn`

- **understand** — What the owner wants, in the owner's words, and what the audience is like (from `audience.md`); what the agent sounds like today, read from the prompt files and from `voice.md`; conflicts with rules; open questions.
- **decide** — The `conversation-designer` writes `decision.md`: persona, tone, vocabulary, always and never, greeting and closing, message length, how it handles anger, apology and not knowing, and at least five example replies for situations that matter. The orchestrator shows the examples to the owner in the client's language and waits for approval or corrections.
- **specify** — The `analyst` writes `spec.md` and the scenarios: what must sound different, what must not change. Owner confirms; confirmed scenarios become `active`.
- **build** — The `builder` changes the prompt file and the matching node parameter, plus any fixed message template the voice touches, and updates `agent.json` if a declaration moved. `prompts check` must pass.
- **review** — `workflow` (always), `prompt` and `conversation` (this flow's extra reviews). The `prompt-reviewer` reads the system prompt with clean context for contradictions between the old rules and the new voice.
- **learn** — `voice.md` and, when it helps, `glossary.md` are updated and confirmed with the owner; the examples that worked become scenarios or stay as voice examples; `checkpoint`.

### Full

`preflight → understand → decide → specify → explore → build → verify → review → deliver → learn`

The same as standard, plus `explore`: the `explorer` lists every place a message is written or templated (prompt, fixed messages in nodes, handoff texts, error replies), so the voice does not change in one place only. The script picks full when the risk is red or more than 25 nodes change, for example when many fixed messages live in nodes.

## Gate

Mode `by-risk`, no extra rules. A light exam suffices on a live agent with green or yellow risk (prompt files are yellow); otherwise a full exam. If the agent has no test door, behavior scenarios are skipped, the risk becomes red and the `conversation` lens is dropped, so a voice change on such an agent is not verified.

## Reviews

`workflow` always; `prompt` and `conversation` as extra reviews; `security` when the risk is red.

## Approval

`policy`. The owner has already approved the example replies in `decide`; the delivery approval follows the client's `publish.auto_publish_risks`, which is empty by default.

## Deliverables

- The voice live in the agent, published or held.
- `voice.md` updated; new scenarios; a release and its snapshot; `delivery.md`; `learnings.md`.

## Specific exits

- The owner cannot say how the agent should sound: offer three example replies in different tones and ask which is closest. If still unsure, `needs-info`.
- The agent has no test door: say that tone cannot be verified, and propose a `capability` job to add the door first.
- The new voice contradicts a rule or the brief (for example informal address for a client whose brief says formal): stop and show the conflict.
- Judge questions are `uncalibrated`: the gate lists them as warnings; the owner labels some runs so agreement can be measured.
