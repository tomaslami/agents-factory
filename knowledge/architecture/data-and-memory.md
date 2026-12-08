# Data and memory

Read this when the architect decides where an agent's knowledge, state and conversation memory live, and when a reviewer checks isolation between customers. Sources read 2026-12-07.

## Three kinds of data

| Kind | Examples | Where it should live |
|---|---|---|
| Stable knowledge | Policies, service descriptions, FAQs, tone | In the prompt if short and rarely changed; otherwise in a document or knowledge base read at run time |
| Live facts | Stock, availability, order status, prices | The system of record, fetched by a tool at the moment of the question |
| State and history | Conversation memory, lead records, pause flags, reminders | A data store the factory controls (n8n data table or the client's database) |

- Use retrieval for large, static knowledge and tools for real-time data; embedding retrieval alone does not give live answers [anthropic-customer-support-guide].
- Fetch critical facts fresh from the source rather than relying on memory or an earlier turn [n8n-blog-complex-agent-patterns].
- Hard business facts (prices, hours, policies) inside a long prompt go stale and are hard to audit. Keep them in data with an owner and a date, and read them at run time [owner-production-agent].
- Hybrid works: keep a small amount of always-needed information in context and let the agent look up the rest by lightweight identifiers [anthropic-effective-context-engineering].

## Conversation memory

- **Memory is optional.** A single exchange needs none; a conversation needs a session key and a short window of recent turns [n8n-docs-agents-vs-chains].
- **Key per user, never shared.** The session key comes from the channel identity (the sender and channel), so two customers never share a memory. A shared key is a data leak [factory-spec] (SPEC §8.4 lists this as a structure check) [n8n-blog-complex-agent-patterns].
- **Window size.** Keep the window short enough to control cost and context rot; summarize or note-take for long conversations [anthropic-effective-context-engineering].
- **The simple in-memory node is not for production on queue-mode instances,** because consecutive calls may reach different workers. Fallback: store memory in a database-backed memory option or your own table [n8n-docs-simple-memory]. Which memory options exist is answered by `search_nodes` on the connector.
- **Clean what you store.** Per-turn context injected for the model (current date, customer record, instructions for this turn) is stripped before saving to memory, and the stored assistant turn is the final reply after output checks, not the raw draft [owner-production-agent].
- **Retention:** decide how long conversations are kept and who may read them; see `knowledge/security/privacy.md` [factory-spec].

## Structured data the agent writes

- Keep a small schema: one row per lead, order request or case, with a status field and timestamps. The schema belongs in the agent's data design (`decision.md`) [factory-spec].
- Writes use fixed fields, validated in code. Updates and cleanups are scoped by tenant and customer key; an unscoped update can touch other customers' rows, which happened in an agent the owner runs [owner-production-agent].
- Make writes idempotent: a unique key per request id so a repeated message or retried call does not create a duplicate [owner-production-agent] [applied-llms].
- Prefer an n8n data table for small, simple needs; use the client's own database when data must be shared with other systems. Table limits and features differ by plan and version: check `plans-and-features` in `knowledge/n8n/` and fall back to a sheet or external database [factory-spec].

## Access

- Least privilege: the database role or OAuth scope the agent uses reads and writes only what its tools need, nothing else [owasp-llm06-excessive-agency].
- Act in the user's context where possible, so downstream systems enforce the user's own permissions [owasp-llm06-excessive-agency].
- Never put personal data you do not need in the prompt or in logs [gdpr-article-5].

## Checklist

- [ ] Each fact classed as stable, live or state, with its home.
- [ ] Live facts come from tools, not from the prompt.
- [ ] Memory key built from channel identity; window and storage chosen.
- [ ] Writes validated, scoped by tenant and idempotent.
- [ ] Retention and access written down.
