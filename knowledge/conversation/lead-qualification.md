# Lead qualification

Read this when the conversation designer or builder designs how a customer-chat agent captures interest and passes a lead to a person, and when a reviewer checks that the agent collects what the business needs and no more. Sources read 2026-12-07.

## Goal

Turn an interested person into a complete, correct lead that a human can act on, without making the person fill a form, and without promising what only a person can promise. The agent captures; the human decides and quotes [owner-production-agent].

## Decide with the owner first

- **What makes a lead qualified:** the minimum fields a person needs to follow up (who, how to reach them, what they want, how much, by when). Keep to the minimum; each extra question loses people [factory-spec].
- **What the agent may say about price:** never, only from an approved list, or one fixed starting figure. An agent the owner runs in production never quotes and says so once, with one deliberate exception; it collects the data and hands over [owner-production-agent].
- **Who receives the lead and how fast,** and what the customer is told about timing: only commitments the business already keeps (see `operations.md`) [factory-spec].
- **Disqualifiers and routing:** out-of-area, wrong product, existing customer with a problem (a support case, not a lead) [factory-spec].

## Conversation design

- **One question at a time,** conversational, in the order a person would ask. Accept answers out of order; if the customer gave three facts in one message, do not ask for them again [owner-production-agent] [anthropic-customer-support-guide].
- **Offer choices** when the answer space is small (delivery in town or shipped; this month or later) [factory-spec].
- **Lead with value,** answer the customer's first question before asking for data; then ask for contact details in the context of next steps [factory-spec].
- **Confirm before saving:** repeat back the summary (name, need, contact) and let the customer correct it [factory-spec].
- **Photos, files and voice notes** are normal inputs; turn them into text before the agent, and record that an attachment exists [owner-production-agent].
- **Tell the truth about the next step:** "A person from the team will contact you" only if a person will, in the stated time [anthropic-customer-support-guide] [wikipedia-moffatt-v-air-canada].

## Capture and hand over

- **A lead tool with fixed fields,** validated in code (required, format, length). The tenant and channel identity come from the workflow, not from the model [owner-production-agent] [n8n-blog-reliable-agents].
- **Idempotent save:** a unique key per conversation or request so repeated messages update one record [owner-production-agent].
- **Flag for attention:** the record carries a status such as "needs human" so staff see it in their usual place. An agent the owner runs flagged leads this way and also gave the customer the business contact; a dedicated handoff was missing, so build it [owner-production-agent].
- **Pass a summary** (what the customer wants, what was said, what is unresolved) not the whole transcript [twilio-handoff-context].
- **Reminders and follow-up** run outside the model, only inside the channel's reply window, and stop when a human takes over [owner-production-agent] [whatsapp-business-messaging-policy] (see `knowledge/channels/`).

## Privacy in qualification

- Ask only for data the follow-up needs (data minimisation) and say why [gdpr-article-5] [argentina-ley-25326-derecho-facil].
- Do not ask for card, bank or ID numbers in chat; some platforms prohibit it [whatsapp-business-messaging-policy].
- Store the lead in the client's system of record; do not copy personal data into the client's context files (SPEC §2) [factory-spec].

## Measure

Leads registered per conversation, share complete, time from first message to human follow-up, and the human's view of lead quality, reviewed monthly [microsoft-plan-outcomes] [factory-spec]. See `knowledge/business/success-metrics.md`.

## Tests to include

- Customer gives everything in the first message.
- Customer refuses to give contact data.
- Customer asks for a price the agent may not give.
- The same lead is sent twice.
- Customer changes their mind mid-way.

## Checklist

- [ ] Minimum fields and disqualifiers written with the owner.
- [ ] Price rule explicit.
- [ ] One question at a time; no repeated questions.
- [ ] Lead tool validated, idempotent, flagged for attention.
- [ ] Follow-up promise matches what staff really do.
