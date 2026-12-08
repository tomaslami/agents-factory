# Business types

Read this when the analyst or architect needs to know what usually matters for a kind of business, before the interview or when a brief is thin. It is a starting hypothesis to confirm with the owner, never a fact about the client. All examples are invented. Sources read 2026-12-07.

## What to take from a type

For each type, four things differ: where the truth lives, what the risky action is, what triggers a handoff, and which archetype fits first (`knowledge/architecture/archetypes/`). These mappings are factory convention [factory-spec] unless a source is shown.

| Type | Truth lives in | Risky action | Typical handoff trigger | First archetype |
|---|---|---|---|---|
| Quote-based B2B (print shop, machinery, packaging) | The advisor's quoting process | Stating a price or a delivery date | Customer wants a quote, a complaint, a person | customer-chat (lead capture) |
| Appointment services (clinic, salon, workshop) | Calendar and service list | Booking or cancelling | Reschedule disputes, urgent cases, health questions | customer-chat |
| Retail and e-commerce | Catalog, stock, order system | Refunds, promises about stock | Refund or damage claims | customer-chat |
| Hospitality (restaurant, small hotel) | Menu, availability, hours table | Confirming a reservation that does not exist | Groups, allergies, complaints | customer-chat |
| Real estate | Property list, agent calendar | Quoting terms, promising availability | Offers, negotiation, visits | customer-chat (qualification) |
| Education and training | Course list, enrollment system | Promising places or discounts | Payment issues, special cases | customer-chat |
| Professional services (law, accounting, health) | The professional's judgment | Giving advice | Almost every substantive question | customer-chat, narrow scope |
| Internal operations (HR, finance, support desk) | Company systems and documents | Writes that change records | Anything needing authority | internal-assistant or ai-automation |
| Back-office flows (invoices, email triage, reports) | The incoming documents | Wrong posting or wrong recipient | Low confidence, malformed input | ai-automation |

## Practices

- **Customer-facing lead capture for quote-based business.** An agent the owner runs in production for a quote-based manufacturer collects a fixed set of contact and product fields, never quotes a price (one deliberate exception, said once), never promises dates, and hands the lead to a human advisor [owner-production-agent]. Ask for the mandatory field list per business, not per type.
- **Live data needs tools, static knowledge can be retrieved.** Stock, order status and availability are read from the system of record at the moment of the question; menus, policies and manuals can sit in a knowledge base [anthropic-customer-support-guide].
- **High-stakes professions: scope narrow, handoff wide.** An agent must not produce medical or legal advice or statements that read as unauthorized commitments; write these as acceptance criteria before choosing tools [microsoft-plan-outcomes].
- **Check the fit before selling an agent.** Signals that an LLM agent suits a business: many repetitive questions, answers that need combining information, round-the-clock demand, peaks that are hard to staff, and a need for one consistent voice [anthropic-customer-support-guide].
- **Small business reality.** One person often owns every decision, so the approver and the handoff person may be the same; ask what happens when that person is unavailable, and write it in `operations.md` [factory-spec].
- **Seasonality and peaks.** Ask for the busiest days; they set the volume used in cost estimates (`knowledge/architecture/cost.md`) [factory-spec].
- **Regulated or restricted goods** are a channel risk as well as a legal one; check the channel's policy before building (see `knowledge/channels/`) [factory-spec].

## When the type is unclear

Do not force a type. Ask for the three most common conversations of last week and classify those instead.
