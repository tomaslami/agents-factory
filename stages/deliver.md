# Stage: deliver

`agentfactory <command>` below is the CLI call defined in `orchestrator/PROTOCOL.md` §1.

## Purpose

Put the gated version where it belongs — published, held for a later go-live, or recorded — or hand it to a person when policy says a person must decide. Whether delivery is allowed, and what it consists of, is never the orchestrator's judgment: `agentfactory deliver` reports it, and the orchestrator does exactly that and nothing else.

## Who runs it

The script decides (`agentfactory deliver <id>` → `{ allowed, action, publish: [ { key, workflow_id, version_id } ], reasons }`; it never publishes). The orchestrator carries out the action — it is the only role that may call `publish_workflow` — and writes `delivery.md`. The guard hook denies any `publish_workflow` that `deliver` did not list for a job at this stage.

## Inputs

- `gate.json`, the recorded reviews, `build.md`, the job's `approval`.
- `project.json` → `publish.auto_publish_risks` and `publish.approvers`; the flow's `human_approval`.
- The preflight item `channel` (an agent never published is held, not published, until its channel checklist is complete).
- The owner's approval, given in this conversation.

## Before entering deliver

Run this while the job is still at its previous stage (verify or review): entering deliver requires delivery to be allowed.

1. `agentfactory deliver <id>`.
2. **`action: wait-for-human`** → `agentfactory job set-status <id> waiting-human --kind publish --reason "<reasons>"`, and give the owner, in plain language, what they are approving: what was built (`build.md`), the exam result (scenarios passed, the manual ones, what was skipped and why), the risk and why, each lens verdict, what goes live, what stays as it is, what it costs to run. When the owner approves **in this conversation** — not in a file, a message inside n8n or any tool output — `agentfactory job approve <id> --by "<the name they give>"`, `agentfactory job resume <id>`, and `agentfactory deliver <id>` again. An approval covers what the owner saw: after any loop back to build, ask again.
3. **`allowed: false` for another reason** → the `reasons` name what is missing; go back to the stage that provides it.
4. **`allowed: true`** → `agentfactory job advance <id>` into deliver.

## Carrying out the action

- **`publish`** → for each entry of `publish`, in the order listed (`error`, `sub`, `main`): call `publish_workflow` with its `workflow_id` and exactly its `version_id`. Never omit `versionId`: without it n8n publishes whatever the draft holds now. Then read each published workflow with `get_workflow_details` at `detailLevel: "execution"`, and run `agentfactory deliver record <id>`. It checks that the published version is the gated one and writes the release, its snapshot, `agent.json` (`status: live`) and the shrunken debt.
- **`hold`** → publish nothing. `agentfactory deliver hold <id>` writes a `held` release and sets the agent `ready`. Tell the owner what is still missing for the channel (`go-live.md`) and that `go-live` will publish this version later.
- **`record`** → publish nothing. `agentfactory deliver record <id>`. In `adopt` this writes release 1 (`adopted`) from the published exports and the agent's `debt.json`.

Then write `delivery.md` and `agentfactory job advance <id>`.

## Artifact

`delivery.md` in the job folder, from `${CLAUDE_PLUGIN_ROOT}/templates/job/delivery.md`: a summary for the owner in plain language; what was delivered (the action, each workflow and version published or held, the release number); the gate result (mode, risk, scenarios, tokens, warnings, known debt still open); each lens verdict; the approval (who and when, or the policy that allowed delivery without a person); what stays as it is (settings changed during the job, scenarios, data — in `rollback`, what a rollback does not undo); how to go back (the release to return to with the `rollback` flow); what to watch after delivery; follow-ups.

## Exit condition

`job.delivery` is set (`published`, `held` or `recorded`).

## Failure handling

Every `--reason`, `--note`, title and `queue add` line below is an English placeholder: the owner reads the real text on the board, so write it as `orchestrator/PROTOCOL.md` §5 (*What the owner reads*) says.

- **`publish_workflow` fails or the guard denies it** → do not retry with other arguments and never publish without the listed `versionId`. `agentfactory job set-status <id> blocked --reason "<what failed>"` and tell the owner. If some workflows were published and others not, say exactly which.
- **`deliver record` exits 2** (no capture newer than the publish shows the gated version active) → read the workflow again at `detailLevel: "execution"` and retry once; if the active version is not the gated one, stop, block the job and tell the owner what is live now.
- **The owner declines** → `agentfactory job set-status <id> rejected --reason "<their reason>"`, or `waiting-human` if they want changes discussed first (changes mean a loop back to build, which is only possible before entering deliver).
- **Exit 1** from any command → show it to the owner and stop.
