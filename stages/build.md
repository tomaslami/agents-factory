# Stage: build

`agentfactory <command>` below is the CLI call defined in `orchestrator/PROTOCOL.md` §1.

## Purpose

Change the agent: its workflows in the n8n **draft**, through the connector, and its files — prompts, declarations, design, schema — so that the decided design and the expected behaviors exist, with `agent.json` telling the truth about them. Nothing is published here: production changes only at delivery, on the exact version the gate approved.

## Who runs it

`builder` (`agentfactory:builder`), on `sonnet` by default and on `opus` when the risk is red (estimated, from the explorer's risk read, or from the gate) or the weight is `full`. It is the only role that may make draft-changing or settings-changing connector calls; the gate's attribution step fails the job if anyone else did.

Entering build makes the job **hold the draft** of its agent (in flows that change n8n): `agentfactory job advance` refuses with exit 2 while another job holds the draft of the same agent. Tell the owner which job holds it, and wait.

## Inputs

- `request.md`, `context-pack.md`, and every upstream artifact that exists: `understanding.md`, `decision.md`, `spec.md`, `impact.md`.
- On attempt 2 and later: `gate.json` and every `review-<lens>.md` with `Verdict: changes`.
- The agent folder, `raw/outline-<key>.md` and the start exports; `rollback.json` in `rollback`.
- Settings approval on a live agent, when the build needs it (`orchestrator/PROTOCOL.md` §10).

## Artifact

`build.md` in the job folder, from `${CLAUDE_PLUGIN_ROOT}/templates/job/build.md`: what was built, every `update_workflow` call by its `versionName`, agent files changed, settings changed (and the approval), how each expected behavior is satisfied, what the builder ran and what it said, what only the owner can do, deviations and disputed findings, and the attempt history from attempt 2.

Besides it: the draft in n8n, and the agent's files. The builder ends by fetching every workflow at `detailLevel: "full"`, so that `agentfactory export take --as draft` works.

Flow notes: in `adopt` the builder writes the agent folder only (declarations, `design.md`, prompts through `prompts sync`) and makes no draft-changing call; in `rollback` it runs `rollback files` and restores the draft to the snapshot of the release in `rollback.json`, which the orchestrator wrote with `agentfactory rollback plan --job <id> [--release <n>]` at the end of understand, after the owner confirmed the release; in `data-migration` it writes `data/migrations/<NNN>-<slug>.sql` and `<NNN>-<slug>.down.sql` and, when needed, a `utility` workflow that applies them, which the owner runs in n8n — no role agent executes it.

## Exit condition

`build.md` exists in the job folder and is not empty.

## Failure handling

Every `--reason`, `--note`, title and `queue add` line below is an English placeholder: the owner reads the real text on the board, so write it as `orchestrator/PROTOCOL.md` §5 (*What the owner reads*) says.

- **`NEEDS-INFO Settings change needs approval: …`** → `agentfactory job set-status <id> waiting-human --kind settings --reason "<the change in one line>"`; describe the change and its effect to the owner in plain language; only if they approve, `agentfactory job approve <id> --by "<name>" --scope settings` and record the approved change in the context pack; in either case `agentfactory job resume <id>` and dispatch the builder again, which makes the change only if it was approved (`orchestrator/PROTOCOL.md` §10).
- **Other `NEEDS-INFO`** → `agentfactory job set-status <id> needs-info --kind question --reason "<question>"`, ask, record, `agentfactory job resume <id>`, dispatch again.
- **`BLOCKED` because the guard denied a call** → do not ask the builder to find another way. Read the reason: it is either a protocol mistake (the builder tried something outside its class) or a missing approval. Fix the cause, then dispatch again.
- **`BLOCKED` for anything else** (a credential the owner must create, a node the instance does not have) → tell the owner exactly what is needed; `agentfactory job set-status <id> blocked --reason "<reason>"` or `waiting-human --kind owner-step` while they do it.
- **The draft fetch is missing** (`export take --as draft` exits 2 in verify) → dispatch the explorer's fetch duty, then retry.
- **The job is cancelled or blocked after settings changed** → tell the owner exactly which settings stay changed in n8n (§9.4 of the spec: settings are not undone by abandoning a job).
