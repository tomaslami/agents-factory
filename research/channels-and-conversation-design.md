# Channels and conversation design

Researched 2026-12-07. This file covers (A) the platform rules of WhatsApp Business Platform (Cloud API), Instagram messaging and Telegram bots that a builder of a customer-facing chat agent must respect, and (B) conversation-design practice for such agents: message handling, tone, qualification, handoff, unknowns, metrics and privacy basics (Argentina, EU). Every platform claim was read on the cited page on 2026-12-07; Meta's docs have moved to `developers.facebook.com/documentation/business-messaging/...` and many pages carry no date, so "undated" below means the page showed none. Claims I could not confirm are in "Could not verify". Nothing here is legal advice. Out of scope: n8n, Anthropic and general agent engineering.

## Key takeaways

1. **WhatsApp service messages stop being free on 2026-10-01.** Each business phone number gets 1,000 free delivered service messages per month; beyond that they are charged, and a number with no payment method on file risks non-delivery. Utility templates inside an open window also became chargeable. Cost modelling for a "chat agent" must now include per-reply cost (rate cards are per country/currency; I did not read the numbers).
2. **Replies are free-form only inside the 24-hour customer service window; outside it only approved templates.** The window restarts on every user message. Design the agent to know the window state per chat and to fall back to a template or stop.
3. **Meta's WhatsApp Business Solution Terms (updated 2026-09-23) bar AI providers whose core product is the AI** (general-purpose assistants). A company's own support/sales agent is the allowed pattern; Meta decides what counts as "core", so keep the bot scoped to the business's services. The same terms forbid using WhatsApp Business Platform data to build or improve AI models, except a model fine-tuned for the business's own exclusive use.
4. **Always give a path to a human.** The WhatsApp Business Messaging Policy (updated 2026-09-23) requires clear escalation paths on automated replies; Instagram messaging docs require a path to a human too. Neither WhatsApp page I read mandates an "I am an AI" notice, but Instagram/Messenger docs require disclosure where law demands it and recommend it everywhere, and EU AI Act Article 50 requires it from 2026-08-02 for EU users. Disclose in the first message; it is cheap and removes legal ambiguity.
5. **Do not key users by phone number.** Since April 2026 WhatsApp webhooks carry a business-scoped user ID (BSUID), and the phone number can be absent once a user adopts a username. Store `user_id`, and treat phone fields as optional.
6. **Webhook handling is at-least-once with no ordering guarantee.** Return 200 fast, verify `X-Hub-Signature-256` (HMAC-SHA256 with the app secret), dedupe on the message ID, store raw payloads (no history API), and expect retries for up to 7 days.
7. **Download media immediately.** Media URLs expire after 5 minutes, need the bearer token, and media IDs received via webhook expire after 7 days. Limits: audio 16 MB, image 5 MB, document 100 MB.
8. **Show a typing indicator while the model thinks** (lasts until reply or 25 seconds) and buffer rapid-fire messages with a short debounce before calling the model.
9. **A new WhatsApp portfolio can message only 250 unique users per 24 h outside the window** (business-initiated); business verification lifts it to 2,000. User-initiated chats are the agent's main flow, so this mostly bites on follow-ups and broadcasts.
10. **Instagram: you can only reply after the user writes first, within 24 h (7 days after a Click-to-Direct ad); the Human Agent tag gives a separate 7-day window for manually written replies.** Text limit is 1,000 bytes per message. Advanced Access (App Review) is needed to serve accounts you do not own or manage.
11. **While a human handles a chat, the bot must be silent by design.** Use a per-conversation pause flag set when a human replies; on WhatsApp, Meta's conversation-routing model says only the thread owner may reply and non-owners must not.
12. **A company is liable for what its chatbot tells customers.** The Moffatt v. Air Canada tribunal decision (2024) rejected the "separate entity" defence. Ground answers in approved sources, never invent prices, policies or promises, and hand off instead.
13. **Measure resolution, not just containment.** Use resolution, handoff reasons, post-handoff outcomes, and re-contact within 24-48 h; containment alone can be inflated by hiding the human option.
14. **Privacy (not legal advice):** tell people what you collect and why, collect the minimum, set a retention period, secure the data, and be able to answer access/rectification/deletion requests (Argentina Ley 25.326: access within 10 calendar days, correction within 5 business days; GDPR rules apply if you serve EU residents).

## Platform rules

### WhatsApp (Business Platform / Cloud API)

- **Rule:** Send free-form replies only while the 24-hour customer service window is open; outside it send only approved template messages.
  **Why:** The window opens when the user messages or calls and resets on each new user message. Inside it any service message type is allowed without pre-approval; outside it Meta accepts only templates (marketing, utility, authentication).
  **Source:** [Send messages (Cloud API guide)](https://developers.facebook.com/docs/whatsapp/cloud-api/guides/send-messages) - Meta, undated, read 2026-12-07.
  **Confidence:** high

- **Rule:** Budget for per-message charges, including service replies above 1,000 per number per month, and keep a payment method on the WhatsApp account.
  **Why:** Pricing has been per delivered business-to-user message since 2025-07-01 (conversation pricing is deprecated). Service messages were free from 2024-11-01 and charging resumed 2026-10-01 beyond 1,000 free per business phone number per month (no rollover; resets at midnight in the account time zone). Without a payment method, service messages stop being delivered after the free tier. Utility messages in an open window used to be free and are now charged. Click-to-WhatsApp ad conversations open a free entry point window (marketing, utility, authentication and service messages free, up to 7 days; Android/iOS app only). Eligible government/non-profit organizations are exempt from service charges through 2027-12-31. Rates differ by country and currency (Argentina is its own market; ARS rate files exist); I did not read the figures. A further rate change is announced for 2027-01-01.
  **Source:** [Pricing on the WhatsApp Business Platform](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing.md) - Meta, undated (lists changes through 2027-01-01), read 2026-12-07.
  **Confidence:** high for the structure and dates; no price figures verified.

- **Rule:** Only message people (outside the window) who have opted in to hear from your specific business, and record how and when they opted in.
  **Why:** Opt-in must name the business and can be collected by SMS, web, IVR, or in person/on paper; you are responsible for local-law compliance. Meta recommends separate opt-in per message category and honouring opt-outs. The page does not address user-initiated chats; the Messaging Policy separately states that automation is allowed when replying inside the 24-hour window.
  **Source:** [Obtaining user opt-in](https://developers.facebook.com/documentation/business-messaging/whatsapp/getting-opt-in.md) - Meta, undated, read 2026-12-07; [WhatsApp Business Messaging Policy](https://whatsappbusiness.com/es-la/policy/) - Meta, updated 2026-09-23.
  **Confidence:** high

- **Rule:** Give every automated conversation a visible way to reach a human (live agent, phone, email, web support, form), and keep a support contact in the business profile.
  **Why:** The Messaging Policy requires clear escalation paths for automated replies and at least one customer-support contact method. It also bans, among others, sharing full card/bank/ID numbers, forwarding one customer's chat to another, and restricted goods and services (weapons, drugs, tobacco, adult products, dating, MLM, payday loans, debt collection; gambling/health/alcohol only in listed countries). Violations, high block rates and user reports can lead to limits or suspension; appeal through the Business Help Center.
  **Source:** [WhatsApp Business Messaging Policy](https://whatsappbusiness.com/es-la/policy/) - Meta, updated 2026-09-23.
  **Confidence:** high (page read directly); the page does not mention AI explicitly.

- **Rule:** Build the agent as a business-scoped support/sales assistant, not a general-purpose assistant, and never send platform chat data into shared model training.
  **Why:** Section 4.7 of the Meta Terms for WhatsApp Business Platform prohibits AI providers/developers from using the platform, directly or indirectly, to deliver AI technology when that is the core functionality offered (Meta decides what is core). Businesses may not let platform data (including anonymized or derived) be used to build, train or improve AI/ML models; fine-tuning for the business's own exclusive use is allowed. A separate Meta pricing page for "AI Providers" shows the carve-outs Meta applies in some markets (e.g., Italy, Brazil), and that charges fall on AI providers, not ordinary businesses. Secondary commentary (respond.io) describes structured support, booking, order-tracking and sales bots as allowed and says the bot's role must be ancillary to a real business service; that wording is not Meta's.
  **Source:** [Meta Terms for WhatsApp Business Platform](https://www.facebook.com/legal/Meta-Terms-for-WhatsApp-Business-Platform) - Meta, updated 2026-09-23; [AI Providers pricing policy](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing/ai-providers.md) - Meta, undated (rates updated 2026-10-15); [WhatsApp chatbot policy 2026](https://respond.io/blog/whatsapp-chatbot-policy-2026) - respond.io, published 2025-10-27.
  **Confidence:** high for 4.7 text; medium for how Meta enforces "core functionality" against ordinary business bots.

- **Rule:** Identify each customer by BSUID (`user_id` / `from_user_id`) and treat `wa_id` / `from` as optional.
  **Why:** BSUIDs began appearing in webhooks in April 2026. When a user adopts a username, the phone number is omitted unless you messaged/called or received a message/call from it in the last 30 days, or it is in your contact book. BSUIDs are per business portfolio and are regenerated if the user changes number (handle `user_changed_number` / `user_changed_user_id` events using `previous_user_id`). The API can send to a BSUID via the `recipient` field (planned July 2026). Meta says BSUID support is required for directly integrated businesses and CTWA advertisers. Authentication templates with one-tap/zero-tap/copy-code still need phone numbers.
  **Source:** [Business-scoped user IDs](https://developers.facebook.com/documentation/business-messaging/whatsapp/business-scoped-user-ids.md) - Meta, undated, read 2026-12-07 (I read the first ~100k of ~190k characters).
  **Confidence:** high

- **Rule:** Webhook endpoint: answer the GET handshake, verify `X-Hub-Signature-256` on every POST, return HTTP 200 promptly, process each POST individually, dedupe, and persist payloads.
  **Why:** Handshake: echo `hub.challenge` when `hub.verify_token` matches. Signature: HMAC-SHA256 of the raw body with the app secret, compared with the value after `sha256=`. Failed deliveries are retried immediately then at decreasing frequency for up to 7 days, then dropped; this produces duplicates. POSTs may be batched (up to 1,000 updates) but not always. Payloads up to 3 MB. No API returns historical webhooks. Meta documents no ordering guarantee between webhook events, and no response-time limit (so respond fast and do the model work asynchronously). mTLS is offered; Meta warns its IP ranges change. The app must be in Live mode for some webhooks. Each outgoing message produces up to sent/delivered/read status webhooks; message IDs have the `wamid.` form.
  **Source:** [Create a webhook endpoint](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint.md) and [Webhooks overview (Cloud API guide)](https://developers.facebook.com/docs/whatsapp/cloud-api/guides/set-up-webhooks) - Meta, undated, read 2026-12-07; [messages webhook reference](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages.md) - Meta, undated.
  **Confidence:** high; ordering "not documented" rather than "not guaranteed".

- **Rule:** Send a read receipt plus typing indicator when you start working on a reply, and only if you will actually reply.
  **Why:** One POST to `/{phone-number-id}/messages` with `status: "read"`, the inbound `message_id`, and `typing_indicator: {type: "text"}` marks the message read and shows "typing" until you reply or 25 seconds pass. Meta advises using it when the reply may take a few seconds.
  **Source:** [Typing indicators](https://developers.facebook.com/documentation/business-messaging/whatsapp/typing-indicators.md) - Meta, undated, read 2026-12-07.
  **Confidence:** high

- **Rule:** Use only supported outbound types and respect size limits: text (max 4,096 characters), image, audio, video, document, sticker, location, contacts, reply buttons (max 3), lists, CTA URL button, Flows, location/address requests, reactions, contextual reply (quote).
  **Why:** These are the service message types Meta lists as sendable inside the window. Text supports link preview for the first URL only when `preview_url` is true. WhatsApp text formatting uses `*bold*`, `_italic_`, `~strike~`, backtick code, `-`/`1.` lists and `>` quotes.
  **Source:** [Send messages](https://developers.facebook.com/docs/whatsapp/cloud-api/guides/send-messages); [Text messages](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/text-messages.md) - Meta, undated; [How to format your messages](https://faq.whatsapp.com/539178204879377) - WhatsApp Help Center, undated.
  **Confidence:** high

- **Rule:** Download inbound media at once, with the access token, and respect type/size limits.
  **Why:** `GET /{media-id}` returns a temporary URL valid 5 minutes; fetching it needs `Authorization: Bearer`; a 404 means re-request the URL, then renew the token. Media IDs from webhooks last 7 days (30 days if you uploaded). Limits: audio 16 MB, image 5 MB (JPEG/PNG/static WebP, 4,096 px max edge), video 16 MB, document 100 MB, inbound media message 100 MB (error 131052). Audio formats: AAC, AMR, MP3, M4A, OGG with Opus (mono). The audio webhook has `audio.voice = true` for voice notes recorded in WhatsApp (example MIME `audio/ogg; codecs=opus`).
  **Source:** [Media](https://developers.facebook.com/documentation/business-messaging/whatsapp/business-phone-numbers/media.md); [Audio message webhook](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/audio.md) - Meta, undated, read 2026-12-07.
  **Confidence:** high

- **Rule:** Use templates only for what truly needs them (follow-ups outside the window), pick the category honestly, and expect category auto-correction.
  **Why:** Approval decisions take up to 24 hours (webhook `message_template_status_update`). Utility must be non-promotional and tied to a user action; mixed or unclear content counts as marketing; authentication is OTP-only. Miscategorized utility templates are switched to marketing (one day's notice, none for warned accounts); templates that should be authentication are rejected from 2026-12-01. Variables must be sequential `{{1}}`, not start or end the message, and need sample values; asking for full card, bank or national ID numbers is rejected; duplicates are rejected. Quality (GREEN/YELLOW/RED/UNKNOWN) falls on negative user feedback or low read rates and can lead to pacing, pausing or disabling.
  **Source:** [Template categorization](https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/template-categorization.md); [Template review](https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/template-review.md); [Template quality](https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/template-quality.md) - Meta, undated, read 2026-12-07.
  **Confidence:** high

- **Rule:** Plan outbound volume against the portfolio messaging limit and the throughput cap.
  **Why:** The limit counts unique users messaged outside the customer service window per moving 24 h, at business-portfolio level (all numbers share it). New portfolios start at 250; business verification (or partner-led verification, or 2,000 delivered template messages to unique users in 30 days with high quality) lifts it to 2,000; then 10,000, 100,000, unlimited via automatic scaling (needs high quality and use of at least half the limit in 7 days). Default throughput is 80 messages per second per number (inbound and outbound), 1,000 mps by automatic upgrade for large senders; numbers also used by the WhatsApp Business app are fixed at 20 mps. A pair rate limit can trigger if you send too much to one user.
  **Source:** [Messaging limits](https://developers.facebook.com/documentation/business-messaging/whatsapp/messaging-limits.md); [Throughput](https://developers.facebook.com/documentation/business-messaging/whatsapp/throughput.md) - Meta, undated, read 2026-12-07.
  **Confidence:** high (the page does not say whether user-initiated chats count).

- **Rule:** Register the number through the API with a 6-digit two-step PIN and keep tokens as long-lived system-user tokens.
  **Why:** The number must first be added and verified in WhatsApp Manager; registration is API-only (`POST /{phone-number-id}/register` with the PIN), capped at 10 requests per number per 72 hours. Display names need approval (name changes: 10 per 30 days; re-register within 14 days of approval). Tokens: a system-user token with `business_management`, `whatsapp_business_management`, `whatsapp_business_messaging`, with access granted to both the WhatsApp Business Account and the Messaging account (otherwise error 200); user tokens expire in hours and are for tests only.
  **Source:** [Register a phone number](https://developers.facebook.com/documentation/business-messaging/whatsapp/business-phone-numbers/registration.md); [Display names](https://developers.facebook.com/documentation/business-messaging/whatsapp/display-names.md); [Access tokens](https://developers.facebook.com/documentation/business-messaging/whatsapp/access-tokens.md) - Meta, undated, read 2026-12-07.
  **Confidence:** high

- **Rule:** If the business already uses the WhatsApp Business app on that number, check coexistence before moving it to the API.
  **Why:** Coexistence lets one number work in both the app and Cloud API via Embedded Signup, syncing contacts, six months of 1:1 history, and mirroring app-sent messages. The page lists these eligibility conditions: app version 2.24.17+, the integrator is a Solution Partner or Tech Provider, reliable webhook, Embedded Signup. Limits: throughput 20 mps; disappearing/view-once messages and broadcast lists off for 1:1 chats; groups do not sync; calls and catalogs unsupported on Cloud API; the connection drops if the primary phone is inactive about 14 days (`PRIMARY_INACTIVITY`). Without coexistence, moving a number to the API takes it off the app.
  **Source:** [Onboard Business app users (coexistence)](https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/onboarding-business-app-users.md) - Meta, undated, read 2026-12-07.
  **Confidence:** medium (supported countries not stated on the page; the last point about leaving the app is my reading of the registration page and standard behaviour, not an explicit sentence).

- **Rule:** When a human and a bot share a number, decide the thread owner explicitly, and have non-owners stay silent.
  **Why:** Meta's conversation routing defines a thread owner (the only one allowed to message the user), standby partners that get copies but must not reply, and an escalation partner that can take control; API actions are pass, release, take. Meta Business Agent (Meta's own AI, billed per token, about 4-5 US cents per message) becomes primary responder if enabled and pushes earlier integrations to standby, so check routing if the business ever turns it on.
  **Source:** [Conversation routing overview](https://developers.facebook.com/documentation/business-messaging/whatsapp/conversation-routing/overview.md); [Prepare before enabling Meta Business Agent](https://developers.facebook.com/documentation/business-messaging/whatsapp/conversation-routing/prepare-before-enabling-meta-business-agent.md) - Meta, undated, read 2026-12-07.
  **Confidence:** medium (the Thread Control pages themselves were not read).

### Instagram (messaging API)

- **Rule:** Use an Instagram professional (Business or Creator) account and reply only after the user messages first.
  **Why:** Standard window 24 h; up to 7 days after the first message following a Click-to-Direct ad. Group chats are unsupported; one customer per conversation. Requests-folder conversations inactive 30 days are not returned by the API. Creator accounts must make an Instagram Conversations API request before they can receive webhooks.
  **Source:** [Instagram Messaging overview](https://developers.facebook.com/documentation/business-messaging/instagram-messaging/overview) and [Messaging API (Instagram Login)](https://developers.facebook.com/docs/instagram-platform/instagram-api-with-instagram-login/messaging-api) - Meta, undated, read 2026-12-07.
  **Confidence:** high

- **Rule:** Use the Human Agent tag only for replies written by a person who needs more time, not for automated sends.
  **Why:** It gives a separate 7-day window; the Messenger policy page describes it as for manual responses. Using tags outside approved use cases is a violation.
  **Source:** [Messenger Platform policy overview](https://developers.facebook.com/docs/messenger-platform/policy/policy-overview) - Meta, undated, read 2026-12-07; Instagram overview above.
  **Confidence:** medium (Instagram page says the tag "has its own rules" without listing them).

- **Rule:** Respect Instagram message formats and limits.
  **Why:** Text up to 1,000 bytes (UTF-8, so accents and emoji consume more); images PNG/JPEG up to 8 MB (up to 10 per request); audio AAC/M4A/WAV/MP4 up to 25 MB; video up to 25 MB; PDF up to 25 MB; reactions and the heart sticker. Rate limits per professional account: Send API text/links/reactions/stickers 300 calls/s, audio/video 10 calls/s, Conversations API 2 calls/s, private replies 100 calls/s (Live) and 750 calls/h (posts/reels); a per-thread limit exists with no number given. Delivered API messages show as unread in the app until a reply is sent.
  **Source:** [Messaging API (Instagram Login)](https://developers.facebook.com/docs/instagram-platform/instagram-api-with-instagram-login/messaging-api); [Messenger Platform rate limiting](https://developers.facebook.com/documentation/business-messaging/messenger-platform/overview/rate-limiting) - Meta, undated, read 2026-12-07.
  **Confidence:** high (third-party blogs quote a different text-send figure of 100/s; the Meta page said 300).

- **Rule:** Subscribe to the messaging webhooks you need, validate signatures, answer fast, handle duplicates, and store events yourself.
  **Why:** Fields: `messages`, `messaging_optins`, `messaging_postbacks`, `messaging_reactions`, `messaging_referrals`, `messaging_seen`. Meta's webhook overview requires signature validation, a prompt HTTPS success response and duplicate handling and states there is no historical store; shared media arrives as a URL only.
  **Source:** [Instagram webhooks](https://developers.facebook.com/docs/instagram-platform/webhooks) and [Messaging API](https://developers.facebook.com/docs/instagram-platform/instagram-api-with-instagram-login/messaging-api) - Meta, undated, read 2026-12-07.
  **Confidence:** medium (retry and ordering behavior not documented on pages read).

- **Rule:** Pick the API variant and plan App Review according to whose accounts you serve.
  **Why:** Unified Login is recommended for new integrations; Instagram Login (`graph.instagram.com`, `instagram_business_basic` + `instagram_business_manage_messages`) needs no Facebook Page; Facebook Login needs a linked Page and `instagram_manage_messages`, `pages_manage_metadata`, `pages_showlist`, `business_management`. Standard Access covers accounts you own/manage or that have a role on the app; Advanced Access (App Review, and Business Verification when app users lack a role) is needed for other businesses' accounts. Long-lived tokens last 60 days and can be refreshed.
  **Source:** [Instagram Platform overview](https://developers.facebook.com/docs/instagram-platform/overview); [Instagram Messaging overview](https://developers.facebook.com/documentation/business-messaging/instagram-messaging/overview) - Meta, undated, read 2026-12-07.
  **Confidence:** medium (the two pages list different permission sets for different API variants).

- **Rule:** For automated Instagram chats, disclose automation (at the start, after a long gap, and when a human hands back to the bot) and always provide a route to a human.
  **Why:** Meta requires disclosure where law requires it (it names California and Germany) and recommends it everywhere (example wording: you are talking to a bot); apps must provide a human path, via a custom inbox (single app) or the Handover Protocol (multiple apps).
  **Source:** [Instagram Messaging overview](https://developers.facebook.com/documentation/business-messaging/instagram-messaging/overview); [Messenger Platform policy overview](https://developers.facebook.com/docs/messenger-platform/policy/policy-overview) - Meta, undated, read 2026-12-07. The Messenger page also says automated bots must respond to user input within 30 seconds and violations must be fixed within 7 days.
  **Confidence:** high for disclosure and human path; medium that the 30-second rule applies on Instagram (it is on the Messenger page).

### Telegram (Bot API)

- **Rule:** Use a webhook (HTTPS; ports 443, 80, 88 or 8443) with a `secret_token`, or polling, never both.
  **Why:** `getUpdates` does not work while a webhook is set. `secret_token` (1-256 chars) is echoed in `X-Telegram-Bot-Api-Secret-Token` so you can verify the caller. Default `max_connections` is 40 (range 1-100). On non-2xx Telegram retries a limited number of times (count not stated). Undelivered updates are kept at most 24 hours.
  **Source:** [Telegram Bot API](https://core.telegram.org/bots/api) - Telegram, Bot API 10.5 dated 2026-11-22, read 2026-12-07.
  **Confidence:** high

- **Rule:** Stay within Telegram's sending limits and file limits.
  **Why:** About 1 message per second to one chat, 20 per minute in a group, about 30 per second for bulk sends (paid broadcasts raise this to 1,000/s at 0.1 Stars per extra message, with minimum balance and user thresholds); download via `getFile` up to 20 MB, upload up to 50 MB. `sendMessage` text is 1-4096 characters.
  **Source:** [Bots FAQ](https://core.telegram.org/bots/faq); [Bot API](https://core.telegram.org/bots/api) - Telegram, undated / 2026-11-22.
  **Confidence:** high

- **Rule:** In groups, remember privacy mode is on by default; a business bot normally lives in private chats.
  **Why:** With privacy mode on, a bot sees only commands addressed to it, replies to its messages and a few other cases; it always sees private chats. Turning it off requires re-adding the bot to the group. Bots never see other bots' messages. Telegram Business "Secretary Mode" lets a user connect a bot to their own account (handle `business_connection_id`, `business_message` updates, check `rights`).
  **Source:** [Bot features](https://core.telegram.org/bots/features); [Bots FAQ](https://core.telegram.org/bots/faq) - Telegram, undated, read 2026-12-07.
  **Confidence:** high

## Go-live checklist per channel

Marked **[HUMAN]** = only a person with authority over the business or phone can do it (identity, legal acceptance, payment, OTP codes, device access). Everything else can be done or scripted by the agent builder once the human provides access.

### WhatsApp
1. **[HUMAN]** Meta Business portfolio exists and the owner is admin; business details (legal name, address, website, tax ID) match legal documents.
2. **[HUMAN]** Business verification in Meta Business Suite (uploads legal documents and confirms by email/phone/domain). Needed to reach the 2,000 messaging limit and for display-name-related reviews. Accepted documents for Argentina: a third-party source mentions the tax registration with CUIT; confirm against Meta's own list. Review time reported by third parties: 3-5 business days, up to 14.
3. **[HUMAN]** Choose and own a phone number that can receive an SMS/voice code, and that is not tied to a personal WhatsApp account (or decide on coexistence if it runs the Business app today).
4. **[HUMAN]** Accept Meta's terms (WhatsApp Business Platform terms and policies), and add a **payment method** (service messages are charged from 2026-10-01 beyond the free tier).
5. Create a Meta app with the WhatsApp use case; add the number in WhatsApp Manager. **[HUMAN]** enter the verification code; **[HUMAN]** set the 6-digit two-step PIN (store it in the secrets manager); register via API.
6. Display name submitted and approved (`phone_number_name_update`). Business profile filled, including a support contact.
7. Create a system user and a long-lived token with the three permissions, granting it both the WhatsApp Business Account and the Messaging account. **[HUMAN]** approves the system user in Business Settings; the token is stored only as a secret.
8. Webhook: public HTTPS URL, verify token, app secret stored, signature verification and dedupe working, subscribed to `messages`; app in Live mode.
9. Store BSUID as the primary user key.
10. Templates for outside-window follow-ups submitted and approved; opt-in capture method and wording defined **[HUMAN decision]**.
11. Tests: inbound text, voice note, image, document; typing indicator; 24-hour window expiry; human takeover pause; failed send handling.
12. Privacy notice/first-message disclosure approved by the business **[HUMAN]**.

### Instagram
1. **[HUMAN]** Instagram account is Professional (Business or Creator); if using Facebook Login, linked to a Facebook Page.
2. **[HUMAN]** Enable access to messages for connected tools in the Instagram app settings (not verified on the pages I read; listed as a typical step, see "Could not verify").
3. Meta app with Instagram product; **[HUMAN]** the account owner logs in and grants `instagram_business_manage_messages` (or the Facebook Login equivalents). If the app serves only accounts you own or have a role on, Standard Access may suffice; otherwise **[HUMAN]** complete App Review and Business Verification for Advanced Access.
4. Webhook configured and subscribed to `messages` (plus postbacks/seen as needed); long-lived token refresh before 60 days.
5. Human path built (custom inbox or Handover Protocol); automation disclosure message set.
6. Test with an app role account: text under 1,000 bytes, image, voice, reply after 24 h fails as expected.

### Telegram
1. **[HUMAN]** Owner creates the bot with BotFather (`/newbot`) or hands the token to the builder via secure channel; token kept secret (`/token` regenerates it).
2. Set webhook with `secret_token`; confirm with `getWebhookInfo`.
3. Set bot description/about text, commands (`/start`, `/help`) and privacy mode as needed.
4. If business-account mode is wanted: **[HUMAN]** the account owner connects the bot in Telegram's business settings and enables Secretary Mode in BotFather.

## Conversation design practices

Note on evidence: for Part B, primary platform sources are thin. Many practices below come from vendor or consultancy publications, and some are my own design inference from the platform rules; each is labelled in Confidence.

- **Rule:** Buffer consecutive inbound messages from the same customer for a few seconds and answer once.
  **Why:** On WhatsApp each message arrives as its own webhook event, so without buffering the agent replies to every fragment. A popular pattern: dedupe on message ID, append to a per-sender buffer, record the last-message time, wait about 3 seconds, abort if a newer message arrived, otherwise take a short per-sender lock (30 s in that template), merge buffered text, reply once, release the lock. Window length varies by template (3 s to 60 s); tune to how your customers type, and keep the typing indicator on while waiting. Needs durable storage (Redis or a table), not in-memory state.
  **Source:** [Debounce and buffer WhatsApp AI replies with Redis and Gemini](https://n8n.io/workflows/19116-debounce-and-buffer-whatsapp-ai-replies-with-redis-and-google-gemini/) - n8n community template, undated ("last update 3 months ago" on the page), read 2026-12-07.
  **Confidence:** medium (community template; the mechanism is sound, the numbers are examples).

- **Rule:** Treat voice notes, images and documents as first-class inputs: detect them, fetch them immediately, transcribe or interpret, and tell the customer what you understood.
  **Why:** Voice notes are flagged (`audio.voice`) and arrive as OGG/Opus; media URLs expire in 5 minutes. Echo a short paraphrase of a transcript ("I understood you want X, right?") before acting on money, dates or addresses, since speech recognition errs on names and numbers. For unsupported or oversized files, reply with what you can accept rather than failing silently (inbound unsupported content arrives as `type: unsupported`).
  **Source:** [Audio message webhook](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/audio.md); [Media](https://developers.facebook.com/documentation/business-messaging/whatsapp/business-phone-numbers/media.md) - Meta, undated. The echo-back advice is my inference.
  **Confidence:** high for the platform facts; low for the echo-back practice (no source).

- **Rule:** Use the quoted-message reference when a customer replies to an old message, and when it is not available ask which item they mean.
  **Why:** WhatsApp lets users quote a previous message and the API lets the business reply in context. On the text-message webhook page I read, `context.id` is documented only for the "Message business" button case and for forwarded messages, not for general quoted replies; so I could not confirm that your inbound payload will carry the quoted message ID in every case. Keep your own message log keyed by `wamid` so you can resolve it when present, and fall back to a clarifying question.
  **Source:** [Text message webhook](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/text.md); [Send messages](https://developers.facebook.com/docs/whatsapp/cloud-api/guides/send-messages) - Meta, undated.
  **Confidence:** low (general reply context not confirmed in payload docs).

- **Rule:** Out of hours, still answer what the agent can answer, state when a human will respond, and capture the details a human needs; never promise a time the business has not set.
  **Why:** Inside the 24-hour window the agent may answer at any time (policy allows automation there); the human step is what is unavailable. Pass escalations only when staff are available, otherwise offer a ticket, callback or message, as handoff guidance recommends. Store business hours and a holiday calendar as configuration the agent reads, not as prose in the prompt.
  **Source:** [WhatsApp Business Messaging Policy](https://whatsappbusiness.com/es-la/policy/) - Meta, updated 2026-09-23; [Best practices for initiating chatbot-to-human handoff](https://www.techtarget.com/enterprise-software/tip/Best-practices-for-initiating-chatbot-to-human-handoff) - TechTarget, 2022-05-03.
  **Confidence:** medium (hours handling is inferred from these sources, not stated by either).

- **Rule:** Write short, plain messages that ask one thing at a time, use buttons or a list when choices are few, and format with WhatsApp's own markup.
  **Why:** Platform constraints: reply buttons max 3, text 4,096 characters (Instagram 1,000 bytes), only `*bold*`, `_italic_`, lists and `>` quotes (no Markdown headings or tables). Vendor guidance (Landbot, Google Business Messages, Meta business best-practices page) agrees on brevity with warmth, brand-matched formal or informal tone, and not overwhelming the customer; I found no authoritative numeric limit for ideal message length or emoji use. Use the customer's language and register (in Argentina, a business choosing "vos" vs "usted" is a brand decision to ask the owner).
  **Source:** [Send messages](https://developers.facebook.com/docs/whatsapp/cloud-api/guides/send-messages) - Meta; [How to format your messages](https://faq.whatsapp.com/539178204879377) - WhatsApp; [WhatsApp chatbot best practices](https://landbot.io/blog/whatsapp-chatbot-best-practices) - Landbot, undated (read via search summary only).
  **Confidence:** medium for constraints; low for style advice.

- **Rule:** Tell the customer in the first message that they are chatting with an AI assistant of the business, and say how to reach a person.
  **Why:** Instagram/Messenger docs require disclosure where law requires it and recommend it generally; EU AI Act Article 50 requires that people be informed they are interacting with an AI system, at the latest at first interaction, unless obvious from context, applying from 2026-08-02. WhatsApp's policy requires an escalation path. Re-disclose after a long gap or when a human hands back to the bot (Instagram guidance). A short line works: who the assistant is, what it can do, how to ask for a person.
  **Source:** [Instagram Messaging overview](https://developers.facebook.com/documentation/business-messaging/instagram-messaging/overview) - Meta; [EU AI Act, Article 50](https://artificialintelligenceact.eu/article/50/) - Future of Life Institute (unofficial text), undated; [CMS summary of the Digital Omnibus agreement](https://cms.law/en/esp/legal-updates/eu-ai-act-developments-key-political-agreement-on-the-digital-omnibus-on-ai-implementation-timeline-and-transparency-consultation) - CMS, May 2026.
  **Confidence:** high for the rule; medium on exact EU timing (the May 2026 political deal reportedly left the chatbot-disclosure duty at 2026-08-02 and moved only the watermarking duty to 2026-12-02; I did not confirm formal adoption).

- **Rule:** Qualify leads with a short, adaptive set of questions, starting with the customer's need and asking budget or timing only when it is relevant, and stop as soon as you can route the lead.
  **Why:** BANT (budget, authority, need, timing) is the simplest lead-triage framework and the easiest to semi-automate; CHAMP (challenges, authority, money, prioritization) leads with the problem and defers budget; MEDDIC is for long enterprise deals and is not a fit for a chat agent. For an SMB LATAM sales chat, translate to 3-5 captured fields: what they want (need/product), quantity or size, timing, location, and a way to follow up, plus "who decides" only for B2B. Intercom's own qualification outcome counts a lead when it matches criteria and is routed (booking a call, starting a trial) and counts disqualification as a separate outcome, which suggests designing explicit end states: qualified-routed, disqualified-politely, needs-human. "When to stop asking" has no authoritative source: my rule of thumb is stop when the next question would not change the routing, after two unanswered or evaded questions, and never ask for sensitive data (ID numbers, card data, health).
  **Source:** [Lead qualification frameworks](https://www.copper.com/resources/lead-qualification-frameworks) - Copper, undated (read via search summary only); [Fin AI Agent outcomes](https://www.intercom.com/help/en/articles/8205718-fin-ai-agent-outcomes) - Intercom, undated, read 2026-12-07.
  **Confidence:** medium for framework descriptions; low for the chat translation and stop rules.

- **Rule:** Hand off to a human on explicit request, anger or distress, high-stakes topics, repeated failure, or when the agent lacks an approved answer; do it early and warmly.
  **Why:** Intercom's Fin always hands off for self-harm, harmful content involving minors, jailbreaks and high-risk medical, legal or financial advice, and offers or forces escalation on frustration. Twilio's guidance: escalate on explicit request, high-stakes tasks, a second failed attempt, or a sentiment shift. TechTarget: define triggers on user preference, urgency, complexity and known failure points.
  **Source:** [Fin AI Agent explained](https://www.intercom.com/help/en/articles/7120684-fin-ai-agent-explained) - Intercom, undated; [How to design an AI-to-human handoff that preserves context](https://www.twilio.com/en-us/blog/insights/ai-to-human-handoff-context) - Twilio, 2026-09-22; [TechTarget](https://www.techtarget.com/enterprise-software/tip/Best-practices-for-initiating-chatbot-to-human-handoff) - 2022-05-03.
  **Confidence:** medium (vendor sources, consistent with each other).

- **Rule:** Pass a short structured summary to the human, not the raw transcript, and tell the customer what happens next.
  **Why:** Twilio recommends customer identifiers, a short summary of what the customer wants, what was tried and what remains, plus business fields such as order number; long transcripts get skimmed. TechTarget: say that a handoff is starting, the expected wait and the agent's name, check that someone is available, otherwise offer a callback or message. Suggested payload: customer ID (BSUID + display name), channel, language, intent, captured fields, what the bot already answered, sentiment flag, trigger reason, timestamps. Customer wording: "I'm passing you to [team]; they will reply here by [time]; I've shared what you told me so you won't need to repeat it." Write what the human learned back to the customer record.
  **Source:** [Twilio](https://www.twilio.com/en-us/blog/insights/ai-to-human-handoff-context) - 2026-09-22; [TechTarget](https://www.techtarget.com/enterprise-software/tip/Best-practices-for-initiating-chatbot-to-human-handoff) - 2022-05-03.
  **Confidence:** medium

- **Rule:** Make the bot silent while a human owns the chat, and resume only on an explicit release or timeout.
  **Why:** Meta's conversation routing says only the thread owner may message the user. In a self-built agent, implement the equivalent: a per-conversation state (`bot`, `human`, `closed`) in durable storage checked before every reply; set it to `human` at handoff and also when a staff message appears from the business's own app (coexistence mirrors app-sent messages to your webhook; my inference is that this mirrored message is the signal to pause); resume on a staff "release" action or after an agreed idle time, with a re-disclosure line. Keep the bot passively logging inbound messages while paused, and remind staff after N minutes without a reply.
  **Source:** [Conversation routing overview](https://developers.facebook.com/documentation/business-messaging/whatsapp/conversation-routing/overview.md) - Meta, undated; [Onboard Business app users](https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/onboarding-business-app-users.md) - Meta, undated.
  **Confidence:** medium for Meta's model; low for the specific pause triggers (my design).

- **Rule:** When the agent does not know, say so, offer the human path, and never invent policy, price, stock, delivery dates, discounts or commitments.
  **Why:** In Moffatt v. Air Canada (BC Civil Resolution Tribunal, 2024-02-14) the airline had to honor what its chatbot said; the tribunal treated the bot as part of the company's website and held the company responsible for its accuracy. Intercom's practice is to write explicit guidance entries (e.g., escalate refund requests, ask for purchase date before answering) and to test them; I found no vendor text that forbids promises, so write the rule yourself: prices and availability only from the business's current source (catalog, price list), with a "price as of" date; no discounts, refunds, exceptions or delivery dates unless a human-approved rule or tool returns them; complaints get empathy, a record and a human, not an argument; legal, medical, safety or payment-dispute topics go straight to a human.
  **Source:** [BC tribunal confirms companies remain liable for information provided by AI chatbot](https://www.americanbar.org/groups/business_law/resources/business-law-today/2024-february/bc-tribunal-confirms-companies-remain-liable-information-provided-ai-chatbot/) - American Bar Association, Feb 2024; [Fin guidance best practices](https://www.intercom.com/help/en/articles/10560969-fin-guidance-best-practices) - Intercom (read via search summary only).
  **Confidence:** high for liability principle (persuasive, not binding outside BC); medium for the operational rules.

- **Rule:** Track resolution, handoff reasons, post-handoff outcome, re-contact, response time and CSAT together, and read each against the others.
  **Why:** Intercom defines involvement rate (involved / all conversations), resolution rate (resolved / involved), automation rate (resolved / all, = involvement x resolution); a 2026 definition change moved resolution from 33% to 50% in Intercom's own example while automation stayed at 25%, so always compare like with like. Intercom counts a resolution as confirmed (customer signals it worked) or assumed (customer leaves without asking for more); assumed resolutions can overstate success, so pair them with a re-contact rate. Containment (no handoff) hides failures and rises if you hide the human option. Practitioner sources suggest reporting handoffs by reason (a rule-required handoff is the bot working as designed, a handoff after repeated failures is not), scoring handoff quality (arrived with context, time to first human reply, repeat-information rate), and always showing CSAT response rate. For a lead-gen agent add: qualified-lead rate, qualified-to-meeting/sale rate, and time from first message to human follow-up. Quoted vendor benchmarks (containment 65-85%, CSAT 70-80%, escalation 15-30%) come from a single blog and should not be used as targets.
  **Source:** [Update to Fin performance metrics](https://www.intercom.com/help/en/articles/15599377-update-to-fin-performance-metrics) - Intercom, 2026 (rollout July 2026); [Fin AI Agent outcomes](https://www.intercom.com/help/en/articles/8205718-fin-ai-agent-outcomes) - Intercom, undated; [Twilio](https://www.twilio.com/en-us/blog/insights/ai-to-human-handoff-context) - 2026-09-22; metrics roundup via search: [Netguru](https://www.netguru.com/blog/chatbot-kpis), [Ada](https://www.ada.cx/blog/why-customer-service-leaders-are-sounding-the-alarm-on-containment-rate/) (the Ada page returned 404 when fetched; only its search summary was used).
  **Confidence:** medium (vendor definitions; the "assumed resolution" 24-hour rule is from a search summary of Intercom's pricing/community pages, and the outcomes page I read did not mention it).

- **Rule:** Collect and keep the minimum chat data, tell people what you do with it, set a retention period, restrict access, and have a procedure for access, correction and deletion requests. This is not legal advice; confirm with a local lawyer.
  **Why:** Argentina (Ley 25.326, AAIP as regulator): consent is generally required to include data in a database, with exceptions (e.g., contractual relationships, contact-type data); sensitive data (health, religion, politics, sex life, etc.) cannot be required and generally should not be recorded; data subjects can ask what you hold and must receive it free within 10 calendar days of a written request, and can request correction (5 business days) or deletion; controllers must state people's rights and the right to complain to the AAIP before collecting data. AAIP's 2024 guide on responsible AI recommends transparency, pre-deployment impact assessment and security. A comprehensive reform bill is pending, not law, as far as I found (several 2026 bills). EU GDPR (applies if you serve people in the EU): lawfulness, purpose limitation, minimization, storage limitation, security, accountability; at collection give identity and contact, purposes and legal basis, recipients, international transfers, retention period, rights, and the right to complain; solely automated decisions with legal or similar effects need disclosure of the logic involved. WhatsApp's own opt-in rule makes you responsible for local-law compliance. Builder checklist: privacy notice link in the first message or profile; do not log card/ID numbers; redact before sending text to model providers where feasible; retention job (e.g., delete or anonymize after the period the business sets); export/delete by BSUID or phone; log who accessed chats; keep processors (n8n host, model provider, WhatsApp provider) listed.
  **Source:** [Ley 25.326 explained (Derecho Facil)](https://www.argentina.gob.ar/justicia/derechofacil/leysimple/datos-personales) - Argentine Ministry of Justice, undated; [AAIP guide for responsible AI](https://www.argentina.gob.ar/noticias/guia-de-la-aaip-para-usar-la-inteligencia-artificial-de-manera-responsable) - AAIP/argentina.gob.ar, 2024-09-27; [GDPR Art. 5](https://gdpr-info.eu/art-5-gdpr/) and [Art. 13](https://gdpr-info.eu/art-13-gdpr/) - gdpr-info.eu, undated; [Getting opt-in](https://developers.facebook.com/documentation/business-messaging/whatsapp/getting-opt-in.md) - Meta; reform status from a search summary of IAPP/Marval/MoFo items (not opened).
  **Confidence:** medium (Argentine summary is a plain-language government page, not the statute text; the statute fetch failed).

## Could not verify

- **Any WhatsApp price per message.** Rate cards are CSV/PDF files (ARS and USD) that I did not open. Do not hard-code prices.
- **Phone-number quality rating and tier consequences.** The template-quality page covers templates only; the phone-number quality page was not read.
- **Whether user-initiated conversations count toward the 250/2,000 messaging limit.** The messaging-limits page defines the limit for messages outside the window and is silent on user-initiated chats.
- **Webhook ordering** (WhatsApp and Instagram): not documented on pages read. Instagram webhook retry behavior also not documented there.
- **A WhatsApp rule requiring AI disclosure.** Not found on the Messaging Policy, Terms or docs I read. The human-escalation requirement is on the Messaging Policy; the claim that bots must be "ancillary" is respond.io's wording, not Meta's.
- **How Meta applies Terms 4.7 to ordinary business bots built on a third-party LLM.** The text targets AI providers delivering AI as core functionality; enforcement practice unknown.
- **Coexistence availability by country** (Argentina not confirmed) and whether a self-builder without Tech Provider status can use it: the page lists "Solution Partner or Tech Provider" as a condition.
- **Business verification document list for Argentina.** Meta's own list was not found; Argentine CUIT/tax-registration details and review times are from third-party guides (360dialog, Telnyx, Tecnom, others via search). Note that Argentina's tax agency name changed from AFIP to ARCA; check current wording.
- **Instagram:** the human-agent tag rules in detail, the exact App Review steps and Business Verification trigger for each API variant, and the "allow access to messages" toggle in the Instagram app (typical steps, not on pages read). Also the 30-second response rule on Instagram specifically (it is on the Messenger policy page).
- **Instagram text-send rate limit**: Meta's page gave 300 calls/s; some third-party guides say 100; the discrepancy was not resolved.
- **Quoted-reply context in inbound WhatsApp payloads** for ordinary replies to old messages (see Conversation design).
- **Telegram:** exact webhook retry count, `sendChatAction` typing duration, and whether Telegram Business needs a Premium subscription (not mentioned on the features page).
- **Argentine specifics not confirmed from the statute:** database registration duties with the AAIP for a small business, rules on international transfers of chat data to foreign cloud/LLM providers, retention periods. Statute fetch (Infoleg) failed twice. Status of the Ley 25.326 reform and AI bills rests on a search summary.
- **EU AI Act:** formal adoption of the Digital Omnibus amendments not confirmed; Article 50 text read on an unofficial mirror.
- **Argentine consumer-law duties for chat sales** (information, right of withdrawal) were not researched.
- **Benchmarks** for CSAT, containment, escalation: only one vendor blog; unverified and not recommended as targets.
- **Meta Business Agent** country availability and the `ai-enabled-numbers` page (returned "not found").
- Intercom 24-hour "assumed resolution" rule: from search summary, not the pages fetched. Google's Business Messages design pages I tried returned unrelated RCS marketing content, so Google conversation-design guidance is not used.

## Sources

All read 2026-12-07 unless noted.

**Meta (WhatsApp)**
1. [Send messages (Cloud API guide)](https://developers.facebook.com/docs/whatsapp/cloud-api/guides/send-messages) - Meta for Developers, undated.
2. [Pricing on the WhatsApp Business Platform](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing.md) - Meta, undated (lists changes up to 2027-01-01).
3. [AI Providers (pricing policy)](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing/ai-providers.md) - Meta, undated; references terms updated 2026-01-15, rates 2026-10-15.
4. [Create a webhook endpoint](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint.md) - Meta, undated.
5. [Webhooks overview (Cloud API guide)](https://developers.facebook.com/docs/whatsapp/cloud-api/guides/set-up-webhooks) - Meta, undated.
6. [messages webhook reference](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages.md), [text](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/text.md), [audio](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/audio.md) - Meta, undated.
7. [Messaging limits](https://developers.facebook.com/documentation/business-messaging/whatsapp/messaging-limits.md) - Meta, undated.
8. [Throughput](https://developers.facebook.com/documentation/business-messaging/whatsapp/throughput.md) - Meta, undated.
9. [Obtaining user opt-in](https://developers.facebook.com/documentation/business-messaging/whatsapp/getting-opt-in.md) - Meta, undated.
10. [Typing indicators](https://developers.facebook.com/documentation/business-messaging/whatsapp/typing-indicators.md) - Meta, undated.
11. [Media](https://developers.facebook.com/documentation/business-messaging/whatsapp/business-phone-numbers/media.md) - Meta, undated.
12. [Text messages](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/text-messages.md) - Meta, undated.
13. [Template categorization](https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/template-categorization.md), [Template review](https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/template-review.md), [Template quality](https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/template-quality.md) - Meta, undated.
14. [Register a phone number](https://developers.facebook.com/documentation/business-messaging/whatsapp/business-phone-numbers/registration.md), [Display names](https://developers.facebook.com/documentation/business-messaging/whatsapp/display-names.md), [Access tokens](https://developers.facebook.com/documentation/business-messaging/whatsapp/access-tokens.md) - Meta, undated.
15. [Business-scoped user IDs](https://developers.facebook.com/documentation/business-messaging/whatsapp/business-scoped-user-ids.md) - Meta, undated (changes April-November 2026).
16. [Onboard Business app users (coexistence)](https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/onboarding-business-app-users.md) - Meta, undated.
17. [Conversation routing overview](https://developers.facebook.com/documentation/business-messaging/whatsapp/conversation-routing/overview.md) and [Prepare before enabling Meta Business Agent](https://developers.facebook.com/documentation/business-messaging/whatsapp/conversation-routing/prepare-before-enabling-meta-business-agent.md) - Meta, undated.
18. [WhatsApp Business Messaging Policy](https://whatsappbusiness.com/es-la/policy/) - Meta/WhatsApp, updated 2026-09-23.
19. [Meta Terms for WhatsApp Business Platform](https://www.facebook.com/legal/Meta-Terms-for-WhatsApp-Business-Platform) - Meta, updated 2026-09-23.
20. [How to format your messages](https://faq.whatsapp.com/539178204879377) - WhatsApp Help Center, undated.
21. [Documentation index (llms.txt)](https://developers.facebook.com/documentation/business-messaging/whatsapp/llms.txt) - Meta, undated.

**Meta (Instagram / Messenger)**
22. [Instagram Messaging overview](https://developers.facebook.com/documentation/business-messaging/instagram-messaging/overview) - Meta, undated.
23. [Messaging API (Instagram API with Instagram Login)](https://developers.facebook.com/docs/instagram-platform/instagram-api-with-instagram-login/messaging-api) - Meta, undated.
24. [Instagram webhooks](https://developers.facebook.com/docs/instagram-platform/webhooks) and [Instagram Platform overview](https://developers.facebook.com/docs/instagram-platform/overview) - Meta, undated.
25. [Messenger Platform rate limiting](https://developers.facebook.com/documentation/business-messaging/messenger-platform/overview/rate-limiting) - Meta, undated.
26. [Messenger Platform policy overview](https://developers.facebook.com/docs/messenger-platform/policy/policy-overview) - Meta, undated.

**Telegram**
27. [Telegram Bot API](https://core.telegram.org/bots/api) - Telegram, Bot API 10.5 (2026-11-22).
28. [Bots FAQ](https://core.telegram.org/bots/faq) and [Bot features](https://core.telegram.org/bots/features) - Telegram, undated.

**Conversation design, handoff, metrics, qualification**
29. [Fin AI Agent explained](https://www.intercom.com/help/en/articles/7120684-fin-ai-agent-explained), [Fin AI Agent outcomes](https://www.intercom.com/help/en/articles/8205718-fin-ai-agent-outcomes), [Update to Fin performance metrics](https://www.intercom.com/help/en/articles/15599377-update-to-fin-performance-metrics) - Intercom, undated (metrics change rolled out July 2026).
30. [How to design an AI-to-human handoff that preserves context](https://www.twilio.com/en-us/blog/insights/ai-to-human-handoff-context) - Twilio (Jesse Sumrak), 2026-09-22.
31. [Best practices for initiating chatbot-to-human handoff](https://www.techtarget.com/enterprise-software/tip/Best-practices-for-initiating-chatbot-to-human-handoff) - TechTarget, 2022-05-03.
32. [Debounce and buffer WhatsApp AI replies with Redis and Gemini](https://n8n.io/workflows/19116-debounce-and-buffer-whatsapp-ai-replies-with-redis-and-google-gemini/) - n8n community template, undated.
33. [WhatsApp chatbot policy 2026](https://respond.io/blog/whatsapp-chatbot-policy-2026) - respond.io, published 2025-10-27.
34. Search-summary only (not opened): [Lead qualification frameworks](https://www.copper.com/resources/lead-qualification-frameworks) - Copper; [Chatbot KPIs](https://www.netguru.com/blog/chatbot-kpis) - Netguru; [WhatsApp chatbot best practices](https://landbot.io/blog/whatsapp-chatbot-best-practices) - Landbot; [Fin guidance best practices](https://www.intercom.com/help/en/articles/10560969-fin-guidance-best-practices) - Intercom; Ada containment article (404 on fetch).

**Liability, privacy, regulation**
35. [BC tribunal confirms companies remain liable for information provided by AI chatbot](https://www.americanbar.org/groups/business_law/resources/business-law-today/2024-february/bc-tribunal-confirms-companies-remain-liable-information-provided-ai-chatbot/) - American Bar Association, February 2024 (reported via search summary); decision: Moffatt v. Air Canada, 2024 BCCRT 149, 2024-02-14.
36. [Ley 25.326 explained](https://www.argentina.gob.ar/justicia/derechofacil/leysimple/datos-personales) - Ministerio de Justicia de la Nacion, Derecho Facil, undated.
37. [Guia de la AAIP para usar la IA de manera responsable](https://www.argentina.gob.ar/noticias/guia-de-la-aaip-para-usar-la-inteligencia-artificial-de-manera-responsable) - AAIP, 2024-09-27 (page links a "final-2025" PDF I did not open).
38. [GDPR Art. 5](https://gdpr-info.eu/art-5-gdpr/) and [Art. 13](https://gdpr-info.eu/art-13-gdpr/) - gdpr-info.eu (unofficial), undated.
39. [EU AI Act, Article 50](https://artificialintelligenceact.eu/article/50/) - Future of Life Institute (unofficial), undated.
40. [CMS: Digital Omnibus on AI, political agreement](https://cms.law/en/esp/legal-updates/eu-ai-act-developments-key-political-agreement-on-the-digital-omnibus-on-ai-implementation-timeline-and-transparency-consultation) - CMS, May 2026 (search summary only).
41. Business verification (third-party, search summary only): [360dialog](https://docs.360dialog.com/docs/resources/meta-business-verification), [Telnyx](https://support.telnyx.com/en/articles/16300025-whatsapp-documents-accepted-for-meta-business-verification).
