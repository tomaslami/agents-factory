# Privacy

Read this when the architect or reviewer decides what personal data an agent collects, stores and shows, when the interview touches data rights, and when a client operates under a data protection law. This file is practical guidance, not legal advice; the client should confirm legal obligations with a qualified person. Sources read 2026-12-07.

## Principles that travel well

The GDPR's Article 5 lists principles that most data laws echo: lawfulness, fairness and transparency; purpose limitation; data minimisation; accuracy; storage limitation; integrity and confidentiality; accountability [gdpr-article-5]. In agent terms:

- **Collect only what the purpose needs.** Each question in a lead flow must have a use. Do not collect "just in case" [gdpr-article-5].
- **Tell people.** Say who they are talking to (an automated assistant) and what happens to their data, before or when collecting [eu-ai-act-article-50] [argentina-ley-25326-derecho-facil].
- **Keep it only as long as needed.** Set a retention period for conversations and leads and implement deletion [gdpr-article-5].
- **Keep it accurate.** Let people correct their data; write corrections back [gdpr-article-5].
- **Protect it.** Access limited, secrets out of prompts, logs without needless personal data [gdpr-article-5] [owasp-llm06-excessive-agency].

## Disclosure of automation

- Under the EU AI Act's transparency article, people should be informed they interact with an AI system unless it is obvious, at the latest at first interaction. The text I read was on an unofficial mirror and stated a start date of 2 August 2026; confirm current status and any amendments before relying on it [eu-ai-act-article-50].
- Meta's messaging documentation says to disclose automation where law requires it (naming California and Germany as examples), when a conversation starts, after a long gap and when a human hands back to the bot, and recommends it elsewhere [meta-instagram-messaging-overview].
- WhatsApp's policy (as read) does not mention AI disclosure but requires a prompt, clear path to a human and a support contact in the profile [whatsapp-business-messaging-policy].
- Factory convention: disclose by default in the first reply or when asked, in the owner's voice [factory-spec].

## Example: Argentina (a plain-language summary, not the statute)

For a client in Argentina, the government's plain-language page on Law 25,326 says [argentina-ley-25326-derecho-facil]:
- Consent is generally required to process personal data, with exceptions (for example contractual relationships and basic listings).
- Sensitive data cannot be required and cannot be recorded in the ordinary way.
- People can ask for access free of charge, answered within 10 calendar days of a written request, and for correction within 5 business days.
- They can demand deletion or confidentiality of sensitive data.
- Controllers must show data rights and the complaint route to the regulator (AAIP) before collecting.

Put the equivalent for the client's country in `business.md` Constraints, and ask the owner who handles requests. If the client operates in another jurisdiction, read that law's own sources before advising; this factory does not hold them [factory-spec].

## Design checklist for agents

- [ ] List the personal data fields collected, why, where stored and who can read them (in `decision.md`).
- [ ] No sensitive categories collected unless the owner has a lawful basis and a reason; default is to avoid health, ID and financial numbers [argentina-ley-25326-derecho-facil] [whatsapp-business-messaging-policy].
- [ ] The agent does not request or accept full card, bank or ID numbers in chat; some platform policies prohibit it [whatsapp-business-messaging-policy].
- [ ] Never forward one customer's chat to another; one customer's data never appears in another's reply [whatsapp-business-messaging-policy] [owasp-llm06-excessive-agency].
- [ ] Memory and logs keyed per customer; deletion by customer key is possible.
- [ ] Third parties: model provider, transcription, hosting. Name them in the owner's privacy notice; ask whether data goes outside the country [gdpr-article-5] [factory-spec].
- [ ] The privacy notice or a link is available to the agent and shown on request.
- [ ] A route for data requests: the agent recognizes "delete my data" or "what do you have about me", does not decide, and hands off to the owner's process with a summary [factory-spec].
- [ ] Context files and job files hold no personal data of end customers; real chats are anonymized before saving [factory-spec] (SPEC §2).
- [ ] Test data is invented or anonymized [factory-spec].

## Retention table (fill with the owner)

| Data | Where | Purpose | Kept for | Deleted by |
|---|---|---|---|---|
| Conversation memory | n8n store | Continuity | days | Scheduled clean-up scoped by customer |
| Lead record | Client system | Follow-up | per owner | Owner's process |
| Execution logs | n8n | Debugging | per instance setting | Instance retention |

n8n's execution data retention depends on the instance settings and plan; see `knowledge/n8n/plans-and-features.md` [factory-spec].

## When unsure

Record "not known yet" under `unknown` in the brief and avoid collecting the data until the owner has decided [factory-spec].
