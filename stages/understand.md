# Stage: understand

`agentfactory <command>` below is the CLI call defined in `orchestrator/PROTOCOL.md` §1.

## Purpose

Restate the request against the business as it actually is — its brief, its rules, its decisions, the agent as it is built today — before anyone designs or builds. Surface conflicts, open questions and what the request implies but does not say, and estimate size and risk from evidence so the job carries the right weight. In `incident`, decide first whether the failure is real at all.

## Who runs it

- `analyst` (`agentfactory:analyst`), the default role for this stage in `flows/flows.json`.
- `triager` (`agentfactory:triager`) in `incident` (`roles.understand`).
- In bootstrap flows the orchestrator also interviews the owner here: in `new-client`, around the analyst's digest of the client's material; in `adopt`, after the analyst drafts what the brief should say (`orchestrator/PROTOCOL.md` §4).

## Inputs

- `request.md` and `context-pack.md`, always.
- `impact.md`, when the explorer ran first (`adopt`; `new-client` when its inventory is ready).
- The client's files the context pack points to; the agent's `design.md`, `agent.json`, scenarios and `raw/outline-<key>.md`, when the job has an agent.
- For the triager: the agent's production executions, read through the connector.

## Artifact

`understanding.md` in the job folder, from `${CLAUDE_PLUGIN_ROOT}/templates/job/understanding.md`: the request restated, business context with sources, rules and decisions in play, conflicts, scope, assumptions marked `(unconfirmed)`, blocking and non-blocking open questions, the size and risk estimate (risk, changed nodes, changed files, split proposal), brief updates expected. The triager adds a `Classification:` line.

Besides it:

- in `bugfix`, the analyst also writes the scenario that reproduces the problem (no bugfix plan has a specify stage), directly with `status: active`: the owner's report is the confirmation;
- in `incident`, the triager writes the reproducing scenario of a real failure, also directly `active`.

## Exit condition

`understanding.md` exists in the job folder and is not empty.

## Failure handling

Every `--reason`, `--note`, title and `queue add` line below is an English placeholder: the owner reads the real text on the board, so write it as `orchestrator/PROTOCOL.md` §5 (*What the owner reads*) says.

Before advancing, the orchestrator reads the artifact:

- **Conflict** with a rule, an ADR, a constraint or the voice's "never" list → `agentfactory job set-status <id> waiting-human --reason "Conflicts with <id>"`; show the owner the conflict and the options (change the request, change the rule with `business-rule`, supersede the ADR with `decision`, cancel).
- **Blocking open question** or `NEEDS-INFO` → `agentfactory job set-status <id> needs-info --kind question --reason "<question>"`; ask; record the answer in the context pack; `agentfactory job resume <id>`; dispatch the same role again.
- **Split proposal** the owner accepts → `agentfactory job split <id> --titles "<a>" "<b>"`.
- **Different weight.** Run `agentfactory weight --type <type> --risk <risk> --nodes <n> --files <n>` with the estimate. If the weight differs from the job's and nothing past understand has run, re-plan (`orchestrator/PROTOCOL.md` §5).
- **Incident classified `noise`** (including a cause outside the workflow) → `agentfactory job set-status <id> rejected --reason "Noise: <evidence>"`; tell the owner, and what a person must do when the cause is outside the workflow. **`duplicate`** of an open job → `agentfactory job set-status <id> cancelled --reason "Duplicate of <job id>"`.
- **A reproducing scenario was written** (`bugfix`, `incident`, directly `active`) → its baseline runs at the end of the last stage before build (understand in the `fast` plans, explore otherwise), `orchestrator/PROTOCOL.md` §9.3. If the baseline does not fail, the scenario does not reproduce the problem: dispatch the same role again with that fact, or ask the owner for a better description.
- **`rollback`** → once the owner confirmed which release to return to, `agentfactory rollback plan --job <id> [--release <n>]` before advancing.
- **`BLOCKED`** → `agentfactory job set-status <id> blocked --reason "<reason>"`; tell the owner what would unblock it.
