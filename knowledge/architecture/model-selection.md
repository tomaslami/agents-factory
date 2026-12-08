# Model selection

Read this when the architect picks the model (and effort) for an agent or a step, and when a reviewer questions a model choice. Model names and prices change often. Names below were read on 2026-12-07; check current pricing and the model list before deciding (the pricing page itself says to check the vendor's pricing page for current prices) [anthropic-pricing].

## Criteria, not names

Choose by these, in order [anthropic-choosing-a-model]:

1. **Capability needed:** does the step need deep reasoning over messy input, or only classification, extraction or short replies?
2. **Latency:** a chat reply on a messaging channel should feel prompt; background automations can be slower.
3. **Cost at the expected volume:** see `cost.md`.
4. **Effort setting:** tuning effort is often a better lever than switching models; higher effort buys quality at the price of speed and tokens [anthropic-choosing-a-model] [anthropic-prompting-haiku-5-5].
5. **Instruction following under pressure** (long conversations, hostile users): a stronger model or higher effort when rules must hold for the whole conversation [anthropic-prompting-haiku-5-5].

## Process

- Start from one end: efficiency-first (smallest tier) and move up if tests fail, or capability-first (largest tier) and move down once tests pass. Both are valid; pick the one that matches the risk [anthropic-choosing-a-model] [openai-practical-guide-agents].
- A good evaluation set is the most important step. Build benchmark cases from real conversations before comparing models (`knowledge/testing/strategy.md`) [anthropic-choosing-a-model] [anthropic-develop-tests].
- Compare on the criteria that matter to the client: policy compliance, tone, tool use correctness, cost and latency, not general benchmarks [anthropic-develop-tests].
- Split by step when it pays: a small fast model for routing and screening, a stronger one for the customer-facing answer or a hard decision [anthropic-choosing-a-model] [anthropic-ticket-routing].

## Names read on 2026-12-07 (verify before use)

| Tier | Model | Role it is described for | Input / output per million tokens |
|---|---|---|---|
| Lowest cost and latency | Haiku 5.5 | Simple tasks, routing, screening | 0.10 / 0.50 USD |
| General production | Sonnet 5.5 | Most production workloads | 2 / 10 USD |
| Complex work | Opus 5.5 | Most complex tasks | 4 / 20 USD |
| Highest price | Fable 5.2 | Not described on the pricing page; see the selection guide | 8 / 40 USD |

Source for tier descriptions and prices: [anthropic-pricing]; for the selection criteria and defaults: [anthropic-choosing-a-model]. Prices exclude batch and cache effects (see `cost.md`). Haiku 5.5 prompts longer than 100 thousand tokens are priced higher on that page.

## Tool and effort cautions read on 2026-12-07

- Forcing a tool call through the tool-choice setting is rejected on some recent models; use automatic tool choice with strict tool use or structured output instead. Check the current docs for the model you pick [anthropic-define-tools].
- Changing effort or tool choice between requests can invalidate cached prefixes, so fix them per agent [anthropic-prompt-caching] [anthropic-prompting-haiku-5-5].
- Prefill of the assistant turn is not supported on newer models; use instructions or structured output [anthropic-reduce-prompt-leak].
- Handle a refusal stop reason in the workflow: retrying usually refuses again, so route to a person or a fallback reply [anthropic-prompting-haiku-5-5].
- Give the model today's date at the start of the conversation; keep the system prompt and tools identical afterwards [anthropic-prompting-haiku-5-5].

## In n8n

Which providers and models the chat-model nodes list, and which options they expose (for example prompt caching), is answered by `search_nodes` and `get_node_types` on the connector. The Anthropic chat model page documents a prompt caching option, disabled by default, and its model list can lag behind current models [n8n-docs-anthropic-chat-model]. If the node does not list the model you need, the fallback is an HTTP call to the provider or a different supported model; record the reason in `decision.md` [factory-spec].

## Record in decision.md

Model and effort per step, why that tier, the test that supports it, the monthly cost estimate and the date the prices were read [factory-spec].

## Checklist

- [ ] Criteria ranked, not a name picked by habit.
- [ ] At least one realistic test run on the chosen tier, with a lower tier tried if risk allows.
- [ ] Fallback if the model is deprecated or unavailable.
- [ ] Prices and names re-read within the current job.
