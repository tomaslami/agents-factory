# Guardrails

Read this when the architect or builder decides what checks sit before and after the model, and when reviewers verify that an agent's limits do not depend only on the prompt. For attacks specifically see `knowledge/security/prompt-injection.md`. Sources read 2026-12-07.

## Layers

No single layer is enough. Use several and make the last ones deterministic [openai-practical-guide-agents] [owasp-llm01-prompt-injection].

1. **Input checks (before the model).** Validate shape and size; reject or sanitize clearly bad input; optionally screen with a small model that returns a structured verdict, treating a refusal or parse failure as "unsafe" [anthropic-mitigate-jailbreaks] [n8n-playbook-deterministic-ai].
2. **Prompt rules.** Clear limits with reasons, and a paragraph that the rules hold under pressure [anthropic-prompting-haiku-5-5].
3. **Tool design.** Fixed parameters, least privilege, approvals. This is the layer that works even when the model is fooled [owasp-llm06-excessive-agency].
4. **Output checks (after the model).** Regex or keyword filters for forbidden wording, disclosure lines, length, language; a model-based check for policy where needed; send nothing that fails [owner-production-agent] [anthropic-mitigate-jailbreaks].
5. **Human approval** for customer-reaching content in early weeks, irreversible actions and low confidence [n8n-blog-human-oversight].
6. **Monitoring.** Log, review a sample, act on repeat offenders [anthropic-mitigate-jailbreaks].

## In n8n

- n8n has a guardrails node with operations to check text (violation goes to a failure branch) or sanitize it. Check types listed on its page: keywords, jailbreak, NSFW, PII, secret keys, topical alignment, URLs, custom and regex checks. Model-based types need a chat model [n8n-docs-guardrails].
- The page states no plan or version requirement; confirm availability on the owner's instance with `search_nodes`. **Fallback:** a code step with regex and keyword lists, plus a small-model classification step [factory-spec].
- Place checks before the agent for input and after it for output [n8n-playbook-deterministic-ai].
- Human review of tool calls exists for chat and several messaging apps; a plan or version requirement is not stated on its page, so check release notes. Fallback: a manual approval branch that waits for a reply [n8n-docs-human-review-tools].

## What to guard

- **Promises and commitments:** prices, delivery dates, discounts, legal or medical statements. Block or route to a person. Companies are held to what their chatbots say [wikipedia-moffatt-v-air-canada] [anthropic-customer-support-guide].
- **Personal data in replies:** another customer's data, full card or ID numbers. Remove or refuse [anthropic-customer-support-guide] [whatsapp-business-messaging-policy].
- **Sensitive topics:** self-harm, minors, legal, medical or financial advice. Hand off to a person; one commercial support product documents always handing off on these [intercom-fin-explained].
- **Scope:** off-topic requests get a polite redirect, not an answer. Topical alignment checks help [n8n-docs-guardrails].
- **Tone and brand rules:** forbidden words, required phrases; deterministic where possible [owner-production-agent].
- **Disclosure:** that it is automated, where required [eu-ai-act-article-50] [meta-instagram-messaging-overview].
- **Hallucination:** allow "I don't know", ground answers in provided material, quote before answering for long documents, and retract unsupported claims. These reduce errors but do not eliminate them [anthropic-reduce-hallucinations].
- **Prompt leakage:** do not put secrets in the prompt; use output filters first; leak-proofing instructions can degrade quality, so use them only when needed [anthropic-reduce-prompt-leak].

## Failure behavior

- A failed guard blocks the reply and does something useful: a safe fallback message, handoff, or silence plus alert to a person; never the unchecked reply [factory-spec].
- Keep fallback texts approved by the owner in `voice.md` [factory-spec].
- Refusals from the model are handled: do not retry blindly; route to the fallback [anthropic-prompting-haiku-5-5].

## Tuning

- Start strict, then relax with evidence; 99 percent approval over time means a step can run autonomously with spot checks [n8n-blog-human-oversight].
- Measure false positives (good replies blocked) as well as misses [anthropic-develop-tests].
- Red-team before launch with `knowledge/testing/` scenarios and rerun after prompt changes [anthropic-mitigate-jailbreaks] [n8n-blog-agent-reliability].

## Checklist

- [ ] Each rule in the prompt that matters also has a code or tool-level check.
- [ ] Output check present for hard wording rules.
- [ ] Failure path defined and owner-approved.
- [ ] Guardrail node availability confirmed, fallback noted.
- [ ] False-positive rate sampled after launch.
