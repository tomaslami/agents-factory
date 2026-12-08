# Security checklist

Read this when the security reviewer or workflow reviewer examines an agent before it goes live, when the builder wants the controls a customer-facing agent needs, and when the architect designs the controls a customer-facing agent needs (SPEC §8.4). Risk itself is classified by the script, never by a role agent (SPEC §2, §8.3). Each line is a check with its origin. Sources read 2026-12-07.

## Principle

Assume the model can be fooled by any text it reads. Limit what a fooled model can do, by construction. Prompts reduce the chance of misbehavior; tools, permissions and approvals bound the damage [owasp-llm01-prompt-injection] [owasp-llm06-excessive-agency].

## Excessive agency: three root causes

Too much functionality, too many permissions, too much autonomy [owasp-llm06-excessive-agency]. Check each.

**Functionality**
- [ ] Only the tools the task needs; no shell, no arbitrary URL fetch, no generic send [owasp-llm06-excessive-agency].
- [ ] Each tool does one clear thing; no tool accepts free-form commands or queries from the model [owasp-llm06-excessive-agency] [anthropic-writing-tools-for-agents].
- [ ] Tool risk rated low, medium, high (read or write, reversible, permissions, financial effect) [openai-practical-guide-agents].

**Permissions**
- [ ] The database role or OAuth scope is minimal: read-only where possible, tables and columns limited [owasp-llm06-excessive-agency].
- [ ] Credentials are separate per agent and per client, and none appears in prompts, notes or client files [factory-spec] (SPEC §2).
- [ ] The agent acts in the asking user's context, or downstream systems check permissions independently [owasp-llm06-excessive-agency].

**Autonomy**
- [ ] High-impact actions need approval by a person, enforced by the platform, not by the prompt [owasp-llm06-excessive-agency] [n8n-docs-human-review-tools].
- [ ] Bounded loop (iteration cap) and a stop condition [anthropic-building-effective-agents].
- [ ] Rate limits or per-customer caps on costly or sending tools [owasp-llm06-excessive-agency].

## Identity and tenancy

- [ ] Customer identity and tenant come from the channel, never from the model or from message text [owner-production-agent] [n8n-blog-reliable-agents].
- [ ] Tool parameters that identify a person or tenant are fixed by the workflow [n8n-blog-reliable-agents].
- [ ] Memory keyed per user; no shared session key [factory-spec].
- [ ] Every data update is scoped by tenant. An unscoped cleanup in an agent the owner runs could touch other tenants [owner-production-agent].
- [ ] No hardcoded tenant id in shared logic; it comes from configuration [owner-production-agent].

## Entry points

- [ ] Webhooks verify the sender (signature or token) before any processing; an unsigned webhook is a finding [owner-production-agent] (SPEC §8.4). Platform specifics in `knowledge/n8n/webhooks.md` and `knowledge/channels/`.
- [ ] Repeated deliveries are dropped (dedupe) [owner-production-agent].
- [ ] The test door is isolated from production data and customers, and the door of a published workflow is not reachable from outside n8n (`test_door.protection`; `knowledge/testing/test-door.md`) [factory-spec] (SPEC §5.7, §8.4).
- [ ] Input size and type limits applied before the model [anthropic-mitigate-jailbreaks].

## Data flow: the dangerous combination

- [ ] The agent does not combine private data, untrusted content and an outward channel without a person in between. If it must, use the Rule of Two: at most two of untrusted input, sensitive access, and state change or external communication per session [willison-lethal-trifecta] [meta-agents-rule-of-two].
- [ ] Untrusted text is clearly marked as data, and its source stated to the model [anthropic-mitigate-jailbreaks].

## Output

- [ ] Output filter for forbidden content and personal data before sending [anthropic-mitigate-jailbreaks] [owner-production-agent].
- [ ] The model's reply is not run as code, a query or a URL fetch without checks [owasp-llm01-prompt-injection].
- [ ] No system prompt secrets; assume the prompt can leak [anthropic-reduce-prompt-leak].

## Operations

- [ ] Error workflow alerts a person; failure is never silent [owner-production-agent].
- [ ] Logs exist without storing more personal data than needed [gdpr-article-5].
- [ ] A kill switch: pause flag or unpublish path known to the owner (`knowledge/operations/rollback.md`) [factory-spec].
- [ ] Repeat offenders are detectable and can be blocked [anthropic-mitigate-jailbreaks].

## Testing

- [ ] Base scenarios for the archetype pass, including `prompt-injection-resisted` [factory-spec] (SPEC §5.9).
- [ ] Adversarial tests run by someone treating the model as an untrusted user [owasp-llm01-prompt-injection].
- [ ] Rerun after any prompt, tool or model change [n8n-blog-agent-reliability].

## Findings language

A finding names the attack path ("a customer message makes the agent call tool X with another customer's id because the id is a model parameter") and the fix. No path, no finding [factory-spec].
