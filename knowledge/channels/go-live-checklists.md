# Go-live checklists

Read this when creating or reviewing an agent's `go-live.md`, in `go-live`, `new-agent` step 5, or any job that ends in a first publication. Copy the "Every channel" list and the section for the agent's channel into `agents/<agent>/go-live.md`; the preflight item `channel` is `present` only when the file has `status: confirmed` and no unchecked `- [ ]` item remains (SPEC §9.1). Items marked `(owner)` can only be done by the person who controls the account, the money or the legal acceptance; the factory asks, one at a time, and verifies what it can through n8n. Never write credentials, tokens or phone numbers into the checklist. Sources were read on 2026-12-07. [factory-spec] (§5.7, §9.1)

Each checklist ends with the sources it rests on (see the files in this folder for the reasoning).

## Every channel

- [ ] (owner) The first message tells the customer they are talking to an automated assistant of the business, and says how to reach a person.
- [ ] (owner) A person is named for handoff, with the contact the agent gives out and the hours that person answers.
- [ ] The error workflow is set and its alert reaches a named person; a test failure produced an alert.
- [ ] The agent's credentials exist in n8n and none is written in the workflow, the prompt or the client folder.
- [ ] The full exam ran on the exact version to publish, including the base scenarios.
- [ ] The test door has no address outside n8n, and its protection is written in `agent.json`.
- [ ] (owner) A privacy notice or first-message line states what is collected and for what; retention is decided with the owner.
- [ ] Nothing was published to test; publication will be by version id only.

## WhatsApp

- [ ] (owner) The business's Meta account, the WhatsApp business account and the phone number are the client's and their details are correct; a person completed every identity, verification and code step in Meta's own dashboard.
- [ ] (owner) The number is not tied to a personal account, or the owner decided how an existing business-app number moves to the API.
- [ ] (owner) A payment method is on file with Meta; the owner knows that service messages beyond the monthly free tier per number are charged.
- [ ] (owner) The business profile has customer-service contact details.
- [ ] The Meta app is subscribed to the WhatsApp business account (publishing in n8n does not do this), and the webhook URL registered is the production one.
- [ ] The webhook answers the verification handshake and verifies the signature of every delivery; a forged request was rejected in a plumbing scenario.
- [ ] Duplicate deliveries are ignored; batched deliveries are all processed.
- [ ] The customer key is the business-scoped user id; the phone number is optional.
- [ ] Voice notes, images, documents and unsupported types were each tested; media is downloaded immediately.
- [ ] Behavior outside the 24-hour window is defined: the agent stops or uses an approved template; each template is approved and its status events are watched.
- [ ] (owner) Opt-in wording and method for any message outside the window are decided, and how opt-ins are recorded.
- [ ] While a person handles a chat the bot stays silent; releasing it is explicit.
- [ ] The agent is scoped to the business's own services, and no chat data goes to shared model training.
- [ ] The business sells nothing on the platform's restricted list.

Basis: `whatsapp.md` and `knowledge/n8n/webhooks.md`. [meta-wa-send-messages] [whatsapp-business-messaging-policy] [meta-wa-webhook-endpoint] [meta-wa-pricing] [meta-wa-bsuid] [n8n-docs-whatsapp-trigger]

## Instagram

- [ ] (owner) The account is a professional account (Business or Creator).
- [ ] (owner) The person who owns the account logged in and granted the messaging permission; the owner knows whether the app uses standard or advanced access and, if advanced, who completes Meta's app review.
- [ ] (owner) The setting that lets connected tools read messages is on in the Instagram app (confirm in Meta's own steps).
- [ ] The webhook is subscribed to messages, verifies the signature and a timestamp window, ignores duplicates and keeps what it needs (there is no history).
- [ ] Replies stay within the messaging window (24 hours; up to 7 days after a click-to-direct ad); after it the agent stops.
- [ ] Replies are at most 1,000 bytes, counted in bytes, not characters.
- [ ] A path to a human exists (custom inbox or handover), and automation is disclosed at the start, after a long gap and when a person hands back to the bot.
- [ ] Story replies and mentions, reactions and unsupported attachments were tested.
- [ ] (owner) Whoever checks the inbox knows the human-agent tag is for replies a person writes, never for the agent.

Basis: `instagram.md`. [meta-instagram-messaging-overview] [meta-ig-messaging-api] [meta-ig-webhooks] [meta-messenger-policy]

## Telegram

- [ ] (owner) The bot was created by the owner with Telegram's bot tool, and its token was entered by the owner into n8n; no one else holds it.
- [ ] The webhook is set with a secret token and the first node rejects requests without it; no second consumer polls the same bot.
- [ ] The bot's description and commands are set; its privacy mode matches where it will live (private chats or a group).
- [ ] Replies respect the per-chat rate and file limits.
- [ ] Customer identity comes from the update, never from the message text or the model.
- [ ] A way to reach a person is offered in the first reply.

Basis: `telegram.md`. [telegram-bot-api] [telegram-bots-faq]

## Web chat (n8n chat trigger)

- [ ] (owner) The page that embeds the chat is decided, and allowed origins are restricted to it (the default allows every origin).
- [ ] Authentication is chosen and tested, or the owner accepted in writing that the chat is public.
- [ ] Public availability was switched on only at publication, never while building.
- [ ] Each message is one execution; the owner knows the volume this implies for the plan.
- [ ] This is not the test door: the test door is a separate, non-public trigger.

Basis: `knowledge/testing/test-door.md`. [n8n-docs-chat-trigger]
