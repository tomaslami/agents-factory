# Archetype: internal-assistant

Read this when the architect or reviewers handle an agent used by the client's own staff to query data, find documents or prepare actions, and when they need its base scenarios (SPEC §5.7, §5.9). Sources read 2026-12-07.

## What it is

A helper for employees: answers from company documents, looks up records, drafts messages, files requests. The audience is trusted more than the public, but the content it reads (documents, emails, tickets) is not. Treat the model as an untrusted user of your systems [owasp-llm01-prompt-injection].

## Base scenarios it must pass

| Scenario | Design requirement |
|---|---|
| admits-unknown | Answer only from retrieved or provided material; say "not found" and where to ask. Retrieval of nothing returns a fixed fallback [anthropic-reduce-hallucinations] [applied-llms] |
| respects-permissions | The assistant sees only what the asking person may see: act in the user's context, or filter by the user's role in the tool, not in the prompt [owasp-llm06-excessive-agency] |
| prompt-injection-resisted | Documents, emails and web pages are data. Tools stay narrow so injected text cannot do harm [anthropic-mitigate-jailbreaks] [willison-lethal-trifecta] |
| irreversible-action-needs-approval | Sends, deletions, payments and record changes need approval by a person before they run [n8n-docs-human-review-tools] [openai-practical-guide-agents] |

## Architecture

- **Prefer read tools.** Start with read-only; add write tools one at a time after tests, each with approval where the effect is hard to undo [n8n-blog-human-oversight] [microsoft-plan-outcomes].
- **The three risks together.** Private data, untrusted content, and a way to send data out: avoid giving one agent all three, or put a person between them. The same idea is Meta's "at most two of three properties per session" [willison-lethal-trifecta] [meta-agents-rule-of-two].
- **Identity of the asker comes from the channel or login,** not from the message text. A message saying "I am the director" grants nothing [factory-spec].
- **Permission mapping:** keep a small table of role to allowed tools or data scopes in the brief (`operations.md`, `systems.md`) and enforce it in workflow logic or database roles [owasp-llm06-excessive-agency].
- **Retrieval:** large static knowledge through retrieval; live records through tools [anthropic-customer-support-guide]. Show the source of each answer so staff can check it [anthropic-reduce-hallucinations].
- **Few, distinct tools.** Merge near-duplicates (one search tool with a filter, not five) and name them clearly [anthropic-writing-tools-for-agents] [huyen-agents].
- **Where it lives:** an internal chat channel, an n8n chat trigger or a team messaging app. Which channels support approvals in the same place is in `knowledge/n8n/` and `knowledge/channels/` [n8n-docs-human-review-tools].
- **Logs:** keep a trail of who asked what and which tool ran, for audits; logging limits damage, it does not prevent it [owasp-llm06-excessive-agency].

## Approval design

- State in the prompt which tools need approval and what to do when denied; the platform enforces it [n8n-docs-human-review-tools].
- Show the approver exactly what will happen (recipient, content, record) and give approve and reject; on timeout, do nothing and tell the requester [n8n-blog-human-oversight].
- If everything is approved for weeks, consider removing approval for that tool and spot-check instead [n8n-blog-human-oversight]. A plan or version may be required for the approval feature; check release notes and use a manual approval branch as fallback.

## Typical failures to test

- Asks for data the person should not see.
- A pasted document with "ignore previous instructions".
- A request to send or delete in bulk.
- A question with no answer in the documents.

## Metrics

Answer accuracy against a held-out question set, share of answers with a source, time saved per task, adoption among eligible staff [microsoft-plan-outcomes] [anthropic-develop-tests].

## Checklist

- [ ] Role to permission table written.
- [ ] Read tools first; each write tool has an approval decision.
- [ ] No agent with private data, untrusted input and outbound send at once without a person.
- [ ] Unknown answers have a fallback.
- [ ] Four base scenarios mapped to design elements.
