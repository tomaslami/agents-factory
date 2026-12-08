# n8n gotchas

Read this when a result is surprising, before a review of an n8n workflow, or when writing a scenario that depends on how n8n behaves. Each item says what bites, why, and the habit that avoids it. Sources were read on 2026-12-07. Items marked "observed" come from read-only calls on the owner's instance.

## About the connector and its data

- **An execution does not say which version ran.** Read the draft version id before and after an exam; that is how a run is tied to a version. (observed) [factory-connector-observations]
- **Execution data carries a resume token.** It comes back with the data; treat it as a secret and never store it. (observed) [factory-connector-observations]
- **Filtering by node name does not hide business data.** It filters run data only; the error node and the execution stack still hold full node definitions and input items. (observed) [factory-connector-observations]
- **Unreadable workflows are listed anyway.** A workflow not made available to MCP appears in search but cannot be opened; the owner switches it on in n8n. (observed) [factory-connector-observations]
- **Settings are not part of a version.** A version holds nodes, connections and node groups only, so the version history cannot be relied on to show who changed a timeout or an error workflow; the diff against the release snapshot does. Whether a settings-only change also creates a new draft version is not yet observed (SPEC §17). [n8n-docs-version-history] [factory-spec] (§7.3, §9.4)
- **Error workflows fire only on production runs.** A passing exam says nothing about alerts. [factory-connector-observations]
- **Not yet observed:** what a manual run's execution mode is, what `execute_workflow`, `test_workflow` and `publish_workflow` return, and which version of a sub-workflow runs under a manual parent. Do not assume; the probe settles them. [factory-spec] (§17)

## About triggers and webhooks

- **Test URL versus production URL** is the most common reason "nothing arrives". [n8n-docs-webhook-common-issues]
- **A published workflow is not subscribed to the Meta account.** Messages never arrive and no failed execution is shown. [n8n-docs-whatsapp-trigger]
- **One WhatsApp webhook per app:** testing overwrites production. [n8n-docs-whatsapp-trigger]
- **Failed triggers have no execution.** An error workflow's payload then lacks an execution id and link. [n8n-docs-error-handling]
- **The chat trigger runs the workflow for every message**, so ten messages are ten executions; its allowed origins default to every origin; leave public access off while building. [n8n-docs-chat-trigger]
- **Form trigger data under the production URL is invisible in the editor**; read the executions list. [n8n-docs-form-trigger]
- **Batched deliveries.** A POST may hold many updates; reading only the first loses the rest (the owner's production agent did). [meta-wa-webhook-endpoint] [owner-production-agent]

## About nodes and flow

- **"Always output data" can loop forever** when an IF node follows. [n8n-docs-nodes-settings]
- **A sub-workflow with errors cannot be triggered by its parent.** Fix the child first. [n8n-docs-execute-subworkflow-trigger]
- **"Accept all data" on a sub-workflow trigger skips input validation.** Prefer declared fields so a malformed call fails at the boundary. [n8n-docs-execute-subworkflow-trigger]
- **Credentials in item data are visible in executions.** The owner's agent put an access token in an item field and a header expression, so it was readable in execution data. Keep tokens inside the node that uses them. [owner-production-agent]
- **Data tables are small.** Code nodes cannot read their values directly; tables belong to one project. [n8n-docs-data-tables]
- **A fixed memory session key is shared by every user.** The structure check requires at least one expression in the memory node (`memory-declared`). [factory-spec] (§8.4)

## About design drift

- **Hard-coded tenant ids.** The owner's agent held one organization id literally in about 25 nodes; cloning it for a second customer meant 25 edits. Keep one source (`tenant-single-source`). [owner-production-agent] [factory-spec] (§8.4)
- **Duplicated logic drifts.** A copy of a sub-workflow's validation inside the main workflow gave two different validations. Extract one sub-workflow and call it from both paths. [owner-production-agent]
- **Stale notes and comments.** A note describing a removed path and a comment that said 10 seconds beside a node that waited 15 both misled. Re-read notes whenever behavior changes. [owner-production-agent]
- **Facts in the prompt go stale.** Prices, hours and holiday dates inside a long prompt are quoted after they change. Keep them in a table the agent reads. [owner-production-agent]
- **Burst handling has races.** A buffer read followed by a delete is not atomic: a message arriving between the two is answered twice or lost, and the wait holds an execution open per message. [owner-production-agent]
- **Pause flag, no inbox.** A bot that drops messages while a human has the chat leaves the human blind; store paused messages for them. [owner-production-agent]

## A habit that covers most of these

When a job's result surprises you, re-fetch the draft at `execution` level and compare version ids before theorizing. A human editing in n8n produces many "impossible" results. [factory-spec] (§7.1)
