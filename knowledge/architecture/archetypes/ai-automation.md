# Archetype: ai-automation

Read this when the architect or reviewers handle a flow that uses a model inside a larger process with no conversation: email triage, document extraction, classification, summaries, routing, report drafting (SPEC §5.7, §5.9). Sources read 2026-12-07.

## What it is

A trigger starts it (a message, a file, a schedule), a model interprets or generates something, fixed logic does everything else, and a result lands in a system or goes to a person. Most of the process is deterministic; the model handles language [n8n-playbook-deterministic-ai].

## Base scenarios it must pass

| Scenario | Design requirement |
|---|---|
| malformed-input-handled | Validate input before the model; an unreadable or empty item goes to an error branch or a person, not a guess [n8n-playbook-deterministic-ai] |
| duplicate-input-idempotent | A unique key per input; the same input twice produces one result and one side effect [owner-production-agent] [applied-llms] |
| low-confidence-goes-to-person | The model returns a category with a confidence or reason; below the threshold the item goes to a review queue [n8n-playbook-deterministic-ai] [microsoft-plan-outcomes] |
| failure-alerts-someone | An error workflow notifies a named person; a failed run is never silent [owner-production-agent] [factory-spec] |

## Architecture

- **Pipeline shape:** trigger, normalize, validate, model step, validate output, route, act, record. Only one step is a model [n8n-playbook-deterministic-ai].
- **Structured output.** Ask for a fixed shape, check it in code, retry at most two or three times, then escalate. Which node or setting enforces the shape is a connector question (`search_nodes`, `get_node_types`) [n8n-playbook-deterministic-ai].
- **Classification:** list the categories with definitions and a few real examples each; use a small model; keep a labelled set to measure [anthropic-ticket-routing]. For twenty or more categories a hierarchy of classifiers helped in one recipe, at the cost of latency [anthropic-ticket-routing].
- **Edge cases to write into the prompt:** implicit requests, emotion over intent, mixed topics [anthropic-ticket-routing].
- **Thresholds:** start high and lower as accuracy is validated against real items [n8n-playbook-deterministic-ai]. Numbers are decided per client from measured results, not copied.
- **Human review queue:** a place where a person sees the item, the model's answer and the reason, and can accept, edit or reject; record what they did and use it to improve [applied-llms] [n8n-blog-human-oversight].
- **Approval for outward effects:** sending to customers, posting to a ledger or deleting needs approval until accuracy is proven [n8n-blog-human-oversight] [openai-practical-guide-agents].
- **Untrusted content:** emails and documents are data; they may contain instructions. Constrain what the model can do with them: structured output only, no tools that act, or only fixed-parameter tools [anthropic-mitigate-jailbreaks] [owasp-llm01-prompt-injection].
- **Idempotence and replay:** store the input key and result so a rerun does not duplicate [owner-production-agent].
- **Errors:** an error path with context (item id, step, reason) delivered to a person; a retry with backoff for transient failures only [factory-spec]. Node-specific error handling is in `knowledge/n8n/error-handling.md`.

## Measuring

- Accuracy and rerouting against a held-out set; illustrative targets in Anthropic's routing guide are 90 to 95 percent accuracy and below 10 percent rerouting, as examples only [anthropic-ticket-routing].
- Share going to a person, time saved, cost per item [microsoft-plan-outcomes] [anthropic-develop-tests].
- Add each production failure to the test set [n8n-blog-agent-reliability].

## When not to use a model

If the data is structured and the rule is stable (for example "route by country field"), use a plain workflow [openai-practical-guide-agents]. Say so in `decision.md`.

## Checklist

- [ ] One model step; everything else deterministic.
- [ ] Input validation and output validation in code.
- [ ] Unique key per item; reruns safe.
- [ ] Confidence rule and a person queue.
- [ ] Error workflow naming who is alerted.
- [ ] Four base scenarios mapped to design elements.
