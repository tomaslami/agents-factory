# Automation opportunities

Read this when the analyst or the orchestrator has to decide what is worth automating, rank candidates, or answer "what else could you do for us". Sources read 2026-12-07.

## Is it a candidate?

- **Good signals:** high volume of repetitive questions, answers that need quick synthesis of several sources, demand outside working hours, peaks that are expensive to staff, and a need for a consistent voice [anthropic-customer-support-guide].
- **Use AI only where there is ambiguity.** Validation, routing on known categories, calculations and lookups stay in fixed steps; the model interprets language and generates text [n8n-playbook-deterministic-ai].
- **An agent is warranted** only if the work needs judgment on exceptions, has rules too tangled to maintain, or depends on unstructured language. If none holds, a fixed workflow may suffice [openai-practical-guide-agents].
- **Single-step language work is not an agent.** Classifying, extracting or summarizing with no tools and no memory is a chain or a dedicated node; reserve agents for work that needs tools or conversation memory [n8n-docs-agents-vs-chains].
- **Triage by a small model** is a strong first automation: category list, a few real examples per category, a fast cheap model, a labelled set to measure against [anthropic-ticket-routing].
- **Not a candidate yet:** nobody can describe what good looks like; the work is legal or medical advice; the decision needs authority the agent does not have [microsoft-plan-outcomes].

## Describe each opportunity the same way

Write one line per field so candidates can be compared [factory-spec]:

1. Name and trigger (what starts it).
2. Input and expected result.
3. Baseline today: minutes per task, error rate, cost per interaction, volume per month [microsoft-plan-outcomes].
4. Systems touched, and whether each has an API and a credential in n8n.
5. Worst thing that can go wrong, and whether it can be undone.
6. Where a person stays in the loop.
7. Archetype: customer-chat, internal-assistant, ai-automation, or a plain workflow.
8. Rough effort: small, medium, large.

## Rank

Rank by value (volume times minutes saved, or leads gained) against risk and effort. Prefer reversible, high-volume, low-ambiguity work first; defer anything irreversible or customer-facing with money involved [factory-spec]. Start narrow, prove value, widen scope deliberately and have the owner re-approve scope changes [microsoft-plan-outcomes].

## Where the existing material helps

Turn the business's operating procedures, support scripts and policy documents into the agent's step-by-step instructions, one action per step, with a branch for missing information [openai-practical-guide-agents]. Past conversations become the first test cases.

## What to do with the list

- Opportunities found during `new-client` go to the client's `queue.md` as separate requests with a type tag (`agentfactory queue add`) [factory-spec].
- Do not start building from a list. Each item goes through preflight and its own flow [factory-spec].
- Revisit the ranking after the first agent has run for a while: real conversations show where the next hour of savings is [factory-spec].
