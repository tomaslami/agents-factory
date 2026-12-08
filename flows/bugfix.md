# Flow: bugfix

Family: fix · Changes n8n: yes · Minimum weight: fast · Requires: business, n8n, agent · Gate: by-risk (rule `failing-scenario-first`) · Human approval: policy

The common procedure is in `orchestrator/PROTOCOL.md`. This file covers only what is specific to fixing a wrong reply or action.

## When to use

A person reports that the agent did something it should not have, or failed to do something it should: it quoted a price it must not quote, ignored a request for a person, answered in the wrong language, created a booking twice, sent the wrong template. There is an expected behavior to compare with, and the agent does not meet it.

## When another flow fits better

- The report is a failure seen in n8n executions or an alert, with no person describing a wrong reply: `incident`.
- The agent does what was built, and the owner wants it different: `enhancement`.
- The agent does what the rule says, and the rule itself is wrong: `business-rule`.
- The fix needs a data repair or schema change: `data-migration`.
- The owner wants to look for problems, not fix a known one: `review`.
- A fix is wanted because the newest release is bad and it must be undone now: `rollback`.

## What makes this flow different

- **There is no spec. A scenario comes first.** The report becomes a scenario that fails on the current version for the reported reason. The fix makes it pass, and it stays as the regression guard.
- **"Expected" must be anchored.** The expected behavior comes from the client's rules, the agent's `design.md` or the owner, never from what the agent currently does. If nobody can say what is right, it is not yet a bug: ask.
- **Root cause, not symptom.** The smallest change that removes the cause. No cleanup and no neighbouring improvements; those are separate jobs.
- **The baseline run proves the bug exists.** Before the build, the `tester` runs the new scenario once on the current version (`exam next --phase baseline --scenario <id>`, `exam record`). A baseline run never counts toward the verdict; it only proves the scenario catches the bug.
- **Settings on a live agent** change only after a person approved that specific change (`job approve --scope settings`).
- Context pack: the rules and `design.md` sections for the area, the conversation or execution the report came from (identifiers masked), and the scenarios already around it.

## Who runs what

| Stage | Runs |
|---|---|
| preflight | script |
| understand | `analyst`, which also writes the reproducing scenario (see below) |
| explore (standard, full) | `explorer` |
| build | `builder` |
| verify | `tester`, `judge`, then the script |
| review (standard, full) | `workflow-reviewer`, plus lenses as computed below |
| deliver, learn | script and orchestrator |

## Required context

`business`, `n8n` and `agent`. A customer-facing agent does not add requirements here: the flow does not need the full voice and audience documents to remove a defect.

## Stages

### Fast

`preflight → understand → build → verify → deliver → learn`

- **understand** — `understanding.md` has the reproduction (what the customer said or sent, what the agent did, which execution if known), the expected behavior and where "expected" comes from, the suspected area with evidence, severity (who is affected, how often) and an honest size and risk estimate. The `analyst` also writes the reproducing scenario as an `active` scenario file the owner confirms in plain words ("when X, the agent should Y"). The orchestrator then has the baseline run done. If the baseline passes, the bug does not reproduce: the stage ends in `needs-info`. If the agent has no test door and the scenario is a behavior one, the baseline cannot run: the gate will record `baseline-not-runnable`, the job gets marked as untested behavior, and the risk becomes red, which the owner is told before going on.
- **build** — The `builder` fixes the cause with the smallest change, records in `build.md` what the cause was and what changed, and keeps declarations and prompt files true.
- **learn** — The lesson goes to `learnings.md` when the cause points to a missing rule or a weak area of scenarios, and `design.md` is corrected if it described the buggy behavior as intended.

### Standard

`preflight → understand → explore → build → verify → review → deliver → learn`

- **understand** — As in fast, except that the baseline run waits for the end of explore, the last stage before build (`orchestrator/PROTOCOL.md` §9.3). It also says whether the bug can leak another customer's data or commit the business to something, since that decides the risk.
- **explore** — `impact.md` lists every place with the same pattern that may fail the same way (reported, not fixed here), the nodes involved, and which scenarios cover the area and why they missed this.
- **build** — As in fast. Other instances found are listed in `build.md` for the queue, not fixed in this job.
- **review** — Lenses as computed below. Reviewers confirm the fix addresses the cause and not the symptom.
- **learn** — `learnings.md` adds the other instances; the orchestrator queues them with `agentfactory queue add "…" --type bugfix`.

### Full

`preflight → understand → explore → build → verify → review → deliver → learn`

The same stages as standard. The script picks full on red risk or more than 25 changed nodes. The orchestrator uses the stronger model for the `builder`.

## Gate

Mode `by-risk` with the rule `failing-scenario-first`: the job added or changed at least one scenario before the exam plan was frozen, and that scenario's baseline run failed. A light exam is enough when the agent is `live` and the risk is green or yellow; otherwise a full one.

## Reviews

`workflow` always; `prompt` when a prompt or tool file changed; `security` when the risk is red; `conversation` when the agent is customer facing, the risk is yellow or red and a test door exists. No extras. The fast plan has no review stage; if the gate upgrades the weight, `review` is inserted.

## Approval

`policy`: published without a person only when the gate passes and the risk is in the client's `publish.auto_publish_risks`; with the default empty list the owner approves each fix.

## Deliverables

- The fix and its regression scenario, published.
- A release and its snapshot, `delivery.md`, `learnings.md`; queue entries for other instances.

## Specific exits

- Not reproducible with what was given: `needs-info`, naming exactly what is missing (the message, the time, the execution). Never ship a blind fix.
- No one can say what the correct behavior is: `needs-info`, or reroute to `business-rule` or `decision`.
- The fix needs a behavior change the owner would notice: say so and continue as `enhancement`.
- The cause lies in the data, not the workflow: stop, show the owner, propose `data-migration`.
- Attempts exhausted: `blocked` with the last failing reasons.
