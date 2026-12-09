# Stage: explore

`agentfactory <command>` below is the CLI call defined in `orchestrator/PROTOCOL.md` §1.

## Purpose

Find out exactly where the change lands before anyone touches the draft: the nodes, tools, prompts, tables, rules and scenarios it touches, read from the outline and the exports, with the risk of each. In `new-client` the stage inventories the client's n8n instance instead; in `adopt` it describes the agent as it exists.

## Who runs it

`explorer` (`agentfactory:explorer`). The orchestrator first makes sure the workflows are captured and rendered:

1. The explorer's fetch duty has run for this job (the start export, `orchestrator/PROTOCOL.md` §6), or runs now.
2. `agentfactory export take --job <id> --as start` succeeded.
3. `agentfactory export outline --job <id> --as start` wrote `raw/outline-<key>.md` for each workflow.

In `new-client` there is no agent and no export: the explorer reads the instance directly. In `adopt` the order is fetch duty, then `agent init`, `agent bind` and `job set --agent`, then the export and the outline, then this stage.

## Inputs

- `request.md`, `context-pack.md`, `understanding.md`; `spec.md` and `decision.md` when they exist.
- `raw/outline-<key>.md` and, for detail, `raw/export-<key>-start.json` (and `-live.json` when the published version differs from the draft).
- The agent's `agent.json`, `design.md`, scenarios, `debt.json`; the client's rules, ADRs and `risk-map.json`.

## Artifact

`impact.md` in the job folder, from `${CLAUDE_PLUGIN_ROOT}/templates/job/impact.md`: entry points; nodes and workflows (will change, read only, at risk, with risk); AI parts touched; data touched; scenarios covering the area and the gaps; rules and decisions in the area; the risk read with estimated changed nodes and files; notes for the builder. In `new-client`: the instance inventory (workflows, credential types only, error workflow, data tables, candidates for adoption). In `adopt`: the agent inventory.

## Exit condition

`impact.md` exists in the job folder and is not empty.

## Failure handling

Every `--reason`, `--note`, title and `queue add` line below is an English placeholder: the owner reads the real text on the board, so write it as `orchestrator/PROTOCOL.md` §5 (*What the owner reads*) says.

- **Fetch duty `BLOCKED`** because a workflow is not available to MCP → tell the owner which workflow and that they must make it available to MCP in n8n; `agentfactory job set-status <id> waiting-human --kind owner-step --reason "<workflow> not available to MCP"`; resume when they confirm.
- **`export take` exits 2** (a missing or stale capture) → it names the call to make: dispatch the explorer's fetch duty again, then retry.
- **Rules, decisions or areas the context pack lacked** → fold them into the pack before build.
- **Red changes** in the risk read (credentials, entry checks, the test door, external or irreversible tools, data files, sensitive settings) → the builder is dispatched on `opus`; if the job's weight is lighter than the risk requires, re-plan or let the gate upgrade it, and tell the owner.
- **The change is larger than the job** → propose a split to the owner (`agentfactory job split`).
- **`NEEDS-INFO`**, **`BLOCKED`** → as in `stages/understand.md`.
