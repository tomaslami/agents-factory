# Monitoring

Read this when setting up alerts for an agent, writing the go-live checklist, or doing the post-delivery check in `learn` (SPEC §11). The `architect` and `builder` read sections 1 and 2; the orchestrator reads section 4. Sources were read on 2026-12-07.

## 1. Error workflows and alerts

- Every production workflow has an error workflow; one shared error workflow per client (`project.json` → `n8n.error_workflow_id`) is enough. It must begin with n8n's error-trigger node. [n8n-docs-error-handling] [factory-spec] (§8.4)
- **What an alert says:** the workflow name, the error message, the last node that ran, the run mode, and a link to the execution. Build the link from n8n's execution metadata so a person lands on the failing run in one click. [n8n-docs-error-handling] [n8n-blog-15-practices]
- **When the trigger itself failed** there is no execution id and no link; the alert must still go out and say so. [n8n-docs-error-handling]
- **Where it goes:** a named person, on a channel they read (chat message or email). An alert nobody sees is not an alert. The go-live checklist asks the owner for the name and a test failure proves the route. [factory-spec] (§9.1)
- **What it must not contain:** customer messages, names or numbers. Alerts travel to chat tools and mailboxes; keep content out and link to the execution (principle 14 keeps customer content out of client folders; the same reasoning applies to alerts). [factory-spec] (§2)
- **Alerts do not exist for exam runs.** The error workflow fires only for production executions, so the only proof is a failure in production or a deliberate failure the owner agrees to. [factory-connector-observations]
- Add a scheduled health check where an agent depends on something that fails quietly (a token that expires, a queue that stops); alert on stuck states such as rows left in "processing". [n8n-blog-15-practices] [owner-production-agent]

## 2. The failures an error workflow cannot see

An agent can say "done" while a tool failed, returned nothing, or was never called; the run is green. [n8n-community-silent-failure]

- Tools return a fixed result (ok, data, reason) and failed results are routed in workflow logic, so they surface as errors or alerts, not as confident replies.
- After important writes, read back the record before confirming. A daily reconciliation workflow that compares what the agent said it did against the system of record catches the rest. Community-sourced; medium confidence. [n8n-community-silent-failure]
- In the owner's production agent a failed model call left the customer with no reply and nobody informed. The remedy is a fallback reply, an alert, and a human flag on the agent step. [owner-production-agent]
- Agent behavior drifts even without a prompt or model change, because user patterns, external services and conversation histories change. Track only metrics that will change a decision: failure rate, handoff reasons, repeat contacts, time to first human reply. [n8n-blog-agent-reliability]

## 3. Instance-level views

- n8n's insights view shows production executions, failure rate, time saved and average run time; self-hosted instances also expose health endpoints and metrics for a monitor. Cost and latency detail needs an external tracing tool; n8n's own material points to them, because there is no built-in cost dashboard for agents. [n8n-blog-15-practices] [n8n-blog-agent-reliability]
- Where an agent's model usage is reported is not yet settled (SPEC §17). The exam's token tally reads it from the runs of the declared model and agent nodes and treats missing usage as unknown. [factory-spec] (§8.1, §17)

## 4. The post-delivery check (SPEC §11)

For a flow marked `post_delivery_check`, the orchestrator does this in `learn`, after the publication: [factory-spec] (§11)

1. `search_workflow_executions` for the published workflows, from the publication time. Read the list: statuses, modes, counts, times. Do not pull execution data unless a failure needs it; execution data holds customer messages, and filtering by node does not remove the node definitions and stack that come with errors. [factory-connector-observations]
2. Count errors since the publication and note the nodes that failed. A first error after a clean history is a regression until proven otherwise (`incident-triage.md`).
3. Compare traffic with expectation: none at all after a change to an entry node means the entry may not be receiving (for a channel, check the app's subscription and registered URL). [n8n-docs-whatsapp-trigger]
4. Write what was seen in `learnings.md`: counts, times, anything odd, in plain words, no customer content.
5. When there has been no traffic yet, add a queue item to look again; do not write "all good". [factory-spec] (§11)
6. If the change touched settings, confirm the new settings are what the owner approved. [factory-spec] (§9.4)

## 5. Keep monitoring honest

- Retention: execution data is kept per settings; keep production data only as long as the client's privacy decision allows. [n8n-docs-workflow-settings] [n8n-docs-security-checklist]
- Review alert noise monthly: an alert that always fires is switched off in people's heads. Fix the cause or remove the alert.
- When monitoring finds a defect the flow is `incident` (production failure) or `bugfix` (wrong behavior); the scenario that reproduces it comes first. [factory-spec] (§15)
