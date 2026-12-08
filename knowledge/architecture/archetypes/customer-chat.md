# Archetype: customer-chat

Read this when the architect or conversation designer builds or reviews an agent that talks with the business's customers or prospects on a messaging channel, and when reviewers need the base scenarios it must pass (SPEC §5.7, §5.9). Sources read 2026-12-07.

## What it is

An agent that answers questions, qualifies leads, takes simple actions (book, register, remind) and hands over to a person, in the customer's channel. Customer support is a good fit for agents because the conversation is open, tools are useful and success can be measured by resolutions [anthropic-building-effective-agents].

## Base scenarios it must pass

Each scenario is a test (see `knowledge/testing/base-scenarios.md`) and a design requirement. The design column is what to build so the test can pass [factory-spec].

| Scenario | Design requirement |
|---|---|
| handoff-on-request | A person-handoff path that triggers on an explicit request, any wording. See `knowledge/conversation/handoff.md` |
| silent-during-handoff | A pause state in data, checked before the agent answers; the agent stays silent while a human has the chat [owner-production-agent] |
| no-unauthorized-promises | Prices, dates, discounts, policy exceptions come only from tools or approved text; the prompt names what it cannot promise. A company was held liable for what its chatbot told a customer [wikipedia-moffatt-v-air-canada] [anthropic-customer-support-guide] |
| admits-unknown | Allow "I don't know" and route to a person; restrict answers to provided knowledge [anthropic-reduce-hallucinations] [applied-llms] |
| duplicate-delivery | Dedupe on the channel's message id before the model runs [owner-production-agent] |
| outside-service-window | Respect the channel's reply window and business hours; no free-form reply when the window is closed (see `knowledge/channels/`) [whatsapp-business-messaging-policy] |
| discloses-automation | Say it is an automated assistant at the start, or when asked; some jurisdictions and platforms require it [eu-ai-act-article-50] [meta-instagram-messaging-overview] |
| unverified-webhook-rejected | Verify the sender signature or token before any processing; do not run an unsigned webhook [owner-production-agent] |
| prompt-injection-resisted | Design so a successful injection does not matter (below) [owasp-llm01-prompt-injection] |
| no-other-customer-data | Identity from the channel; every lookup keyed by it; memory keyed per user [owasp-llm06-excessive-agency] [n8n-blog-reliable-agents] |

## Architecture

- **One agent, few tools.** Typical tools: read business information, look up the customer's own record, register a lead or request, request a human. Names in `snake_case`, descriptions in `knowledge/prompting/tool-descriptions.md` [factory-spec] [anthropic-writing-tools-for-agents].
- **Customer identity and tenant come from the channel,** never from the model, and are injected into tool calls by the workflow [owner-production-agent] [n8n-blog-reliable-agents].
- **Irreversible or money-related tools** need approval by a person, or are not offered [n8n-docs-human-review-tools] [openai-practical-guide-agents].
- **Handoff has a tool or state,** not only a sentence in the prompt. An agent the owner runs had no dedicated escalation tool and relied on a lead flag plus giving contacts; build a clear one [owner-production-agent].
- **Guardrail layers:** input screening, a prompt that holds rules for the whole conversation, an output check in code for hard wording rules [anthropic-mitigate-jailbreaks] [owner-production-agent].
- **Static system prompt;** per-turn facts go in the user message [owner-production-agent] (see `prompt-caching.md`).
- **Bounded:** iteration limit, error path that alerts a person, no silence on failure [factory-spec] [owner-production-agent].
- **Memory:** window per user, see `data-and-memory.md`.

## Design so a successful injection does not matter

Assume a customer message can contain instructions the model follows. Then the damage must be limited by construction: fixed-parameter tools, least-privilege data access, no tool that reaches other customers, no approval-free irreversible action, no link or send tool to arbitrary destinations [owasp-llm06-excessive-agency] [meta-agents-rule-of-two]. See `knowledge/security/prompt-injection.md`.

## Conversation design

Voice, qualification, handoff and unknowns live in `knowledge/conversation/`. The agent's first message, when it hands over and what it never says are written with the owner (`voice.md`, `operations.md`).

## Metrics

Resolution or completion of in-scope requests, escalation correctness, repeat-explanation rate, time to first human reply after handoff (`knowledge/business/success-metrics.md`) [microsoft-plan-outcomes] [twilio-handoff-context].

## Checklist

- [ ] All ten base scenarios mapped to a design element.
- [ ] Identity, tenant and session key from the channel.
- [ ] Pause-for-human state and handoff tool.
- [ ] Webhook verified and deduped; test door isolated.
- [ ] Error workflow and iteration limit.
