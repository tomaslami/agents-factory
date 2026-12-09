# n8n connector: observed response shapes

Observed 2026-12-07 through the official n8n MCP connector, with read-only calls against a self-hosted instance. Only the structure below is real: every value is a placeholder. Nothing here was taken from tool descriptions alone unless marked "from the tool description".

## Why this matters

The factory's CLI cannot talk to n8n. It works on what the connector returned, so the build contract has to name the fields the CLI reads.

## `search_workflows`

```json
{ "data": [ { "id": "…", "name": "…", "description": "…", "active": true,
              "createdAt": "…", "updatedAt": "…", "triggerCount": 1,
              "availableInMCP": true, "parentFolderId": "…", "tags": [] } ],
  "count": 1 }
```

- `availableInMCP` is per workflow. Workflows with `false` are listed but cannot be read or run through the connector.

## `get_workflow_details` (`detailLevel: "full"`)

```json
{
  "workflow": {
    "id": "…", "name": "…", "active": true, "isArchived": false,
    "versionId": "<uuid of the current draft>",
    "activeVersionId": "<uuid of the published version, or null>",
    "triggerCount": 1, "nodeCount": 5, "createdAt": "…", "updatedAt": "…",
    "settings": { "executionOrder": "v1", "availableInMCP": true, "timezone": "…" },
    "tags": [], "parentFolderId": "…", "description": "…",
    "scopes": ["workflow:read", "workflow:update", "workflow:publish", "workflow:execute", "…"],
    "canExecute": true,
    "connections": { "<source node name>": { "main": [[ { "node": "<target node name>", "type": "main", "index": 0 } ]] } },
    "nodes": [ { "id": "<uuid>", "name": "…", "type": "n8n-nodes-base.postgres", "typeVersion": 2.7,
                 "position": [440, 300], "parameters": { "…": "…" },
                 "credentials": { "postgres": { "id": "…", "name": "…" } }, "webhookId": "…" } ],
    "nodeGroups": [],
    "activeVersion": { "sameAsDraft": true },
    "meta": { "…": "…" }
  },
  "triggerInfo": "plain text describing each trigger and the input it expects"
}
```

- `versionId` is the draft and `activeVersionId` the published version; `activeVersion.sameAsDraft` says whether they match.
- Nodes and connections are in n8n's native workflow format. Connections are keyed by node **name**.
- Credentials appear as id and name only, never secret data.
- Sticky notes are nodes of type `n8n-nodes-base.stickyNote`.
- `settings.errorWorkflow` is absent when no error workflow is set.

## `get_workflow_history`

```json
{ "success": true, "workflowId": "…",
  "versions": [ { "versionId": "…", "authors": "…", "name": "…", "description": "…",
                  "autosaved": false, "createdAt": "…", "updatedAt": "…" } ],
  "count": 1 }
```

## `search_workflow_executions`

```json
{ "data": [ { "id": "123", "workflowId": "…", "status": "success", "mode": "trigger",
              "startedAt": "…", "stoppedAt": "…", "waitTill": null } ],
  "count": 1, "estimated": false }
```

- `mode` was `trigger` on scheduled production runs. The value for a run started with `execute_workflow` in manual mode was not observed.

## `get_workflow_execution`

Metadata only (default):

```json
{ "execution": { "id": "123", "workflowId": "…", "mode": "trigger", "status": "error",
                 "startedAt": "…", "stoppedAt": "…", "retryOf": null, "retrySuccessId": null, "waitTill": null } }
```

With `includeData: true`:

```json
{
  "execution": { "…": "as above" },
  "data": {
    "version": 1,
    "startData": {},
    "resultData": {
      "error": { "name": "NodeOperationError", "message": "…", "description": "…",
                 "node": { "…": "the full node definition, parameters included" }, "stack": "…" },
      "runData": {
        "<node name>": [ { "startTime": 0, "executionIndex": 0, "source": [], "hints": [],
                           "executionTime": 1, "executionStatus": "success",
                           "metadata": { "tokenUsage": { "inputTokens": 0, "outputTokens": 0 } },
                           "data": { "main": [[ { "json": { "…": "…" }, "pairedItem": { "item": 0 } } ]] } } ]
      },
      "lastNodeExecuted": "<node name>"
    },
    "executionData": {
      "contextData": {}, "nodeExecutionStack": [], "metadata": {},
      "waitingExecution": {}, "waitingExecutionSource": {},
      "runtimeData": { "version": 1, "establishedAt": 0, "source": "trigger",
                       "triggerNode": { "name": "…", "type": "…" },
                       "redaction": { "version": 2, "production": false, "manual": false } }
    },
    "resumeToken": "<secret-like token>"
  }
}
```

Findings that shape the design:

1. **An execution does not say which workflow version ran.** The factory binds a test run to a version by reading the draft `versionId` before and after the exam.
2. **`resumeToken` comes back with the data.** Treat it as a secret: never store it.
3. **`nodeNames` filters `runData` only.** `resultData.error.node` and `executionData.nodeExecutionStack` still carry full node definitions and input items, so a filtered call can still return business data.
4. **Run data is n8n's native format**, keyed by node name, one entry per run of the node.
5. **Token usage of the native Anthropic node** sits on the run entry as `metadata.tokenUsage` with `inputTokens` and `outputTokens`. No cache fields were present in the sample. Where a LangChain chat-model sub-node of an AI Agent reports usage was not observed.
6. `resultData.error` exists only on failed runs.

## From the tool descriptions (not exercised)

- `execute_workflow`: `executionMode: "manual"` tests "the current workflow", `"production"` runs "the published workflow". It returns the execution id at once, without waiting.
- `test_workflow`: trigger nodes, nodes with credentials and HTTP Request nodes are pinned; logic nodes run for real, including credential-free I/O nodes.
- `publish_workflow`: takes `workflowId` and an optional `versionId`; without it, the current draft is published.
- `update_workflow` → `setWorkflowSettings`: `errorWorkflow` fires for production executions only, never for manual or test runs. `saveManualExecutions` decides whether manual runs are kept; a managed agent needs them kept, or there is no evidence to read.
- `get_workflow_execution` requires both `workflowId` and `executionId`; `includeData`, `nodeNames` and `truncateData` are optional. `truncateData` caps the items returned per node output. Because the recorder names a capture after `workflowId` first, a real fetch is filed under the workflow, not under the execution id.

## Not observed

- The responses of `execute_workflow`, `test_workflow` and `publish_workflow`.
- An execution record created by a manual run, and its `mode`.
- Run data of an AI Agent node with tools and a chat-model sub-node (tool calls, token usage, cache reads).
- What a `PostToolUse` hook receives as `tool_response` for these tools.

A two-node probe workflow (manual trigger and one Set node), run once in manual mode and then archived, would settle the first two and the last. It needs the owner's go-ahead because it writes to the instance.

## Second pass (2026-12-07): detail levels, versions, input schemas

Read-only calls on one small workflow of the owner's instance, plus the tool schemas the connector publishes. Values below are placeholders.

### `search_workflows`

`{ data: [ { id, name, description, active, createdAt, updatedAt, triggerCount, availableInMCP, parentFolderId, tags } ], count }`

- `availableInMCP` is per workflow. Most of the owner's older workflows have it `false`: the connector lists them but cannot open them. The setting is not among those `update_workflow` can change, so the owner turns it on in n8n.

### `get_workflow_details` with `detailLevel: "execution"`

`{ workflow: { id, name, active, isArchived, versionId, activeVersionId, triggerCount, nodeCount, createdAt, updatedAt, settings, tags, parentFolderId, description, scopes, canExecute }, triggerInfo }`

- No nodes and no connections. It does carry `versionId`, `activeVersionId` and `settings`, so it is the cheap way to read the current version ids.
- `triggerInfo` is prose that names each trigger node and says how to feed it.
- The only other level is `full` (the default).

### `get_workflow_version`

`{ success, versionId, workflowId, authors, name, description, createdAt, updatedAt, nodes, connections, nodeGroups }`

- **No `settings`.** A version holds nodes, connections and node groups. Settings belong to the workflow, so a settings change is not gated by a publish.
- Node objects have the same shape as in `get_workflow_details`, credentials included (`{ <type>: { id, name } }`).

### Input schemas the hooks depend on

- `execute_workflow`: `workflowId`, `executionMode` (`manual` | `production`, required), `triggerNodeName` (required when `inputs` is given), `inputs` as exactly one of `{ chatInput: <string> }`, `{ formData: <object> }`, `{ webhookData: { method, body, headers, query } }`. No inputs for schedule and manual triggers. It returns the execution id at once, without waiting.
- `test_workflow`: `workflowId`, `pinData` (required; by node name, each item wrapped in `json`), optional `triggerNodeName`, optional `timeout` in seconds (default 300). Trigger nodes, nodes with credentials and HTTP Request nodes are pinned; other nodes run for real, including credential-free I/O nodes.
- `publish_workflow`: `workflowId`, optional `versionId` (without it, the current draft is published).
- `restore_workflow_version`: `workflowId`, `versionId`; re-applies that version as the draft and adds a history entry.
- `unpublish_workflow`, `archive_workflow`: `workflowId` only.
- `update_workflow`: `workflowId`, `operations` (1 to 100, atomic except node-group operations), `versionName`, `versionDescription`. Operation `type` is one of `updateNodeParameters`, `setNodeParameter`, `addNode`, `removeNode`, `renameNode`, `addConnection`, `removeConnection`, `setNodeCredential`, `setNodePosition`, `setNodeDisabled`, `setNodeSettings`, `setWorkflowMetadata`, `setWorkflowSettings`, `addTags`, `removeTags`, `setNodeGroups`, `addNodeGroup`, `removeNodeGroup`, `updateNodeGroup`.
- Workflow settings reachable through `setWorkflowSettings`: `errorWorkflow`, `callerPolicy`, `callerIds`, `executionOrder`, `executionTimeout`, `timezone`, `saveDataErrorExecution`, `saveDataSuccessExecution`, `saveExecutionProgress`, `saveManualExecutions`, `timeSavedPerExecution`.

### Still not observed

Unchanged from the list above, plus: whether a settings-only `update_workflow` creates a new draft version, and which version of a sub-workflow runs when its parent is executed manually.
