# The test door

Read this when building or reviewing an agent's test door: the `architect` when choosing the kind, the `builder` when wiring it, `security-reviewer` and `workflow-reviewer` when judging it, the `tester` when a run misbehaves. A test door is the agent's own entry for tests: same contract as the real channel, sends captured, writes to a test tenant. It is declared in `agent.json` → `test_door`. Without one there are no behavior runs. Sources were read on 2026-12-07. [factory-spec] (§1, §5.7)

## Why a trigger with no address outside n8n is the default

The door skips the channel's signature check on purpose, because a test cannot sign as the platform. Anything that runs the agent without verification is a way to spend model tokens, probe prompts and write data. In the owner's production agent a webhook that was unsigned and unauthenticated meant anyone who found the URL could post forged messages, burn tokens, create contacts and trigger sends. [owner-production-agent] Therefore the door of a published workflow must not be usable from outside the factory (SPEC §5.7): no public address by default, authentication on the trigger otherwise. `test_door.protection` says how; `security-reviewer` verifies it.

The best protection is not to have an address at all. A chat trigger with public availability off is reachable only through n8n's own chat interface; leave it off while building and never switch it on for the door. [n8n-docs-chat-trigger] The factory's default is therefore a chat-kind door, even when the real channel is a webhook, whenever the payload can travel as text.

## The three kinds (`test_door.input`)

| Kind | Door trigger | When | Protection to declare |
|---|---|---|---|
| `chat` | Chat trigger | Conversational agents, including those whose real channel is a messaging webhook | Public availability off: no URL outside n8n. Allowed origins and authentication do not matter while it is off |
| `webhook` | Webhook trigger | The agent's input is a structured event that cannot be carried as chat text | An address exists once published, so the rule of SPEC §5.7 applies in full: the trigger must require authentication. Choose one of the authentication options the node offers today (ask the connector for the node's current options), add an IP allowlist where it is available (a blank allowlist allows every caller), and use a path nobody else knows; state exactly how in `protection`. If that cannot be guaranteed, use a chat door or make the scenarios `manual`. Prefer a chat door when you can [n8n-docs-webhook-node] [factory-spec] (§5.7) |
| `form` | Form trigger | The agent starts from a submitted form | Instance-login authentication: logged-out visitors are redirected and unauthenticated submissions get 401. Basic auth or none leaves the form public [n8n-docs-form-trigger] |

The production URL of a webhook or form trigger exists only while the workflow is published; a test URL exists only while the editor listens. The CLI drives the door through the connector, in manual mode, naming the trigger node (an option whose minimum instance version is in `plans-and-features.md`) so the guard hook can check it is the declared door. [factory-spec] (§14.2) [n8n-docs-webhook-common-issues]

## The envelope (SPEC §8.2)

Every behavior step sends one JSON object:

- `{ "user": "<synthetic id>", "text": "<message>" }` for a `user:` step;
- `{ "user": "<synthetic id>", "payload": <file content> }` for an `input:` step.

The synthetic id is `t-` plus 10 hex characters, new for each run and the same for every step of that run, so every run has a fresh customer with fresh memory.

How it travels depends on the kind: `chat`, as a JSON string in the chat input; `webhook`, as the body of a POST; `form`, as the form data. The door's first node parses the envelope and builds the agent's **internal message shape**, with the test tenant. Build that conversion once, at the same contract point the real channel uses (`knowledge/n8n/webhooks.md`, "One internal contract"), so the agent cannot tell the door from the channel. [factory-spec] (§8.2) [owner-production-agent]

## Isolation: three pieces

1. **Gates before every live-only node.** A decision node named as a question ("Is this a test?") routes test runs one way and live runs the other. Each gate is declared in `test_door.gates` with the output index test runs take.
2. **`live_only_nodes`.** Every node that reaches the real world on the live path (send to the platform, message a person, a production-only write) is listed. The structure check follows the door's trigger, leaving each gate only through its test output, and fails if any live-only node is reachable (`test-door-isolates`).
3. **A capture node.** The test output of each send gate goes to a node that writes the reply to its output instead of sending it, so evidence can read the `reply_field`. The capture node must be reachable from the door.

Also required (`test-door-present`): the declared nodes exist, `protection` is not empty, and the test tenant differs from the live tenant value in `entry.tenant`. [factory-spec] (§8.4)

## Test tenant and data

- The door writes only to the test tenant. Reading client data tables is allowed only for the test tenant. [factory-spec] (§9.3)
- Memory and conversation state are keyed by the synthetic user, so no test touches a real customer's history.
- Tools with effect `write` must write to test-tenant rows; tools with effect `external` or `irreversible` must either hit a sandbox, sit behind a gate, or have their scenarios marked `manual`. Otherwise a test sends a real email or charges a real card. [factory-spec] (§5.7, §8.3)
- Test rows are recognizable by the `t-` prefix; clean them up periodically (a factory habit, not a platform rule).

## What the door does not test

It starts after verification and deduplication, so it cannot test them. Write those as plumbing scenarios from the live trigger with pinned data (`base-scenarios.md`). It also cannot test alerts or the channel's own windows. [factory-spec] (§8.2)

## Changing a door is red

Changes to the trigger, gates, live-only list or capture node, or to their declarations, are red risk: a mistake here either blinds the exam or exposes production. Never weaken the door to make a scenario pass. [factory-spec] (§8.3, §12)
