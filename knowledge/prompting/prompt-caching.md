# Prompt caching

Read this when the builder or architect structures an agent's prompt for lower cost and latency, or a reviewer asks "is caching working". Numbers (minimum lengths, multipliers) were read on 2026-12-07 and change by model; check the documentation for the model you use. Sources read 2026-12-07.

## How it works

- The request is read in order: tool definitions, system prompt, then messages. A cache hit needs an identical prefix up to the cache breakpoint; any change before the breakpoint is a miss [anthropic-prompt-caching].
- Place the breakpoint on the last block that stays identical between requests. Variable content (time, customer record, current state) goes after it [anthropic-prompt-caching].
- There is a minimum cacheable length that depends on the model (from several hundred to a few thousand tokens at the time of reading). A short prompt below it is silently not cached [anthropic-prompt-caching].
- A cache lasts a few minutes by default and is refreshed each time it is used; a longer option exists at a higher write price. Writes cost more than normal input, reads cost a small fraction [anthropic-prompt-caching].
- Usage fields report cache reads, cache writes and uncached input. If both cache fields are zero, nothing was cached [anthropic-prompt-caching].

## Design rules for an agent

1. **Keep the system prompt static.** No timestamps, ids or per-customer text in it. A prompt built from expressions per message defeats caching and is harder to review [owner-production-agent] [factory-spec].
2. **Per-turn context goes in the user message after a separator,** for example date, the customer's record, current state. Strip it from stored memory after the turn [owner-production-agent].
3. **Keep tools identical and in the same order** between calls. Changing tool definitions invalidates the cache from the start [anthropic-prompt-caching].
4. **Do not change tool choice, effort or thinking settings between requests** in the same conversation; those changes invalidate cached messages [anthropic-define-tools] [anthropic-prompting-haiku-5-5] [anthropic-prompt-caching].
5. **Do not edit earlier turns.** Memory that rewrites old messages breaks the prefix [anthropic-prompt-caching].
6. **Date handling:** render today's date once at conversation start; if the day changes later, add it to the newest turn instead of altering the system prompt [anthropic-prompting-haiku-5-5].
7. **Long, stable reference text** (a policy, a catalog summary) belongs before the breakpoint, if it is stable for days; if it changes hourly, put it after [anthropic-prompt-caching].

## In n8n

- The Anthropic chat model node exposes a prompt caching option, off by default, with a short and a long duration; it caches system prompt, tool definitions and conversation history [n8n-docs-anthropic-chat-model]. The page states no plan requirement; it does not say how caching behaves inside an agent's tool loop.
- **Measure, do not assume.** Run a conversation with several tool calls and read the cache fields in the response or in the execution data. If reads stay at zero, check prefix stability and minimum length first, then try a different structure or accept the cost [anthropic-prompt-caching] [factory-spec].
- If the node version available to the owner lacks the option, the fallback is lower cost by other levers (`cost.md`): shorter prompt, smaller model, fewer iterations [factory-spec]. Option names and availability come from `get_node_types`.

## When it pays

- High: a long static prompt plus tool definitions and many turns per conversation.
- Low: very short prompts, rare conversations (the cache expires between turns), or prompts that change every call.
- Estimate with the formula in `cost.md`; do not promise a savings figure before measuring.

## Mistakes to look for in review

- A timestamp or run id at the top of the system prompt.
- A changing list of tools by stage without a plan for the cache cost. Restricting tools per stage is good for safety; accept the cache miss or group stages [n8n-blog-reliable-agents] [anthropic-prompt-caching].
- Memory trimming that cuts the beginning of the conversation each turn, moving the prefix every time [anthropic-prompt-caching].
- Images or attachments added or removed in the middle of a conversation [anthropic-prompt-caching].

## Checklist

- [ ] System prompt fully static.
- [ ] Per-turn context after a separator, stripped from memory.
- [ ] Tools stable; effort and tool-choice constant.
- [ ] Prefix above the model's minimum length.
- [ ] Cache read count checked in a real multi-turn test.
