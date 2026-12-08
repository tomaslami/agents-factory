# Agent or fixed workflow

Read this when the architect decides, for the `decision.md` of a job, whether a request needs an AI agent, a chain, or a plain workflow with no model. The rule of the factory: the simplest thing that works, and a model call only where judgment is needed [factory-spec] (SPEC §12). Sources read 2026-12-07.

## Decide in this order

1. **Can fixed logic do it?** If the inputs are structured and the rules can be written down, use a workflow with no model. A deterministic solution is the right answer more often than people expect [openai-practical-guide-agents] [anthropic-building-effective-agents].
2. **Is it one language step?** Classify, extract, summarize or rewrite in a single pass, with no tools and no conversation memory, is a chain or a single model call inside a workflow [n8n-docs-agents-vs-chains]. Add examples and retrieved context before adding autonomy [anthropic-building-effective-agents].
3. **Is a fixed sequence of model steps enough?** Chaining, routing, parallel checks and generate-then-review are workflows; the code decides the path [anthropic-building-effective-agents].
4. **Only then an agent:** the model must choose among tools or steps at run time, the path cannot be predicted, and the conversation needs memory [n8n-docs-agents-vs-chains] [anthropic-building-effective-agents].

An agent is warranted when at least one holds: judgment on exceptions (for example a refund decision), rules too tangled to maintain, or heavy reliance on unstructured language [openai-practical-guide-agents].

## Keep fixed what must be fixed

Routing on known categories, validation, math, thresholds, retries, approvals and sending are fixed logic. The model interprets language and writes text [n8n-playbook-deterministic-ai]. Where a hard rule can be checked in code (a forbidden word, a required disclosure, a length limit) check it in code after the model, not only in the prompt [owner-production-agent].

## How many agents

- **One agent first.** Maximize a single agent with a few distinct tools before splitting [openai-practical-guide-agents].
- **Split when:** the prompt is full of conditional branches, tools overlap and are confused, one input is ambiguous across domains, tasks need different models, or one context window would overflow. Past that, a router or a manager with focused agents [openai-practical-guide-agents] [n8n-blog-complex-agent-patterns].
- **Cost of splitting is real.** In Anthropic's research system an agent used about four times and a multi-agent system about fifteen times the tokens of a chat; shared context and many dependencies make multi-agent a poor fit [anthropic-multi-agent-research-system]. n8n's own estimate is 10 to 20 times [n8n-blog-complex-agent-patterns]. Treat these as order-of-magnitude warnings.
- **Workflow size:** stay flat for three to five linear steps; split into sub-workflows past roughly 15 to 20 nodes or when logic repeats [n8n-blog-complex-agent-patterns]. Node-level details come from `get_workflow_best_practices` and `search_nodes` on the connector.

## Frameworks and abstraction

Add layers only when needed; they hide prompts and responses and make debugging harder [anthropic-building-effective-agents]. In this factory the n8n canvas is the implementation, so prefer visible nodes and a prompt in one place [factory-spec].

## Archetype fit

- Customer-facing conversation: `archetypes/customer-chat.md`.
- Staff-facing helper on company data: `archetypes/internal-assistant.md`.
- No human conversation, input in and result out: `archetypes/ai-automation.md`.
- Any of them may be a plain workflow if step 1 or 2 succeeds; say so in `decision.md` and explain why no agent [factory-spec].

## Questions the decision must answer

- Which steps need judgment, and what happens when the model is wrong?
- Which actions are irreversible, and which person approves them?
- What is the stopping condition and the iteration limit? Agents need explicit stopping conditions and human checkpoints [anthropic-building-effective-agents].
- What would a person lose if this ran without a model? If nothing, do not add one.

## Checklist

- [ ] Steps 1 to 4 answered in writing, with the reason for stopping where it stopped.
- [ ] Every model call justified by a judgment the fixed logic cannot make.
- [ ] One agent unless a split reason from the list above applies.
- [ ] Expected token multiplier considered in the cost estimate (`cost.md`).
