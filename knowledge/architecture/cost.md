# Cost

Read this when the architect estimates the monthly cost for `decision.md`, when the owner asks "how much will it cost", and when a reviewer compares estimate and reality. Prices are inputs to the formula; they were read on 2026-12-07 and change, so check current pricing before quoting [anthropic-pricing].

## Formula for one conversation or run

For each model call i in the flow:

- `fresh_in` = input tokens not served from cache (new text, tool results, history that changed)
- `cache_write` = input tokens written to cache
- `cache_read` = input tokens read from cache
- `out` = output tokens (includes thinking tokens if used)

```
call_cost = ( fresh_in * P_in
            + cache_write * P_in * W
            + cache_read  * P_in * R
            + out * P_out ) / 1,000,000
```

`P_in` and `P_out` are the model's price per million tokens, `W` is the cache write multiplier (1.25 for a five-minute cache, 2 for one hour), `R` is the read multiplier (a fraction of the input price, 0.1 or lower, depending on the model). Multipliers and prices must be read from the pricing page the day you estimate [anthropic-pricing] [anthropic-prompt-caching].

```
run_cost      = sum of call_cost over all calls in the run
monthly_cost  = run_cost * runs_per_month + fixed_costs
```

## Count the calls and the tokens

- **A tool loop multiplies input:** every iteration resends the system prompt, tool definitions and history. Estimate calls per run (for example, 1 to 4 for a chat turn with tools) and the history length at each [anthropic-multi-agent-research-system] [factory-spec].
- **Tool use adds a fixed system prompt overhead** on the models that insert one (hundreds of tokens per call, per the pricing page) [anthropic-pricing].
- **Tokenizer drift:** newer tokenizers may produce roughly 30 percent more tokens for the same text; count with the provider's token counting rather than by characters [anthropic-pricing].
- **Agents and multi-agent systems cost more than chat:** about four and fifteen times in Anthropic's research system [anthropic-multi-agent-research-system]. Use as a sanity check on the estimate.
- **Side calls count:** moderation screening, routing, image or audio description, summaries [factory-spec].
- **Extras:** web search is billed per thousand searches [anthropic-pricing]. Speech-to-text, message-platform conversation fees and n8n hosting are separate lines; get them from their providers and from `knowledge/channels/`.

## Levers, in order of effect

1. **Prompt caching.** A static prefix (system prompt, tool definitions) read from cache costs a fraction of normal input. It requires an identical prefix and a minimum prefix length that depends on the model; usage fields show whether anything was cached [anthropic-prompt-caching]. See `knowledge/prompting/prompt-caching.md`.
2. **Smaller model for easy steps** [anthropic-choosing-a-model] [anthropic-ticket-routing].
3. **Shorter history and tool outputs** [anthropic-effective-context-engineering] [anthropic-writing-tools-for-agents].
4. **Batch processing** gives a discount for work that can wait, and it stacks with caching; not for live chat [anthropic-pricing].
5. **Effort setting** lowers thinking tokens [anthropic-choosing-a-model].
6. **Fixed logic instead of model calls** for routing, validation and lookups [n8n-playbook-deterministic-ai].

## n8n side

- n8n shows executions but is not described as having a built-in per-execution token and cost view; instrument yourself (log token usage fields from the provider response into a table) or use an external tracing tool [n8n-blog-agent-reliability].
- Execution limits and pricing depend on the owner's plan; read `plans-and-features` in `knowledge/n8n/` and the plan recorded in `agentfactory.json` before assuming volume is free [factory-spec].
- The n8n Anthropic chat model offers a caching option off by default. Whether it saves tokens inside an agent's tool loop should be measured by reading the cache fields in a real run, not assumed [n8n-docs-anthropic-chat-model].

## Worked example (invented numbers)

A small shop's assistant: 600 conversations a month, 6 turns each, each turn one call. Static prefix 3,000 tokens, history averaging 800 tokens, new input 100, output 150. Use a mid-tier model priced at A per million input and B per million output.

- Per turn without caching: input 3,900 times A plus output 150 times B.
- With a cache hit on the prefix: 3,000 at the read rate, 900 at the normal rate.
- Monthly = 3,600 turns times the per-turn cost. Plug in the current A, B, R; then add 20 percent for retries, screening and rework as a margin, and say it is an estimate.

## Reporting

State: assumptions (volume, turns, tokens), prices with the date read, the result as a range, which assumptions move it most, and the check to run after launch: real token usage per conversation against the estimate [factory-spec].

## Checklist

- [ ] Volume and turns per conversation from the brief or marked "assumed".
- [ ] Token counts from a measured sample, not guessed.
- [ ] Prices re-read today, with the date written.
- [ ] Caching, batch and smaller-model options considered.
- [ ] Non-model costs listed.
