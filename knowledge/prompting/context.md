# Context

Read this when the architect or builder decides what an agent sees on each turn: how much history, which documents, which tool outputs. Use it when an agent gets slower, more expensive, forgetful or confused in long conversations. Sources read 2026-12-07.

## Principles

- **Context is finite and attention degrades as it fills.** Give the model the smallest set of high-signal information that gets the job done [anthropic-effective-context-engineering].
- **More text is not more accuracy.** Token usage explained most of the variance in one Anthropic research benchmark, but that is for open-ended research; for a customer chat, long irrelevant context hurts instruction following [anthropic-multi-agent-research-system] [anthropic-effective-context-engineering].
- **Just in time.** Keep identifiers (a customer id, a document name) and let the agent fetch details with a tool when needed, instead of loading everything up front. Mix both: a small always-present core and on-demand lookups [anthropic-effective-context-engineering].
- **Fresh over remembered.** For facts that change (stock, status), call the source each time [n8n-blog-complex-agent-patterns].

## What goes where

| Item | Placement |
|---|---|
| Role, rules, voice, handoff | Static system prompt |
| Current date, customer record, state flags | User turn, after a separator, per turn |
| Large reference documents | Retrieval or a tool; for very long documents ask the model to quote the relevant passage first, then answer [anthropic-reduce-hallucinations] |
| Conversation history | A short window, per-user session key |
| Tool results | Trimmed to what is needed |

Details on prompt structure are in `system-prompt.md` and cache effects in `prompt-caching.md`.

## Keeping conversations healthy

- **Window the history.** Keep the most recent turns; for long ones, summarize the early part or write notes to the data store and read them back [anthropic-effective-context-engineering].
- **Trim tool output.** Return few fields, with a "short or detailed" choice if needed, and truncate with a hint on how to narrow [anthropic-writing-tools-for-agents].
- **Strip per-turn injection** from stored memory so it does not pile up [owner-production-agent].
- **Pass context explicitly between agents or sub-workflows.** A sub-workflow does not inherit a conversation; send a short summary and identifiers [n8n-blog-complex-agent-patterns]. Splitting agents is a context tool: a focused agent has a smaller context, at the cost of tokens and coordination [anthropic-multi-agent-research-system].
- **Handoff to a person** carries a short summary (what the customer wants, what was tried, what is unresolved) plus identifiers, not the entire transcript [twilio-handoff-context].
- **Do not put customer text where the model reads it as an instruction.** Untrusted content should be marked as such and its source stated [anthropic-mitigate-jailbreaks].
- **Normalize inputs.** Voice notes become text, images become a described placeholder, and unreadable input becomes a stated placeholder so the model does not guess [owner-production-agent].
- **Speech-to-text hints:** a short list of domain vocabulary improves transcripts of names and products [owner-production-agent].

## Long-running work

For tasks beyond a single conversation, use external notes (a record per customer, a status table) and let the agent re-read them. This is memory outside the window [anthropic-effective-context-engineering]. See `knowledge/architecture/data-and-memory.md` for retention.

## Signs of a context problem

- The agent forgets a rule stated in the system prompt after many turns (rules too far back, prompt too long, history too large).
- Costs grow with each turn (history unbounded).
- It repeats questions the customer already answered (memory key wrong or window too short).
- It quotes stale prices (facts held in prompt or old history).

For each, the test is to replay a long conversation from the scenario set and compare against a short one [anthropic-develop-tests].

## Checklist

- [ ] Static prefix separated from per-turn context.
- [ ] History window and summarizing rule written.
- [ ] Tool outputs trimmed; large data by lookup.
- [ ] Handoff summary designed.
- [ ] Long-conversation test included in scenarios.
