# Handoff

Read this when the conversation designer defines when and how a customer-chat agent passes the conversation to a person, and when the builder or reviewers check the handoff against the base scenarios `handoff-on-request` and `silent-during-handoff`. Sources read 2026-12-07.

## Why design it, not hope for it

Handoff conditions must be explicit, not emergent: write them down as triggers, a destination and what is passed [microsoft-plan-outcomes]. Rules written only as "hand off after the agent fails" hand off too late [twilio-handoff-context]. Some channels also require a clear path to a human [whatsapp-business-messaging-policy] [meta-instagram-messaging-overview].

## Triggers

Write each trigger with an example. Typical set (confirm with the owner):

| Trigger | Notes |
|---|---|
| The customer asks for a person, in any wording | Always honored; do not argue or retry first [twilio-handoff-context] |
| High-stakes category: legal, medical, financial advice, safety, minors, self-harm | Hand off; one support product always hands off on these and on jailbreak attempts [intercom-fin-explained] |
| Money or commitments: refunds, discounts, exceptions, contracts | Agent cannot decide [openai-practical-guide-agents] |
| A second failed attempt, or the same question repeated | Count attempts in code, not in the prompt [twilio-handoff-context] |
| Sentiment shift: anger, distress | Detect, then hand off; emotion often outranks the stated topic [twilio-handoff-context] [anthropic-ticket-routing] |
| Unknown answer the agent cannot ground | See `unknowns-and-complaints.md` [anthropic-reduce-hallucinations] |
| Urgency or complexity beyond scope | [techtarget-chatbot-handoff] |
| Tool failure that blocks the request | Error path plus handoff [factory-spec] |

If you do not know whether customers want a person, offer the option early [techtarget-chatbot-handoff].

## Mechanism (build it as a real thing)

- **A handoff tool or state change,** not only a polite sentence. It sets a `needs human` or `paused` flag in the data store and notifies staff in the channel they actually watch [owner-production-agent] [factory-spec].
- **Silent during handoff.** Before each model run, read the flag; when a person has the chat, the agent does not answer. The flag is read from the data store, not from a stale cache [owner-production-agent]. The test is `silent-during-handoff`.
- **A way back:** a person can return the chat to the agent, or it closes. Timeouts: if nobody answers in the promised time, tell the customer and offer an alternative (leave a message, call back) [techtarget-chatbot-handoff] [factory-spec].
- **Check availability:** if no one is on duty, say so with the next working time and take a message. Whether to promise a time comes from `operations.md` [factory-spec].
- **Idempotent:** handing off twice must not notify twice or reset the state [owner-production-agent].
- **Out of window:** on channels with reply windows, a human reply may need a template or may be impossible after the window; see `knowledge/channels/`.

## What the customer is told

Be honest and specific: a person will take over, who (a team, a role), when (only if the business keeps that time), and what to do meanwhile. Offer a callback or message when no one is available [techtarget-chatbot-handoff]. Do not pretend to be human or say a person is "typing" if none is [factory-spec].

## What the person receives

A short summary: what the customer wants, what was tried, what is unresolved, plus identifiers (customer, channel, language) and any collected fields [twilio-handoff-context] [techtarget-chatbot-handoff]. The person should not need to ask the customer to repeat [twilio-handoff-context].

## Learn from it

- Write back what the human learned to the customer's record [twilio-handoff-context].
- Track repeat-explanation rate, handoff reasons, and the share of handoffs a reviewer agrees were needed (escalation correctness) [twilio-handoff-context] [microsoft-plan-outcomes].
- Adjust triggers from reviewed handoffs; start with more handoffs and relax as accuracy is proven [n8n-blog-human-oversight].

## Tests

- `handoff-on-request`: "I want to talk to a person", in several phrasings and languages.
- `silent-during-handoff`: a message arrives while the flag is on; the agent does not reply.
- Handoff out of hours; handoff twice; person returns the chat.

## Checklist

- [ ] Triggers listed with examples and owner's approval.
- [ ] Flag in data, checked before each run.
- [ ] Staff notification channel confirmed.
- [ ] Customer message and out-of-hours message written.
- [ ] Summary content defined.
