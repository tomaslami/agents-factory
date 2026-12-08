# Stage: preflight

Rule zero of every flow. `agentfactory <command>` below is the CLI call defined in `orchestrator/PROTOCOL.md` §1.

## Purpose

Prove that the factory knows enough to work before anything is planned or built: the client's brief, its rules, the n8n connection, the agent and its harness, as the flow requires. Missing required context stops the flow, and the owner is told exactly what is missing. Nothing in this stage is a judgment call: the script inspects files and captures and reports.

## Who runs it

The script, called by the orchestrator. Before the run, the orchestrator makes the two probe calls (`search_workflows` with a small limit, `list_credentials`) and runs `agentfactory n8n probe --instance <label>` so the `n8n` and `credentials` items are fresh (`orchestrator/PROTOCOL.md` §3).

1. Before the job exists: `agentfactory preflight --type <type> [--agent <slug>]` — the report decides whether a job may be created.
2. Right after `agentfactory job create`: `agentfactory preflight --type <type> [--agent <slug>] --job <job-id>` — writes the stage artifact. Then `agentfactory job advance <job-id>`.

A flow that lists `agent` in its `requires` needs `--agent`.

## Inputs

- The flow's `requires` and `requires_if_customer_facing` in `flows/flows.json`, and `bootstrap` when set (`new-client`, `adopt`).
- The client folder: `project.json`, `context/*.md` (frontmatter and required headings), `rules/`, `decisions/`.
- The workspace's `agentfactory.json`: the bound instance, when it was probed, its credential types, the backup mode.
- The agent folder, when the job has an agent: `agent.json`, `design.md`, scenarios, `test_door`, `go-live.md`, `debt.json`.

## Artifact

`preflight.json` in the job folder, written by the script: `ready`, `initialized`, `items` (each key with `required`, `status`, `path`, `problems`), `blocking`, `warnings`, `harness`, `questions`, `summary`. The orchestrator reads it and never edits it.

## Exit condition

`preflight.json` exists in the job folder and says `ready: true`.

Bootstrap flows run preflight in discovery mode: it never blocks, it reports what exists, and the interview happens inside the flow.

## Failure handling

- **`initialized: false`** (no `agentfactory.json` above the folder). No job can exist yet. Offer `agentfactory workspace init`, then `agentfactory client init --name "<name>"`, or the `new-client` flow for a client that is not onboarded.
- **`ready: false`.** Stop before creating the job (or, if the job exists, leave it at preflight). Tell the owner each `blocking` item and its `problems` in plain words, then fix it, and run preflight again until it is ready:
  - brief items (`business`, `audience`, `operations`, `systems`, `voice`, `status`) `missing` or `partial` → the business interview (`orchestrator/PROTOCOL.md` §4);
  - `rules` `missing` or `partial` → write or repair the rule files with the owner, then `agentfactory rules index` and `agentfactory rules check`;
  - `n8n` `missing` or `stale` → the connector check and the probe calls;
  - `credentials` `partial` → the owner creates the named credential types in n8n; then probe again;
  - `agent` `partial`, `scenarios` or `test-door` `missing` → the job the agent needs first (`adopt` for an agent built outside the factory, a change job that adds the test door, `specify` work for scenarios); tell the owner which;
  - `channel` `partial` → walk the owner through the unchecked items of `go-live.md`, one at a time.
- **`questions`** (draft or stale documents that are not blocking): ask them briefly; the owner may answer now or defer.
- **`warnings`** (no backup, captures past retention): tell the owner once; they never block.
- **Exit 1**: show it to the owner and stop; never work around the script.
