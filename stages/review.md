# Stage: review

`agentfactory <command>` below is the CLI call defined in `orchestrator/PROTOCOL.md` §1.

## Purpose

Have the change judged by reviewers who did not build it, each through one lens, with clean context. The gate proves what scripts can prove; review catches what they cannot — a branch that does the wrong thing, a declaration that lies, an invented fact in a prompt, a tool a customer can abuse, a conversation that goes wrong. Reviewers report only high-confidence findings with a concrete failure scenario, so a `changes` verdict is worth an attempt. In an audit flow the findings are the deliverable.

## Who runs it

One reviewer per lens, mapped in `flows/flows.json` → `reviews.lenses`:

| Lens | Role agent | File |
|---|---|---|
| `workflow` | `agentfactory:workflow-reviewer` | `review-workflow.md` |
| `prompt` | `agentfactory:prompt-reviewer` | `review-prompt.md` |
| `security` | `agentfactory:security-reviewer` | `review-security.md` |
| `conversation` | `agentfactory:conversation-qa` | `review-conversation.md` |

**The required lenses are exactly `gate.json` → `reviews_required`**: the gate computed them from `reviews.always`, `if_prompt_changed`, `if_risk_red`, `if_customer_facing` and the flow's `extra_reviews`, and dropped `conversation` when the agent has no test door. Do not add or drop lenses by judgment. In a plan with no review stage (the `fast` plans, `rollback`) no lens runs.

## Inputs

- `request.md`, `context-pack.md`, and what exists of `understanding.md`, `decision.md`, `spec.md`, `impact.md`, `build.md`, `gate.json`.
- `raw/outline-<key>.md` rendered from the version under review: before dispatching, `agentfactory export outline --job <id> --as draft`; in an audit, `--as live` for a published workflow and `--as draft` otherwise. Reviewers open `raw/export-<key>-<as>.json` for detail.
- The agent folder and the client's rules, voice and audience.
- For `conversation`: the test door, through the connector, and the exploration budget `max_exploratory_executions`.

Dispatch every required lens at once, in one message: they are independent. Add `Lens: <lens>` to each dispatch; in an audit, `Audit scope: impact.md` (`orchestrator/PROTOCOL.md` §8).

## Artifact

`review-<lens>.md` per lens in the job folder, from `${CLAUDE_PLUGIN_ROOT}/templates/job/review.md`. The first non-empty line is `Verdict: pass` or `Verdict: changes`. After each `DONE`, record it: `agentfactory job review <id> --lens <lens>`.

In an audit flow (`adopt`, `review`) the orchestrator also writes `review-report.md` from `${CLAUDE_PLUGIN_ROOT}/templates/job/review-report.md`: scope and method, the structure findings from `gate.json` (new and known debt), every lens's findings consolidated and de-duplicated, most severe first, each with its lens and node or file, rule coverage (active rules without scenarios, from `agentfactory rules check`), the proposed queue entries, what was not reviewed, questions for the owner.

## Exit condition

Every lens in `gate.reviews_required` has verdict `pass` for the current attempt. In an audit flow a recorded verdict of either kind is enough.

`agentfactory job back` clears the recorded reviews, so after any loop back to build every required lens runs again on the new draft.

## Failure handling

Every `--reason`, `--note`, title and `queue add` line below is an English placeholder: the owner reads the real text on the board, so write it as `orchestrator/PROTOCOL.md` §5 (*What the owner reads*) says.

- **Any `Verdict: changes`** (not an audit) → wait for every lens of the round, then `agentfactory job back <id> --to build --reason "<lens>: <finding titles>; …"`, and dispatch the builder naming every review file with `changes`. After the next passing gate, run the required lenses again.
- **Follow-ups** (pre-existing problems outside the change) never block. Queue each: `agentfactory queue add "<one line> (from <job id>)" --type <type>`.
- **A reviewer could not review** (`BLOCKED`, or `changes` explained by missing access — a test door that does not answer, a missing outline) → do not record a verdict that reflects missing access rather than the agent. Fix the cause, or `agentfactory job set-status <id> blocked --reason "<reason>"`, then dispatch that lens again.
- **Audit findings** → no loop back. Write `review-report.md`, show the owner the summary, and queue each proposed entry with `agentfactory queue add "<one line> (from <job id>)" --type <bugfix|enhancement|business-rule|refactor|capability>`. In `adopt`, the first entry for a customer-facing agent is the job that adds its test door.
- **Attempts exhausted** → `back` sets the job `blocked`; tell the owner what each attempt failed on.
- **Next stage is deliver** → once every lens passes, go through `stages/deliver.md` before advancing.
