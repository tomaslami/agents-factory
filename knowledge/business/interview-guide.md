# Interview guide

Read this when preflight says the client brief is missing or partial, and during `new-client` and step 2 of `new-agent`. It tells the orchestrator what to ask so that the seven context files of SPEC §5.5 get filled, heading by heading. Sources were re-read on 2026-12-07; see `knowledge/SOURCES.md`.

## How to run the interview

- Never ask what the brief, the workspace or n8n already answer. Credential types come from the probe, workflow names from the connector. Read first, ask second [factory-spec].
- Ask two to four questions at a time. Offer options when the answer space is small ("Do customers write mostly to book, to ask prices, or to complain?"). Offer a draft when you can infer one (from the website, a past chat, a price list) and ask the owner to confirm or correct it [factory-spec].
- Accept "not known yet". Add the topic to `unknown` in the frontmatter and write one line in the section ("Not known yet; owner to confirm"). A section about an unknown topic counts as answered [factory-spec].
- Anything inferred is written with `(unconfirmed)` and the file stays `status: draft` until the owner confirms. Never invent a business fact [factory-spec].
- Start from the outcome, not from tools: what changes, as a before-and-after number, then what is in scope and what is out, when a person takes over, and today's baseline (time per task, error rate, cost per interaction; rough estimates are acceptable and marked) [microsoft-plan-outcomes].
- Ask for real material: the procedures, scripts, price lists and past conversations the business already uses. They become the agent's instructions and its first test cases. Anonymize chats before saving them under `context/sources/` [openai-practical-guide-agents] [factory-spec].
- Do not ask for passwords, keys, card or ID numbers. The brief records that a credential exists in n8n, never its value [factory-spec].
- If the owner cannot say what "good" looks like, the design is not ready; say so and stop [microsoft-plan-outcomes].
- Discovery areas worth covering for an automation: the current process step by step, what it costs, who is affected, what was tried; every tool with plan, API access and who controls it; where data lives; compliance limits; what "done" looks like, timeline, budget, final approver, support after launch. Treat any tool with an unknown API access as unresolved before proposing a design. This list comes from one consultant; use it as a checklist, not as scoring [sharma-client-discovery].

## Order that works

Outcome and goals, then business, then audience, then operations and handoff, then systems, then voice, then status. Voice is easiest from three to five real replies the owner likes and dislikes.

## Questions by file and heading

**business.md**
- *What it is*: one sentence, in the owner's words. Draft from the website and confirm.
- *What it sells*: products or services; which ones the agent will talk about.
- *Who buys*: segments; typical order size or ticket.
- *Value proposition and alternatives*: why customers choose it, who they compare it with.
- *Pricing and commercial policy*: may the agent quote? Options: never, only from a price list, only one fixed figure. Who may grant discounts. Quoting rules decide the agent's riskiest behavior, so ask early.
- *Goals and key metrics*: the before-and-after number (see `success-metrics.md`).
- *Constraints and non-negotiables*: legal limits, brand rules, things that once went wrong.
- *Out of scope*: what the agent must not do or discuss.

**audience.md**
- *Who writes*: customers, prospects, suppliers, staff. Languages.
- *What they ask*: top ten questions, ideally from real chats.
- *Objections and sensitive topics*: price, delays, complaints, health, legal, money.
- *How they write*: voice notes, photos, slang, long or short messages.

**operations.md**
- *Hours and availability*: hours, holidays, time zone, who answers outside them.
- *Team and roles*: who handles sales, support, billing.
- *Handoff to a person*: when, to whom, through which channel, what the person needs to see. Options: on request only, on anger, on money topics, on unknown.
- *Processes worth automating*: ranked using `automation-opportunities.md`.
- *Response times and commitments*: what the business promises today; the agent must not promise more.

**systems.md**
- *Where data lives*: CRM, sheets, database, catalog, calendar; who owns each.
- *Channels and their status*: which channel, which number or account, live or not.
- *Credentials present in n8n*: filled from the probe; ask only what is missing.
- *Integrations and limits*: API access, plan tier, rate limits, what cannot be reached.

**voice.md**
- *Persona*: name, or none; says it is an assistant of the business.
- *Tone*: options such as warm and brief, formal, playful; formal or informal address.
- *Vocabulary*: words to use, words never to use.
- *Always and never*: short list.
- *Example replies*: three to five real replies, anonymized.

**status.md**
- *What is live today*: agents, automations, manual routines.
- *Known problems*: with examples.
- *Current priorities*: ordered, at most five.

**glossary.md**
- *Terms*: business words, product names, abbreviations the agent will meet.
