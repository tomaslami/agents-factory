# Claude plugins: surfaces and constraints

Researched 2026-12-07 against the official plugin documentation. Scope: what a plugin made of skills, subagents, hooks and a CLI can rely on, on each Claude surface. Confidence is noted per point.

## Key takeaways

- Full plugin support (skills, subagents, hooks, MCP, `bin/`, `userConfig` prompts) exists only in Claude Code: CLI, VS Code and the desktop app's Code tab.
- Cowork loads skills, commands, agents, hooks and remote MCP, but **a top-level `bin/` folder blocks installation** and it does not prompt for `userConfig` values.
- Chat (claude.ai web, desktop, mobile) loads skills only; agents and hooks are ignored.
- Scripts and command hooks need a runtime on the user's machine. Markdown-only plugins need none.
- A `PreToolUse` hook can match an MCP tool by regex (`mcp__.*__publish_workflow$`) and block it with exit code 2. This is the only place a plugin can put a hard lock on an MCP call.
- A subagent that omits `tools` inherits every tool of the session, MCP tools included. `AskUserQuestion` is filtered out of subagents, so interviews belong to the main session.
- `claude plugin eval` can test the plugin itself: cases in `evals/<case>/prompt.md` with graders (`regex`, `tool_used`, `tool_order`, `file_exists`, `llm`, `baseline`).

## Findings

### Surfaces
- **Claude Code CLI, VS Code, desktop Code tab:** everything works. Install with `/plugin`, "+ > Add plugins" in the desktop app, or `claude plugin install`. Source: https://code.claude.com/docs/en/plugins/install.md. Confidence: high.
- **Cowork:** skills, commands, agents, hooks, remote MCP. Local MCP only when the session runs on the user's computer. `${user_config.*}` MCP servers are ignored unless every option has a default. Top-level `bin/` blocks installation. Source: https://claude.com/docs/plugins/platform-support. Confidence: high.
- **Chat:** skills load, commands load as skills, agents and hooks are ignored, remote MCP servers appear under Connectors. Same source. Confidence: high.
- **Cloud sessions** do not load local plugins; plugins added on claude.ai sync into Claude Code as `<name>@synced`.
- **Non-developer install path:** claude.ai > Customize > Plugins > Add marketplace (GitHub repository; a private one needs the Claude GitHub App) or Upload plugin (zip). Source: https://claude.com/docs/plugins/overview. Confidence: high. Mobile install: not documented.

### MCP inside a plugin
- A plugin can declare servers in `.mcp.json` or the `mcpServers` manifest key; remote entries use `"type": "http"`. Sources: https://code.claude.com/docs/en/plugins/components.md, https://code.claude.com/docs/en/plugins/manifest-reference.md.
- A per-user URL is possible in Claude Code through `userConfig` and `${user_config.KEY}`; Claude Code prompts when the plugin is enabled. Sensitive values go to the OS credential store.
- Not documented: any way for a plugin to reference an account-level connector, or how connector tools are named. Do not hard-code the server id.

### Subagents
- Supported frontmatter includes `name`, `description`, `tools`, `disallowedTools`, `model`, `maxTurns`, `effort`, `skills`, `color`. Plugin agents ignore `hooks`, `mcpServers`, `permissionMode` and `initialPrompt`. Source: https://code.claude.com/docs/en/sub-agents.md. Confidence: high.
- `model` accepts `sonnet`, `opus`, `haiku`, `fable`, a full model id or `inherit`; a per-invocation override wins.
- Omit `tools` to inherit MCP tools. The documented wildcard is `mcp__<server>__*`; a bare `mcp__*` is documented only for `disallowedTools`.

### Hooks
- Matchers are regexes on `mcp__<server>__<tool>`. Exit code 2 blocks the call and stderr is shown as the reason; a JSON `permissionDecision: "deny"` also works. Source: https://code.claude.com/docs/en/hooks.md. Confidence: high.
- Hook types: `command`, `http`, `mcp_tool`, `prompt`, `agent` (experimental). Whether a `prompt` hook works on `PreToolUse` was not confirmed.
- On Windows, shell-form commands run in Git Bash, or PowerShell when Git Bash is absent. Exec form needs a real executable, not a `.cmd` shim.
- Plugin hooks run in Claude Code (including the desktop Code tab) and in Cowork, on every matching call once the plugin is enabled.

### Skills
- Frontmatter: `name`, `description`, `argument-hint`, `arguments`, `disable-model-invocation`, `user-invocable`, `allowed-tools`, `model`, `effort`, `context`, `agent`, among others. Variables: `${CLAUDE_PLUGIN_ROOT}`, `${CLAUDE_PLUGIN_DATA}`, `${CLAUDE_PROJECT_DIR}`, `${CLAUDE_SKILL_DIR}`. Source: https://code.claude.com/docs/en/skills.md. Confidence: high.
- A skill cannot guarantee a structured question tool on every surface. Write questions so they also work as plain text.

### Distribution
- A private Git repository is added with `/plugin marketplace add owner/repo` (or a URL or local path) using the user's own git credentials. Third-party marketplaces do not auto-update by default. Omit `version` in a git-hosted marketplace to use the commit SHA. Source: https://code.claude.com/docs/en/plugins/publish.md. Confidence: high.
- Organization owners can mark a plugin as available, installed by default or required.

### Testing the plugin
- `claude plugin validate <path> [--strict] [--json]` checks manifests, paths, frontmatter and `.mcp.json`. Source: https://code.claude.com/docs/en/plugins/cli-reference.md.
- `claude plugin eval` runs sandboxed cases with graders and options such as `--runs`, `--threshold`, `--mocks`, `--max-cost-usd`. Mocks replace plugin-declared MCP servers; whether account connectors can be mocked is not documented. Source: https://code.claude.com/docs/en/plugin-evals.md. Confidence: high.

### State
- `userConfig` is the documented store for settings; `${CLAUDE_PLUGIN_DATA}` (`~/.claude/plugins/data/<id>/`) survives updates and is per plugin, not per project. There is no documented per-project plugin store; a file under `${CLAUDE_PROJECT_DIR}` is the practical choice.

### Hooks, second pass (2026-12-07)

Asked for the design of two hooks on the n8n connector: a `PostToolUse` recorder and the `PreToolUse` publish lock. Sources: https://code.claude.com/docs/en/hooks.md, hooks-guide.md, sub-agents.md, mcp.md, env-vars.md, plugins/components.md, plugins/manifest-reference.md.

- **Hooks run inside subagents.** Plugin hooks fire for tool calls made by subagents, same as in the main conversation. The input carries `agent_id` and `agent_type`. Confidence: high.
- **`PostToolUse` input:** `tool_name`, `tool_input`, `tool_response`, `tool_use_id`, optional `duration_ms`, and `mcp_server` for MCP tools, plus the common fields (`session_id`, `transcript_path`, `cwd`, `hook_event_name`, `permission_mode`). A failed call gives the error text as a string. Confidence: high.
- **`PostToolUse` cannot block.** The tool already ran; exit 2 only shows stderr to Claude. It can add context or replace the output (`updatedMCPToolOutput` for MCP tools). Other non-zero codes and timeouts are non-blocking.
- **`PreToolUse` deny:** exit 2 with the reason on stderr, or JSON `hookSpecificOutput.permissionDecision: "deny"` with `permissionDecisionReason`. A deny holds even in bypass-permissions mode, and the hook fires before any permission-mode check. No stated preference between the two forms.
- **Environment:** hook processes get `CLAUDE_PLUGIN_ROOT`, `CLAUDE_PLUGIN_DATA`, `CLAUDE_PROJECT_DIR` and `CLAUDE_PLUGIN_OPTION_<KEY>` per `userConfig` value. `${CLAUDE_PLUGIN_ROOT}` works inside the command string; quote it in shell form.
- **File:** `hooks/hooks.json` at the plugin root, top-level `hooks` key, same shape as settings hooks. `timeout` is in seconds; default 600 for command hooks.
- **Large MCP results:** a successful non-image result over 50,000 characters is saved to a file under the session's tool-results directory and the model gets the path. `MAX_MCP_OUTPUT_TOKENS` (default 25,000) does not change that threshold.
- **Windows:** the command runs in Git Bash by default, in PowerShell when Git Bash is absent. Without Git Bash, a `PreToolUse` command hook that exits with a code other than 0 or 2 counts as a failure and blocks the call. Exec form (`command` plus `args`) needs a real executable, not a `.cmd` shim.
- **Desktop app:** the same hook events fire wherever Claude Code runs, the desktop app included.

## Could not verify

- The shape of `tool_response` for an MCP tool (raw result, content blocks or structured content), whether it is complete for large results, and whether a hook gets the full result or the file reference once a result is saved to a file. The recorder must accept every shape and the factory needs a second way in: importing the saved file by path.
- Regex syntax in matchers such as `mcp__.*__publish_workflow$`. The first pass read it as documented; the second pass found only `|` alternation documented. Confirm with a test run.
- Which Python launcher to call from a hook on Windows (`python`, `py -3`, `python3`).
- How account-level connector tools are named and whether they always reach plugin subagents.
- Whether `${user_config.*}` can fill OAuth fields of a bundled MCP server.
- `prompt` hooks on `PreToolUse`.
- Pages referenced but not read: plugins/org, plugins/admin, plugins/loading, plugins/security.
