# Stage: verify

`agentfactory <command>` below is the CLI call defined in `orchestrator/PROTOCOL.md` §1.

## Purpose

Decide, by script, whether the draft is acceptable: examine it with the agent's scenarios exactly as the CLI dictates, have a clean-context judge answer the questions a script cannot, then let the gate check what changed, who changed it, the structure, the risk and the exam, and issue a verdict. No role agent decides whether a check passes, what the risk is, or whether publishing is allowed.

## Who runs it

The orchestrator drives it; the roles and the script depend on the flow's gate mode (`flows/flows.json` → `gate.mode`):

| Mode | Flows | Who |
|---|---|---|
| `full` | `new-agent`, `refactor`, `data-migration`, `upgrade`, `go-live` | `tester`, `judge`, then `agentfactory gate` — always a full exam |
| `by-risk` | `capability`, `enhancement`, `business-rule`, `voice`, `bugfix`, `incident` | `tester`, `judge`, then the gate — a light exam is enough when the agent is `live` and the risk is green or yellow |
| `restore` | `rollback` | the gate only, no exam |
| `audit` | `adopt`, `review` | the gate only, no exam; findings never fail it |

Flows with mode `none` (`new-client`, `decision`) have no verify stage. In a plan with no build stage (`go-live`, `review`), entering verify makes a job that changes n8n hold the agent's draft.

## Inputs

- The draft exports: `agentfactory export take --job <id> --as draft`, built from the captures of the builder's final full fetch (or the explorer's fetch duty in plans without build).
- The baseline (the agent's last release snapshot), the file baseline taken at job creation, `project.json`, `risk-map.json`, `debt.json`, the flow's gate rules.
- The scenarios, frozen by `exam plan`; the evidence recorded by `exam record`; `judgments.jsonl`.

## Artifact

`gate.json` in the job folder, written by `agentfactory gate <id>`: `pass`, `mode`, `risk`, `weight_required`, `versions`, `can_auto_publish`, `reviews_required`, `reasons`, `warnings`, `rules`, `structure`, `changes`, `counts`, `exam`. Along the way the CLI writes `exam-plan.json`, `raw/evidence/`, `raw/transcripts/`. The orchestrator reads them and never edits them.

## Running it

1. `agentfactory export take --job <id> --as draft`. Exit 2 names the missing call: dispatch the explorer's fetch duty and retry.
2. **`full` and `by-risk`: the exam** (`orchestrator/PROTOCOL.md` §9.2) — `exam plan` (the freeze), the tester's run, `exam transcripts`, the judge, `exam judge`, `manual` scenarios with the owner.
3. **`audit`:** the gate runs the structure check on the published version of a published workflow, so make sure the explorer's fetch duty for this job included it (the live export exists). There is nothing else to prepare.
4. **Fresh reads.** Right before the gate, read every non-utility workflow with `get_workflow_details` at `detailLevel: "execution"` (a light read the orchestrator may make): the gate requires a capture at most 15 minutes old that confirms each export's version.
5. `agentfactory gate <id>`.
6. In the `review` flow, after the gate: `agentfactory debt sync --job <id>`.

## Exit condition

`job.gate.pass` is true and no capture newer than the gate shows a different draft `versionId` for any workflow in `job.gate.versions`. Any edit after the gate — by anyone, in the editor included — means running the exam and the gate again.

## After a passing gate

1. `agentfactory job show <id>`: the gate may have upgraded the weight and inserted later stages. Walk the plan as it is now.
2. Read `warnings`: an uncalibrated judge question, imported evidence, untested behavior, a changed `sub` workflow (whose new draft the exam may not have exercised, and which rules out publishing without a person). Each goes into `delivery.md` and to the owner.
3. Next stage review: `stages/review.md`. Next stage deliver: `stages/deliver.md` before advancing.
4. `agentfactory job advance <id>`.

## Failure handling

Every `--reason`, `--note`, title and `queue add` line below is an English placeholder: the owner reads the real text on the board, so write it as `orchestrator/PROTOCOL.md` §5 (*What the owner reads*) says.

- **`pass: false`** in a plan with a build stage → `agentfactory job back <id> --to build --reason "<every entry of reasons, verbatim>"`, then dispatch the builder with the attempt line (`orchestrator/PROTOCOL.md` §8). Paraphrase loses detail: pass the reasons as written.
- **`pass: false` in `go-live`** (no build stage) → `agentfactory job set-status <id> blocked --reason "<reasons>"`, and open a fix job for the agent (`bugfix` or `enhancement`) whose request quotes the reasons. A blocked job still holds the draft: cancel the `go-live` job before the fix job enters build. The fix job's own delivery publishes or holds the agent (first publication); `go-live` runs again only if it is held again.
- **`pass: false` in an audit** (it can fail only for something other than findings: a stale export, a changed `project.json`, workflow changes during the job) → fix the cause, repeat from step 1.
- **`exam plan` refuses a scenario with an unresolved reference** (a tool, node or fixture the build did not create or declare) → `agentfactory job back <id> --to build --reason "<what it said>"`; the builder resolves it in the agent, never by changing the scenario.
- **Attempts exhausted** → `back` sets the job `blocked`; tell the owner what each attempt failed on and what decision a person must make.
- **Exam void** (a workflow changed while it was examined) → ask the owner whether they edited the workflow in n8n. Then fetch again, `export take --as draft`, plan and run the exam again; if the edit is unwanted, the builder restores the draft first.
- **Budget exhausted** → the gate fails on it. If the agent itself spends too much, loop back to build; if the budget in `project.json` is wrong, that is a policy change the owner makes outside this job (changing `project.json` during a job fails the gate): block this job and say so.
- **Exam or gate lock busy** (another exam or gate on this workspace) → nothing failed: run it again a little later.
- **Exit 1** → show it to the owner and stop. Never work around the gate.
