# Hooks

Agents Factory ships exactly two hooks, both `command` hooks on n8n connector tools, declared in `hooks.json` (SPEC section 14). Both run the POSIX launcher `cli/agentfactory`, read the hook payload (JSON) on stdin and use its `cwd`, `tool_name`, `tool_input`, `tool_response`, `session_id`, `agent_type` and `tool_use_id`.

Both start by looking for a workspace (a folder with `agentfactory.json`) above the payload's `cwd`. When there is none they exit 0 at once. When the workspace has bound connectors (`agentfactory n8n bind`), a tool whose prefix is not one of them is ignored. Both print nothing on success. They run for calls made by subagents too, which is what lets them see the role agents' work.

There is no `SessionStart` hook and no catch-all matcher: a process starts only for the connector tools named in the matchers.

## `hook record` (PostToolUse)

The recorder. For each matching call it writes one capture to `.agentfactory/captures/<YYYYMMDD>/<HHMMSSmmm>-<tool>-<key>.json` in the workspace:

- `key` is the `workflowId` or `executionId` of the input, sanitized, or `x`.
- The response is parsed from whatever shape the harness delivers: a JSON object, a JSON string, a list of content blocks whose `text` parts join into JSON, or an object carrying `structuredContent` or `content`. When nothing parses, `response` is null, `ok` is false and `response_raw` keeps what arrived, cut at 2 MB.
- A failed tool call is recorded with `ok: false`.
- Scrubbing happens before anything is written: every `resumeToken` key is removed at any depth, and for `get_workflow_execution` the execution data is reduced to `runtimeData.source` and `runtimeData.triggerNode`.
- At most once a day it deletes captures older than `captures.retention_days`.

It always exits 0: a failure to record never disturbs the call. When a result was too large for the hook, `agentfactory captures import` builds the capture from the file Claude Code saved.

## `hook guard` (PreToolUse)

The guard decides before a production-changing call happens: `publish_workflow`, `unpublish_workflow`, `archive_workflow`, `execute_workflow` and `update_workflow` on a managed workflow (one listed in some `agent.json`). It exits 0 to allow and exits 2, with the reason and the fix on stderr, to deny. Calls on unmanaged workflows are always allowed.

| Call on a managed workflow | Allowed only when |
|---|---|
| `publish_workflow` | It carries a `versionId`, and `agentfactory deliver` for a job of that agent at stage `deliver` answers `publish` and lists exactly that workflow and version |
| `unpublish_workflow`, `archive_workflow` | The workflow is not published, or a job of that agent is at stage `deliver` with a recorded approval |
| `execute_workflow`, production mode (or no mode given) | Never |
| `execute_workflow`, manual mode | The workflow's role is `utility`, or the trigger named is the agent's test door |
| `update_workflow` that sets workflow settings, agent `live` | A job of that agent holds the draft and has a settings approval recorded |
| any other `update_workflow` | Always; the gate judges afterwards who made it |

Inside a workspace it fails closed: an internal error denies the call and says to run `agentfactory doctor`. A guarded call that names no workflow is denied. An `agent.json` that cannot be read denies every guarded call on a workflow the guard cannot place, because that file may be the one that declares it.

`hooks.json` sets `"onFailure": "block"` on the guard, so a guard that crashes, times out or cannot be started blocks the call instead of letting it through. The matchers are anchored (`^…$`) because a matcher is an unanchored regular expression. `claude plugin validate . --strict` (Claude Code 2.1.337) accepts the file as written; that proves the format, not the behavior — see the points below.

## Confirmed on a real session

Unit tests use synthetic payloads (`tests/fixtures/hooks/`) and cannot settle these. The main session confirms each one with the plugin installed, before the first pilot, and records the result here.

**Status after the first real client session (v0.2).** Confirmed: the recorder fires in the main session and inside role agents, and its captures carry `agent_type` (`agentfactory:builder`, `agentfactory:explorer`…) and `session_id` (points 3 and 5); the POSIX launcher runs from a hook on Windows and finds Python; a `get_workflow_details` result of about 212 KB reached the hook whole. Not consistent (point 2): a result of about 360,000 characters reached the hook as the harness's own "exceeds maximum allowed tokens… saved to <path>" text, not as the data, so the capture holds no workflow; `export take` reports that, and `captures import` on the saved file builds the capture (an imported capture carries `agent_type` and `session_id` as null, and `export take` accepts it). **Not confirmed:** that the guard has ever *denied* a call on a real session (point 4, and `onFailure: block`), and that the matcher fires only for the connector's tools (point 1). The guard leaves no trace when it allows, so a session that never saw a denial proves nothing about it yet. A supervised probe settles it: a `publish_workflow` on a throwaway managed workflow with no job at `deliver`, which must be denied.

1. The matcher syntax in `hooks.json` fires for the connector's tools (and only for them), and `"onFailure": "block"` blocks the call when the guard cannot run. Fires for them: confirmed. Only for them, and the block: not confirmed yet.
2. What `tool_response` contains for these tools, and whether it is complete for a result larger than 50,000 characters (if not, `captures import` is the rule for large workflows). Whole at about 212 KB; not at about 360,000 characters, so `captures import` is the rule.
3. The POSIX launcher `cli/agentfactory` runs from a hook on Windows (Git Bash) and finds Python. Confirmed.
4. The exit-code behavior of a failing guard on Windows (exit 2 blocks the call and shows the reason). Not confirmed yet: no denial has been seen.
5. The value of `agent_type` for a plugin role agent (for example `agentfactory:builder`), on which the gate's attribution step depends. Confirmed.
