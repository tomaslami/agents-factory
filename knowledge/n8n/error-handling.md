# Error handling

Read this when designing what happens when something fails in an n8n workflow: the architect and builder before a build, `workflow-reviewer` and `triager` when judging failures. Sources were read on 2026-12-07.

## 1. Every production workflow has an error path

- **Assign an error workflow to every workflow that runs in production.** It runs when an execution fails, must start with the error-trigger node, and one error workflow can serve many workflows. Its payload carries the workflow name and id, the error message and stack, the last node run, the run mode and, when the execution was saved, an execution id and link. [n8n-docs-error-handling]
- **A failing trigger looks different.** If the main workflow's trigger itself fails, no execution exists, so there is no execution id or link and the details sit in a trigger section. The alert workflow must branch on whether the execution fields exist. [n8n-docs-error-handling]
- The structure check makes this an error: the workflow sets an error workflow or contains an error-trigger node (`error-workflow`). The shared error workflow of a client is `project.json` → `n8n.error_workflow_id`. [factory-spec] (§8.4)
- **The error workflow fires for production executions only**, never for manual or test runs. An exam cannot prove that alerts work; the gate checks the setting, and the post-delivery check looks at real executions. [factory-connector-observations]
- Fail on purpose when a business condition is invalid: a stop-and-error node marks the execution failed and fires the error workflow. [n8n-docs-error-handling]

## 2. Per-node behavior

Decide it node by node. The default stops the whole workflow. [n8n-docs-nodes-settings]

| Situation | Choose |
|---|---|
| Flaky external call, safe to repeat (read, idempotent write) | Retry, 3 to 5 tries at most, with growing waits; retry only transient errors (timeouts, rate limits, short outages), never authentication or invalid-request errors [n8n-blog-15-practices] |
| External call that creates something and has no idempotency key | **No retry.** Call once, record the outcome, treat a timeout as "uncertain" [owner-production-agent] |
| Optional step (enrichment, logging) | Continue with the last valid data |
| A step whose failure needs its own handling | Continue using the error output and wire it to a real branch |

- Every node that has credentials or calls an HTTP endpoint must set retry or a non-stopping error behavior (`external-calls-handled`: an error for customer-facing agents, a warning otherwise). [factory-spec] (§8.4)
- "Always output data" makes a node emit an empty item when it finds nothing; n8n warns it can create an infinite loop with an IF node. [n8n-docs-nodes-settings]
- Retries do not fix rate limits when the wait is shorter than the limit window; slow the calls down (batching, a wait between batches) instead. This is the factory's reading of the retry setting, not a page statement.

## 3. The customer must never get silence

In an agent the owner runs in production, a model, speech-to-text or send failure ended the execution with an error and the customer received nothing, with no alert because no error workflow was set. That is the failure to design out. [owner-production-agent]

- Every agent node has an error output wired to a fallback: a short apology, a human flag, an alert (`agent-has-error-path`, an error for customer-facing agents). [factory-spec] (§8.4)
- A second model as fallback for the agent node is available; configure it where uptime matters. [n8n-blog-15-practices]
- After retries are exhausted, fall back in order: a cached or default answer, a backup route, a human. [n8n-blog-15-practices]
- Degrade gracefully on side inputs: a failed image description becomes "the image could not be read", not a dead conversation. [owner-production-agent]

## 4. Tools must report failure honestly

An agent can answer confidently over a tool that returned nothing or failed, and the run still shows green. [n8n-community-silent-failure]

- **Return a fixed envelope** from every tool: ok, data, reason, plus a short instruction telling the model what to do next. The owner's agent has a table of result codes in its prompt, one recovery path per code. [n8n-community-silent-failure] [owner-production-agent]
- **Route on ok=false in workflow logic** (an IF or Switch), not on a prompt rule, so a failed result never reaches the model as something it can answer. Keep "no rows" distinct from "timeout" and from "not permitted". [n8n-community-silent-failure]
- **Never confirm before a confirming result.** The prompt says it, and the pipeline builds the confirmation from the tool result. [owner-production-agent]
- After an important write, read the record back before telling the customer it is done. This is community-sourced and medium confidence: it catches "nothing happened", not "the wrong thing happened". [n8n-community-silent-failure]
- Call an external system once, reserve first and mark the row "processing", then confirm; an uncertain result tells the model to say it could not confirm and not to retry. A human unlocks stuck rows, so alert on rows left in "processing". [owner-production-agent]

## 5. Timeouts and saved data

- Set a workflow timeout; on Cloud the plan caps its maximum. [n8n-docs-workflow-settings]
- Decide what execution data to keep: failed and successful production runs are separate switches, and the structure check warns when the timeout is not a positive number (`execution-timeout`). **Manual executions must stay saved** (`manual-runs-saved`, an error): without them an exam has no evidence. [n8n-docs-workflow-settings] [factory-spec] (§8.4)
- Execution data holds customer messages. Retention should match the client's privacy policy (`knowledge/security/privacy.md`). [n8n-docs-security-checklist]
