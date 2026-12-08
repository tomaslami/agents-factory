# Success metrics

Read this when filling "Goals and key metrics" in `business.md`, when the analyst writes the spec, and when judging whether an agent paid off. Sources read 2026-12-07.

## Define success before building

- **State the outcome as a before-and-after.** Example shape: time to first response goes from two days to under two hours for routine requests, with policy-aligned answers. An outcome is not a feature list [microsoft-plan-outcomes].
- **Good criteria are specific, measurable, achievable and relevant.** Pick the dimensions that matter: task fidelity, consistency, tone, privacy, latency, price [anthropic-develop-tests].
- **Treat metrics as a design constraint.** If the design cannot meet a stated accuracy, change the design, not the number [microsoft-plan-outcomes].
- **Capture a baseline first:** time per task, error rate, cost per interaction. If nothing is measured, estimate roughly and mark it unconfirmed [microsoft-plan-outcomes] [factory-spec].
- **Four to six numbers are enough.** Track only what would change a decision [n8n-blog-agent-reliability] [factory-spec].

## Which metrics

| Family | Examples | Source |
|---|---|---|
| Quality | Resolution or completion rate for in-scope requests; accuracy or policy-alignment rate; escalation correctness (share of handoffs a reviewer agrees with) | [microsoft-plan-outcomes] |
| Business value | Time saved, cost per interaction, errors avoided, conversion or leads gained, adoption (share of eligible people who actually use it) | [microsoft-plan-outcomes] |
| Handoff quality | Time to first human reply, how often the customer has to repeat themselves | [twilio-handoff-context] |
| Efficiency | Steps, cost and time per task | [huyen-agents] |
| Lead agents | Leads registered per conversation, share with complete contact data, time from first message to human follow-up | [factory-spec] |

- **Containment alone misleads.** A conversation that never reached a person is not necessarily resolved; pair it with repeat-explanation or re-contact, and read handoffs by reason [twilio-handoff-context] [factory-spec].
- **Illustrative targets only.** Anthropic's support guide mentions escalation accuracy of 95 percent or more and deflection of 70 to 80 percent as examples, and its routing guide cites 90 to 95 percent routing accuracy and under 10 percent rerouting. These are examples; set the client's own targets from its baseline [anthropic-customer-support-guide] [anthropic-ticket-routing].

## Record each metric

For every metric write: name, definition in one sentence, baseline, target, where the number comes from (n8n execution data, a data table, the CRM, a monthly human count), who looks at it and when [factory-spec]. A metric with no data source is a wish.

## Link to tests

- Each target that is about behavior should have scenarios behind it (`knowledge/testing/strategy.md`) [factory-spec].
- Start from around twenty real cases and add one per new failure; include missing data, off-topic or hostile messages and ambiguity [anthropic-develop-tests] [factory-spec].
- When a model grades tone or policy, use a different model from the one being tested, and constrain the answer to yes or no [anthropic-develop-tests].
- Token and cost per conversation are measured after the first tests and compared with the estimate in `decision.md` (`knowledge/architecture/cost.md`) [factory-spec].

## Review

Re-read the numbers with the owner after the first month live and whenever volume or scope changes. Update `business.md` and its `last_reviewed` date in the same job [factory-spec].
