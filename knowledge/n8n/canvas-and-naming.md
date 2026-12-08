# Canvas and naming

Read this when building or reviewing a workflow's layout and names. The structure check (SPEC §8.4) and `workflow-reviewer` enforce exactly the rules below. Sources were read on 2026-12-07.

## Why it matters

A person opens the workflow at 2 a.m. during an incident, or a new builder opens it in a year. Names, notes and layout are the only documentation guaranteed to travel with the workflow. In an agent the owner runs in production, a note that described a removed behavior and a comment that disagreed with the node it sat beside were both listed as defects: stale notes mislead. [owner-production-agent]

## Rules that come from n8n

These are n8n's rules for templates published in its library, the only official canvas conventions found. We adopt them for client workflows. [n8n-docs-template-guidelines] [n8n-docs-sticky-guidelines]

| Rule | Check |
|---|---|
| Descriptive node names: rename nodes to say what they do ("Find existing contact") | `no-default-names` (warning): no name ending in a bare number, none from the short list of generic names. Sticky notes exempt |
| One overview note, top-left, 100 to 300 words: how it works, setup, optional customization | `overview-note` (warning): at least one note of 100 words or more |
| A note or group per section; n8n requires section notes from four nodes up, each under 50 words, saying the section's purpose rather than listing nodes | `sections-documented` (warning): from 12 nodes, at least two notes or groups |
| Values someone must edit live in one Set node, each explained | reviewer judgment |
| Secrets only in credentials, never in nodes, code, expressions or notes; no pinned sample data or personal data left in the workflow | `no-secrets` (error) |
| Arrange nodes so someone can follow the execution path | see `left-to-right` below |

Warning notes (red) go over a single node and are used sparingly. [n8n-docs-sticky-guidelines]

## Rules that come from the owner's production agent and this factory

n8n gives no naming scheme for integration nodes, no direction for the main path and no rule for tool names. These come from an agent the owner runs in production, and are this factory's convention. [owner-production-agent] [factory-spec] (§18)

- **System prefix on integration nodes.** The name starts with the system it talks to, then the action: "Postgres: Save booking", "Redis: Mark message seen", "Meta: Send text". The prefix groups related nodes and shows at a glance where the workflow touches the outside.
- **Decision nodes are questions.** An IF or Switch is named as the question it answers and ends in a question mark: "Is the message new?", "Is business open?". The two outputs then read as yes and no.
- **Tools are `snake_case` and match the prompt.** The tool node's name is the name the system prompt uses ("create_booking"). A mismatch makes the model call a tool that does not exist. The structure check requires `snake_case` names and descriptions of at least 40 characters (`tools-described`).
- **Main path left to right.** `left-to-right` (warning) allows at most 10% of main connections to run backwards. Where branches fork, give each branch its own lane, ordered top to bottom in the order they must run, because n8n's recommended execution order finishes one branch before starting the next, top to bottom. [n8n-docs-workflow-settings]
- **The agent's sub-nodes sit below it.** Model, memory and tools hang under the agent node, so the main lane stays readable.
- **Notes carry intent and invariants,** not a description of nodes: "Only confirm after the tool returns ok", "Timeout keeps the reservation". Intent is what a later editor must not break.
- **No disabled nodes** left on the canvas (`no-disabled-nodes`): a disabled node is dead code with a live name.

## Review checklist

- [ ] Every node name says what it does; no "HTTP Request1".
- [ ] One overview note, 100 to 300 words, top-left.
- [ ] Each section has a note or group (12 or more nodes: at least two).
- [ ] Integration nodes carry a system prefix; decisions end in "?".
- [ ] Tool names are `snake_case` and appear in the prompt unchanged.
- [ ] Editable values are in one node; nothing secret anywhere.
- [ ] Notes were re-read against the current behavior, not against memory.
- [ ] Lanes are ordered; sub-nodes under the agent.

## Judgment calls

- The structure check counts; `workflow-reviewer` reads. A workflow can pass every count and still be unreadable, and the reviewer reports that only with a concrete failure ("a new editor cannot tell which branch handles complaints").
- An adopted agent will fail several of these on day one. That is debt, shown and never blocking (SPEC §8.5). [factory-spec]
