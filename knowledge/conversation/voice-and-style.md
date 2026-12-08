# Voice and style

Read this when the conversation designer writes `voice.md` with the owner, drafts the agent's replies, or a reviewer judges tone. Sources read 2026-12-07.

## Build the voice from real material

- Collect three to five real replies from the business that the owner likes, and one or two they dislike. Anonymize them. These are the examples inside the prompt and the base for tone checks [anthropic-customer-support-guide] [anthropic-prompting-best-practices].
- Ask for the vocabulary: how they greet, address customers (formal or informal), what they call products, words they never use [factory-spec] (SPEC §5.5 `voice` headings).
- A persona is optional. If there is a name, say plainly that it is an automated assistant of the business; do not invent a human biography [eu-ai-act-article-50] [meta-instagram-messaging-overview].
- Draft first, ask second: write a sample exchange in the proposed voice and ask the owner to correct it [factory-spec] (SPEC §13).

## Principles for chat replies

- **Short and answer-first.** One idea per message, the answer before the explanation, one question at a time. On messaging channels, long blocks are skipped. Chunk long replies per channel limits (see `knowledge/channels/`) [owner-production-agent].
- **Plain words, the customer's language and register.** Mirror formal or informal address and the customer's language; do not switch mid-conversation [factory-spec].
- **No filler.** Skip repeated apologies, "as an AI" speeches and long closings. Say what you can do next [factory-spec].
- **Warm, not performative.** Acknowledge a problem once, specifically, then act [factory-spec].
- **Format for the channel.** Text channels rarely render rich formatting; avoid tables and heavy markup unless the channel supports them. Prompt style influences output style, so write the prompt in the register you want [anthropic-prompting-best-practices].
- **Emojis and exclamation marks** only if the owner's real replies use them, and at their rate [factory-spec].
- **Numbers and dates written the local way.** Name the time zone when it matters [factory-spec].

## Write voice rules as instructions with reasons

Examples (invented):

- "Address customers with the formal form of 'you', because the clientele is mostly older and the owner always does." Better than "be formal".
- "Keep replies under three short sentences unless the customer asks for detail, because most write from a phone."
- "Never use the word 'cheap'; say 'affordable', because the brand positions on quality."

Instructions framed as what to do beat lists of prohibitions [anthropic-prompting-best-practices].

## Voice when things go wrong

Voice is tested hardest in a complaint, a refusal and an unknown. These live in `unknowns-and-complaints.md` and `handoff.md`. Write replies for them with the owner in advance and keep them in `voice.md` [factory-spec].

## Be honest about being automated

Tell people they are talking to an automated assistant at the start, or when they ask. Some laws and platforms require disclosure at first interaction, after a long gap and when moving between human and bot; check `knowledge/channels/` and `knowledge/security/privacy.md` for the jurisdiction [eu-ai-act-article-50] [meta-instagram-messaging-overview].

## Review the voice

- Read 20 real transcripts from the first week. Mark replies the owner would not send. Add each pattern to the prompt or an output rule [anthropic-develop-tests] [n8n-blog-agent-reliability].
- A model may grade tone with a rubric ("matches the sample, no forbidden words"), using a different model from the one under test [anthropic-develop-tests].
- Keep hard wording rules in code as well as the prompt [owner-production-agent].

## Checklist

- [ ] Three to five anonymized real replies in `voice.md`.
- [ ] Address form, language and length defined with reasons.
- [ ] Forbidden and preferred vocabulary listed.
- [ ] Disclosure line approved.
- [ ] Complaint, refusal and unknown replies drafted.
