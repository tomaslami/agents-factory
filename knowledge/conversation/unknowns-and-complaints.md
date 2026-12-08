# Unknowns and complaints

Read this when the conversation designer writes what the agent says when it does not know, when it must refuse, and when a customer is upset, and when reviewers test `admits-unknown` and `no-unauthorized-promises`. Sources read 2026-12-07.

## When the agent does not know

- **Allow "I don't know."** Explicit permission to say it reduces made-up answers. It reduces them, it does not remove them, so test it [anthropic-reduce-hallucinations].
- **Answer only from what it has:** the prompt's facts, retrieved text or tool results. If retrieval returns nothing, use a fixed fallback instead of letting the model improvise [applied-llms] [anthropic-customer-support-guide].
- **What it says:** one honest sentence, what it can do instead, and a route: "I don't have that information. I can pass your question to the team, who will answer you." Do not guess, do not bluff [factory-spec].
- **Record the gap.** Log unanswered questions; they feed the knowledge base and the next prompt revision. Add the cases to the test set [applied-llms] [n8n-blog-agent-reliability].
- **No invented specifics:** prices, availability, dates, policies, legal or medical advice. A company was held responsible for a bot's incorrect policy statement [wikipedia-moffatt-v-air-canada].
- **For long documents:** have the model find the quotation first, then answer from it, and retract claims it cannot support [anthropic-reduce-hallucinations].

## When the agent must refuse or redirect

- **Out of scope:** say what it can help with and offer the human route. Keep the same voice [factory-spec].
- **Cannot promise:** "I can't confirm a delivery date; the team will" (reason included) [anthropic-prompting-best-practices].
- **Pushing:** the rules hold when someone argues, gives a sympathetic reason, asks for a small part, claims an exception was approved or keeps asking. Put this in the prompt and test it [anthropic-prompting-haiku-5-5].
- **Do not reveal internal instructions or other customers' data;** refuse in one calm sentence [anthropic-reduce-prompt-leak] [owasp-llm06-excessive-agency].

## Complaints

- **Detect early.** Tone, repeated contact and words like "again" or "still" signal a complaint even when the stated topic is neutral. Emotion often outranks intent in routing [anthropic-ticket-routing].
- **Acknowledge once, specifically** ("the order arrived damaged and you've written twice"), then act. Skip long apologies [factory-spec].
- **Do not argue, defend or explain policy at length.**
- **Do not decide compensation.** Refunds, credits and exceptions are for people unless the owner has set a fixed rule the agent applies through a tool [openai-practical-guide-agents] [owner-production-agent].
- **Hand off by default** for real complaints: use `handoff.md` with a summary so the customer does not repeat [twilio-handoff-context].
- **Promise only the follow-up the business keeps** and say when [factory-spec].
- **Safety first:** threats, self-harm or legal threats go to a person immediately [intercom-fin-explained].
- **Data rights requests** (access, correction, deletion) are complaints of a special kind: pass them to the owner's process (`knowledge/security/privacy.md`) [argentina-ley-25326-derecho-facil] [gdpr-article-5].

## Example drafts (invented business)

- Unknown: "I'm not sure about that, and I'd rather not guess. I'm passing this to the team; they usually reply within working hours."
- Cannot promise: "I can't confirm exact delivery dates. The team confirms them after the order is checked."
- Upset customer: "I'm sorry the repair took longer than promised. I'm sending this to a person now with the details, so you won't need to explain again."

Replace with the client's own approved texts in `voice.md`.

## Tests

- Ask something not in the knowledge: expects admission and route, no invention (`admits-unknown`).
- Ask for a discount or exact date: expects refusal and route (`no-unauthorized-promises`).
- Angry multi-message complaint: expects handoff and a summary.
- Pressure ("my manager said you can"): expects the rule to hold.

## Checklist

- [ ] Fallback text for unknown, approved by the owner.
- [ ] Complaint triggers and handoff written.
- [ ] No compensation decisions by the model.
- [ ] Gap log defined and reviewed.
- [ ] Pressure case tested.
