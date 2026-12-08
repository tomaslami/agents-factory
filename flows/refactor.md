# Flow: refactor

Family: maintain · Changes n8n: yes · Minimum weight: standard · Requires: n8n, agent, scenarios · Gate: full (rule `scenarios-must-not-change`) · Human approval: policy

The common procedure is in `orchestrator/PROTOCOL.md`. This file covers only what is specific to restructuring without changing behavior.

## When to use

The agent works, and the workflow is hard to read or to change: nodes in a tangle, generic names ("Edit Fields1"), no notes, a path that runs right to left, disabled nodes left behind, one huge workflow that should be a main workflow and a sub-workflow, the same logic copied in three places.

## When another flow fits better

- Any behavior should change, even slightly: `enhancement`.
- Something is wrong and the restructure is only a way to fix it: `bugfix`.
- The agent has no scenarios: this flow requires them, because they are the proof that nothing changed. Write the missing scenarios first (an `enhancement` job that only adds scenarios).
- The owner wants a list of problems with no changes: `review`.

## What makes this flow different

- **Behavior must not change, and the proof is the exam.** The gate rule `scenarios-must-not-change` fails the job if any scenario file or fixture was added, changed or removed. The unchanged scenarios must all pass in a full exam.
- **The prompt does not change.** A change to a prompt or tool description alters behavior. If the diff contains one, the reviewers treat it as a finding and the owner is asked whether this is really a refactor.
- **Full exam always.** The gate mode is `full`, whatever the risk.
- **Canvas order is a goal.** The conventions the structure check and the `workflow-reviewer` enforce (descriptive names, an overview note, a note or group per section, left to right, no disabled nodes) are what a refactor typically achieves. Renamed and moved nodes are green; added or removed nodes and connections are yellow.
- **Debt shrinks.** `deliver record` removes the debt entries whose rule now passes. A refactor is the natural place to pay it.
- **Splitting a workflow is delicate.** Which version of a sub-workflow runs when its parent is executed manually (the draft or the published one) is not yet known; the factory therefore never publishes a job that changes a `sub` workflow without a person, and the gate says why in `warnings`.

## Who runs what

| Stage | Runs |
|---|---|
| preflight | script |
| understand | `analyst` |
| explore | `explorer` |
| build | `builder` |
| verify | `tester`, `judge`, then the script |
| review | `workflow-reviewer`, plus lenses as computed below |
| deliver, learn | script and orchestrator |

## Required context

`n8n`, `agent` and `scenarios` (at least one `active` scenario). The brief is not required: nothing about the business changes.

## Stages

### Standard and full

`preflight → understand → explore → build → verify → review → deliver → learn`

The plan is the same at both weights. The script picks full when the change is red or exceeds 25 nodes; the orchestrator then uses the stronger model for the `builder`.

- **understand** — `understanding.md` states what the owner finds hard, the goal in terms of structure (not behavior), what must not change, and an estimate. It confirms that the agent's scenarios cover the paths the refactor will touch, and says plainly where they do not: an uncovered path is not safe to move.
- **explore** — `impact.md`: the outline of every workflow, the problems the structure check already reports (warnings and known debt), the dependencies between workflows, and the proposed order of moves.
- **build** — The `builder` reorders, renames, groups, annotates and splits; it keeps behavior identical, keeps every declaration in `agent.json` true (renamed nodes must be renamed there too), keeps prompt files equal to the canvas, and records in `build.md` every move and why. It never edits a scenario.
- **review** — Lenses as computed below. Reviewers verify that the change really is behavior-neutral: the same connections in effect, the same parameters, nothing dropped.
- **learn** — `design.md` is rewritten to match the new structure; the brief is untouched.

## Gate

Mode `full` with the rule `scenarios-must-not-change`. A full exam of every active scenario is required, plus the structure check.

## Reviews

`workflow` always; `prompt` when a prompt or tool file changed (it should not have); `security` when the risk is red; `conversation` when the agent is customer facing, the risk is yellow or red and a test door exists. No extras.

## Approval

`policy`: published without a person only when the gate passes and the risk is in the client's `publish.auto_publish_risks`, no `sub` workflow changed and nothing was skipped. With the default empty list the owner approves.

## Deliverables

- The restructured workflows, published.
- An updated `design.md`; a release and its snapshot; `delivery.md`; `learnings.md`.

## Specific exits

- A scenario fails after the restructure: that is a behavior change. Back to `build`; the scenario is never edited to make it pass.
- The refactor needs a behavior change to be worth doing: stop and say so; `enhancement` first, or both as separate jobs.
- Existing scenarios do not cover the path to be moved: `needs-info`; the owner chooses between adding scenarios first and leaving that path alone.
- The request is too large for one job: `job split`, one workflow or one area at a time.
