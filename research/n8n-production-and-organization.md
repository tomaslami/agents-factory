# n8n: production and organization
Researched 2026-12-07. Scope: what n8n itself publishes (docs.n8n.io, blog.n8n.io) about running workflows in production and organizing them; AI building blocks are out of scope. docs.n8n.io was restructured: old paths such as /flow-logic/... now partly 404 and current content sits under /build/, /deploy/, /connect/, /administer/. None of the pages read show a publication date (the one blog post read does), so "no date shown" means read on 2026-12-07. The release-notes page lists n8n 3.4.5 as current stable and 3.5.4 as beta (latest dated entry 3.4.1, 2026-11-26), so the current line is 3.x; feature notes below cite the version the docs give. Always check the instance version.

## Key takeaways
- Draft vs published: edits autosave to a draft and never touch production; production runs the published version until you publish again. Restoring a version does not change production; you must publish it. No one-click production rollback is documented.
- Put an Error Workflow (starting with Error Trigger) on every production workflow. If the main workflow's trigger itself fails, the payload lacks execution ID/URL.
- Webhook test URL works only while listening (about 120 s); production URL works only while published. On Cloud a webhook that has not responded in about 100 s fails with 524: respond immediately, then use a status webhook.
- Per-node settings: Retry On Fail, On Error (stop / continue / continue with error output), Always Output Data, Execute Once.
- Execution data redaction is Enterprise-only (2.16.0+; instance enforcement 2.26.0+); it does not cover Code node console.log or webhook responses. Stored data is not encrypted.
- n8n's own security checklist: auth on every external webhook, shared N8N_ENCRYPTION_KEY across processes, block host-access nodes, separate dev and prod instances, retention matching compliance policy.
- Template rules are the only official canvas conventions: descriptive node names, readable execution path, one yellow overview note (100-300 words, top-left), white section notes for workflows of 4+ nodes (under 50 words), red warning notes, user-editable values grouped in one Edit Fields node, synthetic data only.
- Sub-workflows: Execute Sub-workflow Trigger with typed inputs (fields or JSON example) or accept-all; sub-workflow runs do not count toward plan execution limits; "This workflow can be called by" is the caller policy.
- Instance-level MCP (Settings > Instance-level MCP): opt-in per workflow ("Available in MCP"), OAuth recommended; it builds workflows from Workflow SDK code and can test, publish and unpublish them, but uses existing credentials; no documented credential-creation tool.
- Data Tables: built-in, project-scoped, 200 MiB default instance-wide cap; good for dedup markers and lookups, not high-volume data.
- Queue mode needs Redis + PostgreSQL, same encryption key everywhere, shared or S3 binary storage; not available on Cloud per n8n's blog.
- Environments (classic, Git-based) need Cloud Enterprise or self-hosted Business/Enterprise; credential and variable values are not synced.

## Practices

### Error handling
- **Rule:** Assign an error workflow to every production workflow.
  **Why:** Failures otherwise go unnoticed; the error workflow can alert by email or Slack.
  **How in n8n:** Workflow Settings > Error workflow; the target must start with an Error Trigger node; one error workflow can serve many workflows. Payload: execution ID and URL, retry reference, error message and stack trace, last node executed, run mode, workflow ID and name.
  **Source:** [Handle errors gracefully](https://docs.n8n.io/build/flow-logic/handle-errors-gracefully/) - n8n docs, no date shown.
  **Confidence:** high

- **Rule:** Handle the trigger-failure payload shape in alert workflows.
  **Why:** If the main workflow's trigger node fails, no execution exists, so execution ID/URL are missing and error details sit under a trigger section.
  **How in n8n:** Error Trigger output; branch on presence of execution fields.
  **Source:** same.
  **Confidence:** high

- **Rule:** Use Stop and Error to fail deliberately on invalid business conditions.
  **Why:** It marks the execution failed and fires the error workflow.
  **How in n8n:** Stop and Error node.
  **Source:** same.
  **Confidence:** high

- **Rule:** Set per-node failure behaviour explicitly; retry only transient failures.
  **Why:** Default stops the workflow; flaky external calls need retries, optional steps need to continue.
  **How in n8n:** node Settings tab: Retry On Fail (Max Tries 2-5, Wait Between Tries 0-5000 ms per the MCP tools reference; docs say it does not fix HTTP 429 rate limits because the wait is short and it reruns per item: use batching or Loop Over Items plus Wait instead); On Error: stop the workflow / continue using the last valid data / continue using the error output; Always Output Data (empty item when no data; docs warn about IF-node infinite loops); Execute Once; Notes and Display note in flow. The blog adds exponential backoff and the AI Agent fallback model.
  **Source:** [Nodes](https://docs.n8n.io/workflows/components/nodes/) - n8n docs, no date shown; [Handle rate limits](https://docs.n8n.io/integrations/builtin/handle-rate-limits) (search result only, page not read) ; [15 best practices for deploying AI agents in production](https://blog.n8n.io/best-practices-for-deploying-ai-agents-in-production/) - n8n blog, 2026-01-08.
  **Confidence:** medium (retry bounds from search summary of docs pages, not read directly)

- **Rule:** Set a workflow timeout and decide what execution data to keep.
  **Why:** Runaway executions consume capacity; stored data costs space and may contain personal data.
  **How in n8n:** Workflow Settings: Timeout workflow (Cloud caps the max), Save failed production executions, Save successful production executions, Save manual executions, Save execution progress (resume failed runs, adds latency). Self-hosted env vars: EXECUTIONS_TIMEOUT (-1 = off), EXECUTIONS_TIMEOUT_MAX (3600 s), EXECUTIONS_DATA_SAVE_ON_ERROR / _ON_SUCCESS (all), EXECUTIONS_DATA_SAVE_ON_PROGRESS (false), EXECUTIONS_DATA_SAVE_MANUAL_EXECUTIONS (true), EXECUTIONS_DATA_PRUNE (true), EXECUTIONS_DATA_MAX_AGE (336 h), EXECUTIONS_DATA_PRUNE_MAX_COUNT (10000). Workflow Settings also has Execution order (v1 recommended: finishes one branch before the next, top to bottom), Timezone (falls back to instance, then New York), Estimated time saved (feeds Insights).
  **Source:** [Workflow settings](https://docs.n8n.io/workflows/settings/); [Executions environment variables](https://docs.n8n.io/hosting/configuration/environment-variables/executions/) - n8n docs, no date shown.
  **Confidence:** high

### Webhooks
- **Rule:** Use the production URL in external systems; use the test URL only while building.
  **Why:** Test URL is registered by Listen for Test Event / Execute workflow (listens about 120 s) and shows data in the editor; production URL registers on publish and its runs appear only in the Executions tab. Wrong URL is a common failure.
  **How in n8n:** Webhook node.
  **Source:** [Webhook node](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.webhook/); [Webhook common issues](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.webhook/common-issues/) - n8n docs, no date shown.
  **Confidence:** high

- **Rule:** Respond quickly; split long jobs into start and status webhooks.
  **Why:** On Cloud, no response within about 100 s gives a 524 error.
  **How in n8n:** Webhook node Respond: Immediately (returns "Workflow got started."), When Last Node Finishes, Using 'Respond to Webhook' Node, Streaming response (needs streaming-capable nodes). Custom response code and headers available.
  **Source:** same.
  **Confidence:** high

- **Rule:** Authenticate every public webhook and restrict IPs where possible.
  **Why:** A blank IP allowlist means any caller; n8n's security checklist says to require authentication on webhooks that take external input.
  **How in n8n:** Authentication: Basic, Header, JWT, or n8n User Auth (OAuth2; Require Workflow Execute Permission on by default). Option IP(s) allowlist (others get 403). Max payload 16 MB (N8N_PAYLOAD_SIZE_MAX). Behind a reverse proxy set N8N_PROXY_HOPS. Only one webhook per path + method; extra methods need the multiple-methods setting.
  **Source:** [Webhook node](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.webhook/); [Security checklist](https://docs.n8n.io/deploy/host-n8n/configure-n8n/security/security-checklist/) - n8n docs, no date shown.
  **Confidence:** high

- **Rule:** Design for duplicate deliveries using a stored marker.
  **Why:** n8n's Data Tables page lists tracking markers to prevent duplicate runs as a use; the template guidelines require checking repeated runs for duplicates. No dedicated idempotency feature is documented.
  **How in n8n:** Data Table node (lookup then insert), or an external store.
  **Source:** [Data tables](https://docs.n8n.io/build/work-with-data/data-tables/); [Template submission guidelines](https://docs.n8n.io/contribute/create-templates/submission-guidelines/) - n8n docs, no date shown.
  **Confidence:** medium (pattern inferred from two statements)

### Draft/publish model (2.x)
- **Rule:** Treat editing as safe and publishing as the deployment step.
  **Why:** Edits autosave (about 1-5 s) to a draft; production is pinned to the published version.
  **How in n8n:** Publish button (Shift+P), optional version name (default UUID) and description. Asynchronous; only changed triggers are updated, unchanged ones keep running; settings-only changes republish automatically. States include published-partial (some triggers failed, workflow stays published; hover to see which) and failed-to-publish. Unpublish via dropdown (Ctrl/Cmd+U), Workflows list or version history. Optional workflow reviews block publishing while a review is open. One editor at a time.
  **Source:** [Save and publish workflows](https://docs.n8n.io/build/understand-workflows/save-and-publish-workflows/) - n8n docs, no date shown.
  **Confidence:** high

- **Rule:** Update automation that used the old Active toggle.
  **Why:** In 2.0 the active/inactive toggle was replaced by Publish and Unpublish. CLI update:workflow is being replaced by publish:workflow and unpublish:workflow (the --all flag on publishing is being removed); frontend hooks workflow.activeChange are deprecated for workflow.published. Also in 2.0: a resumed child workflow now returns its final output (not its input) to the parent; Start node removed (use Manual Trigger or Execute Workflow Trigger); Execute Command and Local File Trigger disabled by default (NODES_EXCLUDE); task runners on by default; N8N_BLOCK_ENV_ACCESS_IN_NODE defaults to true.
  **How in n8n:** Publish / Unpublish buttons, CLI publish:workflow.
  **Source:** [n8n 2.0 breaking changes](https://docs.n8n.io/2-0-breaking-changes/) - n8n docs, no date shown. (3.0 breaking changes guide exists, not read.)
  **Confidence:** high

- **Rule:** Roll back by restoring an older version, then publishing it.
  **Why:** Restore alone does not affect production.
  **How in n8n:** Workflow history icon > Options: restore, clone to new workflow, open in new tab to compare, download JSON; name a version. Versions saved on save, on restore and on Git pull; settings changes create none. Retention: all plans 24 h; Cloud Pro 5 days; full history on Enterprise. Named versions never pruned (Cloud Pro/Enterprise; self-hosted Business/Enterprise).
  **Source:** [View change history](https://docs.n8n.io/build/manage-workflows/view-change-history/) - n8n docs, no date shown.
  **Confidence:** high

### Workflow organization and canvas conventions
- **Rule:** Name nodes for their purpose and lay out nodes so the execution path reads easily.
  **Why:** Required of templates submitted to the library; the only official naming/layout rule found (no spacing or direction numbers).
  **How in n8n:** rename nodes; Execution order v1 runs branches top to bottom, left-most first.
  **Source:** [Template submission guidelines](https://docs.n8n.io/contribute/create-templates/submission-guidelines/) - n8n docs, no date shown.
  **Confidence:** high

- **Rule:** Document with sticky notes in the n8n template pattern.
  **Why:** n8n requires this for templates and recommends sticky notes for template workflows generally.
  **How in n8n:** one yellow overview note top-left, 100-300 words, headings How it works / Setup / optional Customization; white section notes (grey in dark mode) for workflows with 4+ nodes, under 50 words, spanning the grouped nodes; red warning note over a single critical node, sparingly. Notes support Markdown; sticky note behind nodes = visual grouping; also node Notes with Display note in flow.
  **Source:** [Sticky note guidelines](https://docs.n8n.io/contribute/create-templates/sticky-note-guidelines/); [Add notes and documentation](https://docs.n8n.io/build/understand-workflows/workflow-components/add-notes-and-documentation/) - n8n docs, no date shown.
  **Confidence:** high

- **Rule:** Keep editable values in one Edit Fields (Set) node; keep secrets in credentials only.
  **Why:** Template rule; also no secrets in parameters, code, expressions or notes; remove pinned data, webhook URLs, IDs and personal data before sharing exports.
  **How in n8n:** Edit Fields (Set) node; n8n credentials.
  **Source:** [Template submission guidelines](https://docs.n8n.io/contribute/create-templates/submission-guidelines/).
  **Confidence:** high

- **Rule:** Organize with folders, projects and tags; split into sub-workflows for reuse or memory.
  **Why:** Folders (since 1.85.0, nestable, drag and drop since 1.90.0) categorize; projects group workflows and credentials with roles Project Admin / Editor / Viewer; tags are instance-wide, so edits affect all users. The blog suggests a "Deprecated" folder when retiring workflows.
  **How in n8n:** Workflows list; tags via + Add tag; Favorites. Official docs give no workflow-description field and no numeric tag/naming scheme.
  **Source:** [Tag workflows](https://docs.n8n.io/build/manage-workflows/tag-workflows/); search summary of docs.n8n.io folders/projects pages (see Could not verify); blog post above.
  **Confidence:** medium

### Sub-workflows
- **Rule:** Start sub-workflows with Execute Sub-workflow Trigger and declare typed inputs.
  **Why:** Fields or JSON-example modes enforce structure; "Accept all data" leaves validation to you.
  **How in n8n:** trigger input mode: Define using fields below / Define using JSON example / Accept all data; caller restriction under Workflow Settings > This workflow can be called by (allowed values not listed on pages read).
  **Source:** [Execute Sub-workflow Trigger](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.executeworkflowtrigger/) - n8n docs, no date shown.
  **Confidence:** high

- **Rule:** Use Loop Over Items before Execute Sub-workflow to run once per item; decide on Wait For Sub-Workflow Completion.
  **Why:** The node sends all items into one execution; per-item mode was removed in n8n 3.0. The sub-workflow's last node output returns to the caller; it must be error-free or the parent cannot run it.
  **How in n8n:** Execute Sub-workflow node (source: database ID/list, local file, JSON, URL).
  **Source:** [Execute Sub-workflow](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.executeworkflow/); [Break workflows into smaller parts](https://docs.n8n.io/build/flow-logic/break-workflows-into-smaller-parts/) - n8n docs, no date shown. Sub-workflow runs do not count toward monthly execution or active-workflow limits.
  **Confidence:** high (error propagation details not documented on pages read)

### Security and privacy
- **Rule:** Follow n8n's production security checklist.
  **Why:** Official hardening list.
  **How in n8n:** TLS at proxy; set N8N_PROXY_HOPS, N8N_EDITOR_BASE_URL; strong N8N_ENCRYPTION_KEY identical on main/worker/webhook processes, backed up separately, rotate on schedule; block Execute Command, SSH, Read/Write Files via NODES_EXCLUDE (replaces default list); harden task runners; restrict outbound hosts (SSRF); SSO (SAML/LDAP Business+, OIDC Enterprise), 2FA Enterprise; least privilege; share credentials only with needed projects (Business/Enterprise); external secrets store and log streaming (Enterprise); N8N_TEMPLATES_ENABLED; run security audit; separate dev and prod instances.
  **Source:** [Security checklist](https://docs.n8n.io/deploy/host-n8n/configure-n8n/security/security-checklist/) - n8n docs, no date shown.
  **Confidence:** high

- **Rule:** Keep production secrets in an external vault where the plan allows.
  **Why:** Values are not stored in n8n's database.
  **How in n8n:** Settings > External Secrets; credential field set to Expression: {{ $secrets.<vault-name>.<secret-name> }}. Providers: 1Password (Connect Server), AWS Secrets Manager, Azure Key Vault, GCP Secrets Manager, HashiCorp Vault, Infisical (2.26.0). Values must be plain text; resolves only in credential fields. Enterprise only; multiple vaults 2.10.0; project vaults 2.11.0.
  **Source:** [External secrets](https://docs.n8n.io/external-secrets/) - n8n docs, no date shown.
  **Confidence:** high

- **Rule:** Redact execution data for workflows handling personal data (Enterprise).
  **Why:** Hides node inputs/outputs from execution viewers.
  **How in n8n:** Workflow Settings > Redact production execution data / Redact manual execution data = Redact (2.16.0+). Instance floor: Settings > Policies > Data redaction (2.26.0+; "Production executions" recommended). Item JSON replaced by empty object, binary removed, errors trimmed to type and HTTP status, node-author-sensitive fields always redacted. Reveal needs execution:reveal scope plus credential access; logged. Not covered: Code node console.log, webhook responses, onward data, database storage (not encrypted), field-level redaction; enforcement does not carry via source control. Non-Enterprise alternatives: Save failed/successful production executions off, shorter EXECUTIONS_DATA_MAX_AGE.
  **Source:** [Execution data redaction](https://docs.n8n.io/workflows/executions/execution-data-redaction/) - n8n docs, no date shown.
  **Confidence:** high (a search summary mentioned scope name workflow:updateRedactionSetting on another page; the page read lists enableRedaction/disableRedaction)

- **Rule:** Layer defences against prompt injection; do not rely on the prompt.
  **Why:** n8n docs have no dedicated prompt-injection guide; the Guardrails node and blog posts are the official material.
  **How in n8n:** Guardrails node (check text for violations incl. jailbreak with tunable threshold, PII/secret redaction, Block userinfo; LLM-based checks need a Chat Model). Blog: scoped credentials, workflow conditions and human approval for out-of-authority actions; never put raw credentials in prompts.
  **Source:** [Guardrails](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-langchain.guardrails) (known only via search result, page not read); [A Guide to Securing Production AI](https://blog.n8n.io/llm-guardrails/) (not read in full).
  **Confidence:** low-medium

### Scaling and reliability
- **Rule:** Use queue mode for high volume; cap concurrency.
  **Why:** Without a cap, concurrent production executions can overload the event loop.
  **How in n8n:** EXECUTIONS_MODE=queue on main, workers, webhook processors; Redis; PostgreSQL (no SQLite); same encryption key; worker concurrency default 10, keep at least 5; keep main out of webhook load balancer pool. Regular mode: N8N_CONCURRENCY_PRODUCTION_LIMIT (off by default, FIFO queue, applies only to webhook/trigger-started production runs; queued runs cannot be retried). Cloud: per-plan production limit shown in the executions tab. Multi-main is Enterprise.
  **Source:** [Enable queue mode](https://docs.n8n.io/deploy/host-n8n/configure-n8n/scaling/enable-queue-mode/); [Control concurrency](https://docs.n8n.io/deploy/host-n8n/configure-n8n/scaling/control-concurrency/); [Understand concurrency (Cloud)](https://docs.n8n.io/deploy/use-n8n-cloud/understand-concurrency/) - n8n docs, no date shown.
  **Confidence:** high

- **Rule:** Use Wait for long pauses and approvals; know its pitfalls.
  **Why:** Waits under 65 s stay in process; longer ones offload execution data to the database.
  **How in n8n:** Wait node resume modes: After Time Interval, At Specified Time, On Webhook Call, On Form Submitted; $execution.resumeUrl; Limit Wait Time; Ignore Bots (link previewers can trigger resume); times use server time, not workflow timezone; partial executions change the resume URL; webhook suffix must be appended manually.
  **Source:** [Wait node](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.wait/) - n8n docs, no date shown.
  **Confidence:** high

- **Rule:** In queue mode store binary data in S3/Azure Blob or a shared volume.
  **Why:** Default in queue mode is the database; filesystem needs an identical shared mount on every process; pruning affects only the active mode.
  **How in n8n:** N8N_DEFAULT_BINARY_DATA_MODE.
  **Source:** [Handle binary data](https://docs.n8n.io/deploy/host-n8n/configure-n8n/scaling/handle-binary-data/); queue mode page above.
  **Confidence:** medium (memory and S3 detail not on the page read)

### Observability
- **Rule:** Monitor with Insights, health endpoints and streamed logs; include execution links in alerts.
  **Why:** Blog lists these as maintenance practice.
  **How in n8n:** Insights (owners/admins; N8N_INSIGHTS_MAX_AGE_DAYS default 365, max 730; hourly data compacts to daily after 90 days, daily to weekly after 180; N8N_DISABLED_MODULES=insights turns it off); /healthz and /healthz/readiness; Prometheus metrics; log streaming (Enterprise on Cloud and self-hosted): Settings > Log Streaming, destinations syslog (UDP or TLS over TCP), generic webhook, Sentry; event groups workflow, node, audit, worker, AI node logs, runner, queue; env-var config from 2.19.0; Estimated time saved setting; custom OpenTelemetry span attributes in workflow settings; LangSmith tracing for LLM calls (blog). Token usage display: not found.
  **Source:** [Insights env vars](https://docs.n8n.io/deploy/host-n8n/configure-n8n/basic-configuration/use-environment-variables/insights/); [Stream logs to external systems](https://docs.n8n.io/administer/observe-and-log/stream-logs-to-external-systems) (search summary only); [15 best practices for deploying AI agents in production](https://blog.n8n.io/best-practices-for-deploying-ai-agents-in-production/) - n8n blog, 2026-01-08; [Workflow settings](https://docs.n8n.io/workflows/settings/).
  **Confidence:** medium

### Messaging channels (partial)
- **Rule:** For WhatsApp, subscribe the Meta app to the WhatsApp Business Account; do not mix test and production webhook URLs.
  **Why:** WhatsApp allows one webhook URL per app, so testing overwrites production; publishing does not create the Meta subscription.
  **How in n8n:** WhatsApp Trigger (events: incoming messages, template status/quality, account updates, etc.); WhatsApp Business Cloud node: Message > Send, Send and Wait for Response (Approval / Free Text / Custom Form), Send Template; Media > Upload, Download, Delete; HTTP Request with the same credential for unsupported operations. To test a published workflow, temporarily unpublish. Never DELETE the subscription to clear a conflict.
  **Source:** [WhatsApp Trigger](https://docs.n8n.io/integrations/builtin/trigger-nodes/n8n-nodes-base.whatsapptrigger/); [WhatsApp Business Cloud](https://docs.n8n.io/integrations/builtin/app-nodes/n8n-nodes-base.whatsapp/) - n8n docs, no date shown.
  **Confidence:** high; the 24-hour window and rate limits are not on n8n's pages.

- **Rule:** For Telegram use the Telegram node plus Telegram Trigger; for chat widgets use Chat Trigger with authentication and restricted origins.
  **Why:** Telegram node supports Message (text, media, edit, delete, pin), Callback (inline keyboards), Chat and File operations; most Message operations need the bot added to the channel first. Chat Trigger: every message runs the workflow and counts as an execution (10 messages = 10 executions); allowed origins default to all; load history by sharing the same memory sub-node between Chat Trigger and agent; responses via last node, Response nodes, or Streaming; custom responses must use a text or output field.
  **How in n8n:** Telegram, Telegram Trigger, Chat Trigger (hosted or embedded; Authentication None / Basic / n8n User Auth; keep public access off while building).
  **Source:** [Telegram node](https://docs.n8n.io/integrations/builtin/app-nodes/n8n-nodes-base.telegram.md); [Chat Trigger](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-langchain.chattrigger/) - n8n docs, no date shown.
  **Confidence:** high. Instagram/Messenger: no native-node information found (see Could not verify).

### Data Tables
- **Rule:** Use Data Tables for light, project-scoped state; use an external database for volume.
  **Why:** Default 200 MiB total per instance; warnings at 80% and at limit; past the limit inserts/updates fail.
  **How in n8n:** Data Table node, /datatables API, Data tables tab; N8N_DATA_TABLES_MAX_SIZE_BYTES. Uses: sharing data between workflows in a project, duplicate-run markers, prompts, evaluation data, lookup tables. Each table belongs to one project; Code nodes cannot access values directly.
  **Source:** [Data tables](https://docs.n8n.io/build/work-with-data/data-tables/) - n8n docs, no date shown.
  **Confidence:** high (plan availability and row limits not stated)

### Instance-level MCP and Workflow SDK
- **Rule:** Enable MCP deliberately and expose only chosen workflows.
  **Why:** Access is not scoped per client: every connected client sees all MCP-enabled workflows the user can access.
  **How in n8n:** Settings > Instance-level MCP > Enable MCP access (owner/admin); N8N_DISABLED_MODULES=mcp removes it; per-workflow "Available in MCP" (settings menu, card menu, bulk by project/folder, Auto-expose new workflows); OAuth recommended, or personal API-key token; clients: Claude Desktop, Claude Code, Claude.ai, Cursor, VS Code, Codex etc. Tools: search_workflows, get_workflow_details, execute_workflow (published version by default), test_workflow (pinned data, 5 min default, up to 60), prepare_workflow_pin_data, publish_workflow, unpublish_workflow, version history tools, search_projects/folders, list_workflow_tags, validate_workflow, create_workflow_from_code (projectId, folderId), update_workflow (1-100 atomic operations), get_workflow_sdk_reference, get_node_types, search_nodes, explore_node_resources, list_credentials. Building from 2.13.0; publish 2.12.0; search_folders 2.14.0. Limits: multi-step forms and human-in-the-loop flows cannot be executed; protected (read-only) instances allow only read-only tools; production runs need a published version; HTTP Request nodes need manual credential configuration.
  **Source:** [Connect to the n8n MCP server](https://docs.n8n.io/connect/connect-to-n8n-mcp-server/); [MCP server tools reference](https://docs.n8n.io/connect/connect-to-n8n-mcp-server/mcp-server-tools-reference/) (read about two thirds) - n8n docs, no date shown.
  **Confidence:** high for listed items; credential creation not documented.

### Environments and source control
- **Rule:** Run separate dev and production; promote via Git.
  **Why:** n8n's checklist and blog recommend it; classic Environments pair an instance with a Git branch.
  **How in n8n:** Push/pull of workflows, tags, variable and credential stubs; values not synced. Classic: Cloud Enterprise, self-hosted Business and Enterprise (since 1.1.0). A newer Environments feature is in Preview from 2.47.0 (Cloud Enterprise, self-hosted Enterprise). Protected instance is mentioned in MCP docs; not explained on the Environments page.
  **Source:** [Environments](https://docs.n8n.io/source-control-environments/understand/environments/); [Environments known limitations](https://docs.n8n.io/administer/environments/known-limitations/) - n8n docs, no date shown.
  **Confidence:** medium-high
  New Environments (Preview, Enterprise, 2.47.0+): promotes workflows with the credentials, variables, data tables and tags they use (not personal-project credentials, workflow descriptions or credential sharing settings); team projects only; instance owners/admins only; Git providers Generic Git and GitLab only; no multi-main; sub-workflows from other projects must already exist on the target.

## Could not verify
- Retry On Fail default values (bounds only from a search summary).
- Webhook signature verification (HMAC) guidance and webhook rate limiting: not on any n8n page read.
- Error propagation from sub-workflow to parent; caller policy allowed values.
- Official canvas spacing/layout direction, workflow description field (the new Environments page mentions workflow descriptions exist; format not read): not found.
- Folder and project docs, log streaming page, Guardrails and llm-guardrails pages: known only via search summaries, not read directly.
- Instagram/Messenger native nodes, token-usage display, credential sharing details, Telegram Trigger page, 3.0 breaking changes: not found/not read.
- Last ~146k characters of the MCP tools reference; whether MCP can create credentials: not documented in the parts read.
- Whether queue mode is unavailable on Cloud: stated only in an n8n blog post, not in docs.

## Sources
- https://docs.n8n.io/build/flow-logic/handle-errors-gracefully/
- https://docs.n8n.io/workflows/components/nodes/
- https://docs.n8n.io/workflows/settings/
- https://docs.n8n.io/hosting/configuration/environment-variables/executions/
- https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.webhook/
- https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.webhook/common-issues/
- https://docs.n8n.io/build/understand-workflows/save-and-publish-workflows/
- https://docs.n8n.io/build/manage-workflows/view-change-history/
- https://docs.n8n.io/workflows/executions/execution-data-redaction/
- https://docs.n8n.io/contribute/create-templates/submission-guidelines/
- https://docs.n8n.io/contribute/create-templates/sticky-note-guidelines/
- https://docs.n8n.io/build/understand-workflows/workflow-components/add-notes-and-documentation/
- https://docs.n8n.io/build/manage-workflows/tag-workflows/
- https://docs.n8n.io/build/flow-logic/break-workflows-into-smaller-parts/
- https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.executeworkflow/
- https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.executeworkflowtrigger/
- https://docs.n8n.io/deploy/host-n8n/configure-n8n/security/security-checklist/
- https://docs.n8n.io/external-secrets/
- https://docs.n8n.io/deploy/host-n8n/configure-n8n/scaling/enable-queue-mode/
- https://docs.n8n.io/deploy/host-n8n/configure-n8n/scaling/control-concurrency/
- https://docs.n8n.io/deploy/use-n8n-cloud/understand-concurrency/
- https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.wait/
- https://docs.n8n.io/deploy/host-n8n/configure-n8n/scaling/handle-binary-data/
- https://docs.n8n.io/build/work-with-data/data-tables/
- https://docs.n8n.io/connect/connect-to-n8n-mcp-server/
- https://docs.n8n.io/connect/connect-to-n8n-mcp-server/mcp-server-tools-reference/
- https://docs.n8n.io/source-control-environments/understand/environments/
- https://docs.n8n.io/integrations/builtin/trigger-nodes/n8n-nodes-base.whatsapptrigger/
- https://docs.n8n.io/integrations/builtin/app-nodes/n8n-nodes-base.whatsapp/
- https://blog.n8n.io/best-practices-for-deploying-ai-agents-in-production/
- https://docs.n8n.io/2-0-breaking-changes/
- https://docs.n8n.io/release-notes/
- https://docs.n8n.io/administer/environments/known-limitations/
- https://docs.n8n.io/deploy/host-n8n/configure-n8n/basic-configuration/use-environment-variables/insights/
- https://docs.n8n.io/integrations/builtin/app-nodes/n8n-nodes-base.telegram.md
- https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-langchain.chattrigger/
- Search-summary only: https://docs.n8n.io/administer/observe-and-log/stream-logs-to-external-systems, https://docs.n8n.io/integrations/builtin/handle-rate-limits, https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-langchain.guardrails, https://blog.n8n.io/llm-guardrails/
