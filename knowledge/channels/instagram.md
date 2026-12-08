# Instagram messaging

Read this when an agent talks to customers in Instagram direct messages: the architect and builder when designing, `security-reviewer` for the webhook, anyone writing a go-live checklist. Sources were read on 2026-12-07; Meta's pages carry no dates. Not legal advice.

## Account and access

- The Instagram account must be a professional account (Business or Creator). Group chats are not supported; one customer per conversation. [meta-instagram-messaging-overview] [meta-ig-messaging-api]
- **Standard access** covers accounts you own or manage or that are added to your app. **Advanced access**, through Meta's app review, is needed to serve other businesses' accounts, and some features do not work until it is granted. A client's agent usually runs on the client's own account, but an agency app serving many clients needs advanced access. [meta-ig-messaging-api] [meta-instagram-messaging-overview]
- With the Instagram login, messaging needs the basic and the messaging-management permissions. Confirm in Meta's dashboard which login variant the app uses, since the permission names depend on it. [meta-ig-messaging-api]

## The messaging window

- You can message a person only after they messaged the account, and only within the standard window: for most actions 24 hours; up to 7 days from the first message when it followed a click-to-direct ad. [meta-ig-messaging-api] [meta-instagram-messaging-overview]
- A separate 7-day window exists for replies written by a **person** who needs more time, through the Human Agent tag. Its detailed rules are not on the pages read; the Messenger policy says misusing tags can restrict sending. Never use the tag for automated sends. [meta-instagram-messaging-overview] [meta-messenger-policy]
- There is no template mechanism on these pages. When the window closes the agent stops, and any follow-up is a human's decision. The factory's `outside-service-window` base scenario checks this.

## Format limits

Text must be UTF-8 and at most 1,000 bytes: accents and emoji use more than one byte each, so a "1,000 character" cap is wrong. The owner's production agent split replies at 640 characters for that reason. Images: PNG or JPEG up to 8 MB (up to ten per message); audio, video and PDF up to 25 MB; stickers (a heart) and reactions exist. [meta-ig-messaging-api] [owner-production-agent]

## Rules the agent must obey

- **Path to a human.** Apps must offer an escalation path to a human; a custom inbox works for a single app, and a handover protocol exists when several apps share a conversation. [meta-instagram-messaging-overview]
- **Automation disclosure.** Where law requires it, an automated chat must say so at the start of a thread, after a long gap, and when a conversation moves from a person back to automation; Meta names California and Germany and recommends it everywhere, with wording such as "you are talking to a bot". The factory requires it on every channel. [meta-instagram-messaging-overview] [meta-messenger-policy] [factory-spec] (§5.9)
- **Response time.** The Messenger policy requires fully automated bots to answer user input within 30 seconds and gives 7 days to fix a violation. The Instagram pages read do not repeat it; use it as the design target for the first reply (a short acknowledgment, then the answer). [meta-messenger-policy]

## Webhook

The webhook documentation requires signature validation, a prompt successful HTTPS response and duplicate handling, and says there is no historical store of notifications, so persist what you need. Retry and ordering behavior are not documented on the pages read. Shared media arrives as a link. [meta-ig-webhooks] Link restrictions (accept only the platform's own media hosts) are a sensible filter; the owner's agent used one. [owner-production-agent]

## Lessons from the owner's production agent

- The Instagram path was the strongest webhook in that agent: required signature and timestamp headers, a five-minute replay window, event and account checks, then an HMAC computed inside the database so the secret never entered the workflow. Copy the structure. [owner-production-agent]
- Story mentions and replies need explicit handling: a marker so the agent knows the context, no reply to an emoji-only reaction, and a single short thanks for praise. [owner-production-agent]
- The 24-hour window was enforced only by capping reminders at 23 hours; check the window against the real last inbound message and log send failures. [owner-production-agent]
- An access token travelled in item data and was readable in execution data; keep tokens inside the node that uses them. [owner-production-agent]

## Not verified

Rate limits for the send endpoint (the page read gave none), exact app-review steps, the in-app setting that allows connected tools to read messages, and token lifetimes were not confirmed; ask the owner to check Meta's dashboard for them during go-live.
