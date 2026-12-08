# Plans and features

This is the one file that lists which n8n features depend on the plan or the version. Other files say "see plans-and-features" and name a fallback. Read it in preflight (when `agentfactory.json` has `plan` and `version` filled) and before promising a client anything that depends on a feature. All entries were read on 2026-12-07 on the cited page. The connector does not report plan or version; they are what the owner said, and stay unknown until asked. [factory-spec] (§5.1)

Docs pages show no date; versions come from the page text.

## Execution of the factory itself

| Need | Requires | If missing |
|---|---|---|
| Building workflows through the connector | Instance MCP access enabled by an owner or admin; building from n8n 2.13.0 [n8n-docs-mcp-server] | No build. Tell the owner |
| `publish_workflow` and `get_workflow_execution` | 2.12.0 [n8n-docs-mcp-tools-reference] | Delivery impossible through the factory; publish by hand and record |
| `search_projects`, `search_folders` | 2.14.0 [n8n-docs-mcp-tools-reference] | Ask the owner for project and folder ids |
| `test_workflow`, `prepare_workflow_pin_data` | 2.15.0 [n8n-docs-mcp-tools-reference] | Plumbing scenarios cannot run; rewrite the essential ones as `manual` scenarios that a person runs |
| `get_workflow_history`, `get_workflow_version` | 2.29.0 [n8n-docs-mcp-tools-reference] | No live export of a published version that differs from the draft; ask the owner to make the draft equal first |
| `detailLevel` on `get_workflow_details` (the cheap `execution` level) | 2.35.0 [n8n-docs-mcp-tools-reference] | Use `full` everywhere; heavier captures |
| `triggerNodeName` on `execute_workflow` (the test door needs it) | 2.36.0 [n8n-docs-mcp-tools-reference] | No behavior runs; behavior scenarios are `manual` |
| `get_workflow_versions_diff` | 2.36.0 [n8n-docs-mcp-tools-reference] | The CLI diffs exports instead; no loss |
| Read-only instance blocking, `update_credential_description` | 2.47.0 [n8n-docs-mcp-tools-reference] | None needed |
| Review policy that blocks publishing and reports the version needing approval | 2.50.0 [n8n-docs-mcp-tools-reference] | On older instances publishing is never blocked this way |

Each workflow also needs "available in MCP" switched on by its owner; that is per workflow, not per plan. [n8n-docs-mcp-server]

## Version history and naming

- History retention: all plans keep 24 hours; Cloud Pro keeps five days; Cloud Enterprise and self-hosted Enterprise keep full history. Fallback: the factory's own release snapshots (`knowledge/operations/rollback.md`). [n8n-docs-version-history]
- Named versions (protected from pruning): Cloud Pro and Enterprise, self-hosted Business and Enterprise. Fallback: still give every `update_workflow` a version name; the snapshot holds the content whatever the plan. [n8n-docs-save-publish]

## Privacy and security

- Execution data redaction: Enterprise only (Cloud and self-hosted); per workflow from 2.16.0, instance-wide enforcement from 2.26.0. It does not cover console output of code nodes, webhook responses, data passed onward or what is stored in the database. Fallback: turn off saving of successful production executions for workflows that handle personal data, and set short retention; but manual executions must stay saved (`manual-runs-saved`). [n8n-docs-redaction] [n8n-docs-workflow-settings]
- External secret stores: n8n's checklist recommends one for production credentials on Enterprise. Fallback: n8n's own credentials, never in parameters. [n8n-docs-security-checklist]

## Environments

- Source-control Environments (classic): Cloud Enterprise, self-hosted Business and Enterprise, from 1.1.0; syncs workflows, tags and credential and variable stubs, never the values. A newer Environments feature is in preview from 2.47.0 on Enterprise. Fallback: the factory's snapshots and one instance per environment. [n8n-docs-environments]
- Separate dev and prod instances are n8n's own advice, whatever the plan. [n8n-docs-security-checklist]

## Data and evaluation

- Data tables: 200 MiB for the whole instance by default (adjustable on self-hosted), warnings at 80% and at the limit, inserts fail past it; plan availability is not stated on the page. Fallback: an external database for volume. [n8n-docs-data-tables]
- n8n's built-in metric-based evaluations: Cloud Pro and Enterprise, self-hosted Enterprise; Cloud Starter and registered Community for a single workflow only. The factory's exam does not depend on them. [n8n-docs-evaluations-metric]

## Hosting

- A webhook that is not answered within 100 seconds fails on n8n Cloud; self-hosted behavior depends on the proxy in front. [n8n-docs-webhook-common-issues]
- Cloud enforces a maximum workflow timeout per plan. [n8n-docs-workflow-settings]
