# WhatsApp (Business Platform, Cloud API)

Read this when an agent talks to customers on WhatsApp: the architect and builder when designing, `conversation-designer` for message limits, `security-reviewer` for the webhook, anyone writing a go-live checklist. The platform's own pages are the source and some change monthly; re-check dates marked below. Sources were read on 2026-12-07. Not legal advice.

## Service window and templates

- A 24-hour **customer service window** opens when the user messages or calls and restarts at 24 hours with each new user message. Inside it you may send free-form service messages without approval (text, images, audio, documents, buttons, lists and others). Outside it you may send only pre-approved **template messages**. [meta-wa-send-messages]
- The agent must know the window state per chat and fall back to a template or stay silent. A reminder sent outside the window fails. The owner's production agent guarded this with a "23 hours" cap on reminders; if the schedule slips the cap is unsafe, so check the window against the real last inbound message. [owner-production-agent]
- Templates: approval takes up to 24 hours; a template submitted as utility but judged marketing is approved as marketing; utility must have no promotional or persuasive intent and relate to a user action; templates may not start or end with a variable, need sample values, may not ask for full card, bank or national id numbers, and duplicates are rejected. Miscategorization can lead to warnings and restrictions. Subscribe to the template status event so a rejection is noticed. [meta-wa-template-categorization] [meta-wa-template-review]

## Opt-in

Outside the window you may message only people who opted in to hear from your named business. The opt-in must say it is an opt-in and name the business; it can be collected by SMS, web, a phone menu or in person; the business is responsible for local-law compliance; give clear opt-out instructions and honor them. The page does not address record keeping; keep how and when the person opted in anyway (factory advice). [meta-wa-opt-in]

## Policy rules the agent must obey

- **Automation is allowed when replying inside the window, but there must be a prompt, clear, direct path to a human** (live chat, phone, email, web support, form), and the business profile needs customer-service contact details. [whatsapp-business-messaging-policy]
- Never share or request full card numbers, bank account numbers, personal id numbers or similar identifiers; never forward one customer's chat to another. Restricted goods and services (weapons, alcohol, tobacco, drugs, medical products, adult products, dating, multi-level marketing, payday loans, debt collection and others) are prohibited or country-limited. Violations, negative feedback and user reports can lead to limits or loss of access. Policy last updated 2026-09-23. [whatsapp-business-messaging-policy]
- **AI scope.** Section 4.7 of Meta's terms forbids AI providers from using the platform to offer AI technology as their core functionality, and forbids letting platform data (including anonymized or derived data) be used to train or improve AI models; fine-tuning for the business's own exclusive use is allowed. Build a support or sales assistant for the business's own services, never a general assistant, and do not send chat data into shared model training. Terms last updated 2026-09-23. [meta-wa-terms]
- **Disclosure.** The WhatsApp policy page does not mention AI disclosure. The factory still requires the agent to say it is automated in the first message, because Meta's Instagram and Messenger pages require disclosure where law demands it and EU law requires it for people in the EU (see `instagram.md`, and `knowledge/security/privacy.md`). [meta-instagram-messaging-overview] [eu-ai-act-article-50] [factory-spec] (§5.9)

## Cost

Each business phone number gets 1,000 free delivered service messages a month, no rollover; from 2026-10-01 the 1,001st is charged, utility messages inside an open window are charged too, and a number with no payment method stops delivering service messages once the free tier is used. Click-to-WhatsApp ad conversations open a free window of up to 7 days. Rates differ by country and change; do not write prices into prompts or docs. [meta-wa-pricing]

## Identity

Since April 2026 webhooks carry a **business-scoped user id** in every messages event, and the phone number can be absent when the user adopted a username (it stays present when you messaged or called that number in the last 30 days, or the user messaged you, or it is in your contacts). Use the scoped id as the customer key and treat the phone number as optional. Handle the two "user changed number" and "user changed id" system events with the previous id to link records. The page says sending to a scoped id was not supported before July 2026; check it before relying on either identifier for outbound messages. [meta-wa-bsuid]

## Webhook

- Answer the GET handshake: echo the challenge when the verify token matches. [meta-wa-webhook-endpoint]
- Verify the signature header on every POST: HMAC-SHA256 of the payload with the app secret, compared with the value after `sha256=`. The page does not say raw bytes or parsed JSON; compute it over the body exactly as received (factory advice). [meta-wa-webhook-endpoint]
- Respond 200 fast; failures are retried for up to 7 days, so deduplicate on the message id; process each of up to 1,000 batched updates; no ordering guarantee is documented; there is no history API, so keep what you need. [meta-wa-webhook-endpoint]
- In n8n: one webhook URL per app, publish does not subscribe the app to the account, and the production URL must be the one registered (`knowledge/n8n/webhooks.md`). [n8n-docs-whatsapp-trigger]

## Media and typing

- Inbound media URLs expire in 5 minutes and need the access token; media ids from webhooks last 7 days. Limits: audio 16 MB, image 5 MB, video 16 MB, documents 100 MB. Download at once. [meta-wa-media]
- A read receipt plus typing indicator lasts until you reply or 25 seconds; use it only when you will reply. [meta-wa-typing-indicators]

## Humans and the bot sharing a number

Meta's conversation routing gives each thread one owner who alone may message the user; standby parties receive copies and must not reply. Design the same inside your agent: a per-conversation state checked before every reply, set to "human" at handoff, and cleared only by an explicit release. [meta-wa-conversation-routing]
