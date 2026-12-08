# Decision

<!-- Written by the architect (the conversation designer in the voice flow, who covers persona, tone, message style and example replies instead of the technical sections). Prefer the simplest thing that works: a model call only where judgment is needed, with routing, thresholds, retries and approvals in fixed logic. Design so that a successful prompt injection does not matter. Write the body in the client's language; keep the headings exactly as they are. -->

## Decision summary
<!-- One paragraph: what will be built or changed, and why this design. -->
_TODO_

## Agent or fixed workflow
<!-- Whether a model is needed at all, and the reason. -->
_TODO_

## Archetype
<!-- customer-chat, internal-assistant, ai-automation or other; for a request that fits none, say so and why. -->
_TODO_

## Pipeline
<!-- The path from entry to result: workflows and their roles, the order of steps, where routing and approvals are fixed logic, the entry checks, and the test door (its kind and how it is protected). -->
_TODO_

## Tools
<!-- Each tool: name, what it does, effect (read, write, external, irreversible), fixed parameters, and approval. -->
_TODO_

## Data and memory
<!-- Tables, stores and memory: what is kept, keyed by what, for how long; how customer identity comes from the channel and never from the model; how the test tenant is kept apart. -->
_TODO_

## Model
<!-- Which model for which step and why; the settings that matter; the fallback. -->
_TODO_

## Handoff
<!-- When and to whom the agent passes the conversation, and how it stays silent afterwards. -->
_TODO_

## Security posture
<!-- What a successful prompt injection could reach, and what limits it: least privilege, fixed parameters, approvals. -->
_TODO_

## Estimated monthly cost
<!-- Model, hosting and channel costs as a range, with the volume assumed and the arithmetic shown. -->
_TODO_

## Alternatives considered
<!-- At least two real alternatives, including doing nothing, and why each was not chosen. -->
_TODO_

## Decision record
<!-- When the choice is durable, the full ADR draft, numbered with the next free id in the client's decisions/ and following decisions/0000-template.md (frontmatter id, title, status: proposed, date, enforced_by; headings Context, Decision, Alternatives considered, Consequences), so it can be filed exactly as written. Otherwise "None needed". -->
_TODO_

## What only the owner can do
<!-- Accounts, credentials, channel setup, payments or approvals that the factory cannot do, each with when it is needed. Write "None" if there are none. -->
_TODO_

## Open points
<!-- What the owner must still confirm before the build. -->
_TODO_
