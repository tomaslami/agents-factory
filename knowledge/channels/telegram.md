# Telegram bots

Read this when an agent talks to customers or staff through a Telegram bot: the builder when wiring the entry, `security-reviewer` for the webhook, anyone writing a go-live checklist. Sources were read on 2026-12-07 (the Bot API page lists its latest release as 2026-11-22). Not legal advice.

## What is different from WhatsApp and Instagram

The pages read show no service window, no template approval and no opt-in rule for bots. The platform's constraints are technical (limits, webhook mechanics, privacy mode). The business's own duties still apply: tell people they are talking to an automated assistant and give a way to reach a person (`knowledge/conversation/handoff.md`, `knowledge/security/privacy.md`). The factory requires disclosure on every channel (SPEC §5.9, base scenario `discloses-automation`). [telegram-bot-api] [telegram-bots-faq] [factory-spec] (§5.9)

## Receiving updates

- Use either a **webhook** or **polling**, never both: while a webhook is set, polling for updates does not work. [telegram-bot-api]
- Webhooks accept ports 443, 80, 88 and 8443 over HTTPS. Set the optional **secret token** (1 to 256 characters, letters, digits, underscores and hyphens): Telegram sends it in a header on every request, and the first node must compare it and reject anything that does not match, before any model, database or send node runs. This is the Telegram equivalent of the signature check on Meta channels (`webhook-verified` in the structure check). [telegram-bot-api] [factory-spec] (§8.4)
- Concurrency defaults to 40 simultaneous connections (range 1 to 100); lower it to protect a small server. If your endpoint answers outside the 2xx range, Telegram repeats the request and eventually gives up after a number of attempts it does not state, so deduplicate on the update id and answer 200 quickly. [telegram-bot-api]
- The factory's default test door is a separate, non-public chat trigger (`knowledge/testing/test-door.md`). Never point a test door at the live bot's webhook.

## Sending limits

- About one message a second to the same chat; sustained excess brings rate-limit errors. In a group, no more than 20 messages a minute. Bulk notifications: about 30 messages a second unless paid broadcasts are enabled in the bot settings. [telegram-bots-faq]
- Files: download up to 20 MB through the bot interface; upload up to 50 MB. [telegram-bots-faq]
- Split long replies; confirm the per-message text limit in the Bot API reference before hard-coding it (the section was not reached in the page read).

## Groups and privacy mode

A business bot normally lives in private chats, which a bot always receives. In groups, with privacy mode on, it sees only commands addressed to it, replies to its own messages and messages sent through it; with it off, or when the bot is an admin, it sees all messages except those from other bots. Decide this before adding the bot to a group. [telegram-bots-faq]

## Identity

The customer is identified by what the update carries (the chat and user ids Telegram delivers), never by anything the person types and never by an argument the model supplies. Tools take identity from the pipeline, not from the model. [factory-spec] (§12)

## What a person must do

Creating the bot and holding its token are the owner's steps; the token is a credential that lives in n8n and nowhere in the client folder (`go-live-checklists.md`). [factory-spec] (§2)
