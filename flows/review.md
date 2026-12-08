# Flow: review

Family: review · Changes n8n: no · Minimum weight: standard · Requires: business, rules, n8n, agent · Gate: audit (rule `no-workflow-changes`) · Human approval: none

The common procedure is in `orchestrator/PROTOCOL.md`. This file covers only what is specific to an audit.

## When to use

The owner wants an independent look at an agent that already runs: after adoption, before a busy season, after several jobs, or when something "feels off". The question is "is this right?", measured against the client's rules, the factory's practices and security. Nothing is changed; what the audit finds becomes work in the queue.

## When another flow fits better

- A known problem to fix: `bugfix` or `incident`.
- A change the owner wants made: the flow for that change.
- A choice between options: `decision`.
- The agent is not in the factory yet: `adopt` (which includes its own audit).

## What makes this flow different

- **It changes nothing.** The gate refuses any draft-changing or settings-changing call during the job (`no-workflow-changes`). Its output is a report and queue entries.
- **The findings are the deliverable.** In an audit flow a reviewer writes `Verdict: changes` when it recorded at least one finding and `Verdict: pass` when it covered the whole scope and found none; a reviewer that could not cover the scope replies `BLOCKED` instead of a verdict. Either verdict lets the job move on.
- **It reads the published version.** The structure check runs on the live export of every published workflow (the draft when unpublished): what is in production.
- **Debt is updated here.** After the gate, `agentfactory debt sync --job <id>` sets the agent's `debt.json` to the structure errors found in the published version.
- **Scope is explicit.** An audit of "everything" is not an audit. The scope and criteria are written down in `understanding.md` and agreed with the owner.

## Who runs what

| Stage | Runs |
|---|---|
| preflight | script |
| understand | `analyst` |
| explore | `explorer`: fetch duty, outlines, recent executions |
| verify | script only (`agentfactory gate`): no role agent runs in `audit` mode |
| review | `workflow-reviewer`, `prompt-reviewer`, `security-reviewer` |
| learn | orchestrator |

## Required context

`business`, `rules`, `n8n` and `agent`.

## Stages

### Standard and full

`preflight → understand → explore → verify → review → learn`

The plan is the same at both weights. The script picks full when the audited scope is large or sensitive, and the orchestrator then uses the stronger model for the reviewers.

- **understand** — `understanding.md` states the scope (the whole agent or an area: prompts, tools, entry and verification, handoff, data, costs), the criteria (the client's rules by id, the agent's declared behavior, `knowledge/n8n/canvas-and-naming.md`, `knowledge/security/checklist.md`, `knowledge/testing/strategy.md`), and what is out of scope.
- **explore** — `impact.md` is the map of the audited area, read from the outlines of the live export: nodes, tools, entry points, scenarios and which rules they enforce, recent executions that show real patterns, and what could not be read.
- **verify** — `agentfactory gate` in `audit` mode: no exam, the structure check on the live export, no finding fails the gate. Then `agentfactory debt sync --job <id>`.
- **review** — One reviewer per lens, each writing `review-<lens>.md`: `workflow`, `prompt` and `security`. Findings are listed with the node or file, the severity, a concrete failure scenario and the flow that would fix it. The orchestrator then consolidates the lens reports into `review-report.md` from `templates/job/review-report.md`, adding no new findings, tells the owner in plain language what matters most, and queues each actionable finding with `agentfactory queue add "…" --type <flow>`.
- **learn** — The brief is corrected where the audit showed it to be wrong (for example an unenforced rule listed by `agentfactory rules check`, or a base scenario that is only a draft); `learnings.md` records what was confirmed and what stays unconfirmed; `checkpoint`.

## Gate

Mode `audit` with the rule `no-workflow-changes`: no exam, no diff, no risk classification (risk stays `unknown`); structure findings are the audit, never a failure.

## Reviews

`workflow` always, plus `prompt` and `security` as extra reviews. `conversation` is not run: an audit does not talk to the agent.

## Approval

None. No delivery stage exists: the result is `review-report.md`, and nothing is published.

## Deliverables

- `review-report.md`: scope, criteria, findings by severity, what was not checked.
- One `review-<lens>.md` per lens.
- Queue entries, one per actionable finding, each with its flow.
- An updated `debt.json` and `learnings.md`.

## Specific exits

- The agent is not published: the audit reads the draft and says so.
- The owner asks to fix findings right away: finish this job, then run the right flow for each queued finding. One job, one purpose.
- A secret or personal-data finding in a workflow: report the node and the kind, never the value; tell the owner it must be rotated or removed in n8n.
- A workflow the connector cannot open: list it under "not checked" and tell the owner it must be made available to MCP.
- The draft changed in n8n during the job: `no-workflow-changes` fails. Rerun the job.
