# Flow: business-rule

Family: build · Changes n8n: yes · Minimum weight: standard · Requires: business, rules, n8n, agent · Gate: by-risk (rules `failing-scenario-first`, `rule-registered`) · Human approval: policy

The common procedure is in `orchestrator/PROTOCOL.md`. This file covers only what is specific to adding, changing or retiring a rule.

## When to use

The owner wants the agent to follow, change or stop following a rule the business depends on. The test is that the sentence can start with "always" or "never": a customer who asks for a person gets one; prices are never quoted outside the catalog; bookings are not confirmed without a deposit; a refund above a limit needs a person.

## When another flow fits better

- The change is one behavior of one agent with no wider policy: `enhancement`.
- The agent violates a rule that is already registered: `bugfix`.
- Several rules seem to contradict each other and the owner must choose: `decision`, then come back.
- The "rule" is about people and process outside the agent ("a manager signs off on refunds"): it belongs in the brief; use `/agentfactory:context`.
- The owner only wants to know which rules exist and whether they are enforced: `agentfactory rules check`, or read `rules/INDEX.md`.

## What makes this flow different

- **The rule is a first-class record.** It lives in `rules/BR-<NNN>-<slug>.md` with rule, rationale, examples and where it lives in the agent, and is linked to the scenarios that enforce it. A rule with no scenario is reported as unenforced.
- **The owner is the only source of a rule and of its rationale.** The factory finds where a rule lives and what it conflicts with; it never invents either.
- **Failing scenario first.** The examples become scenarios. Before the build, each new scenario runs once on the current version (a baseline run) and must fail, which proves it tests something. If it passes, the agent already complies and there is nothing to fix.
- **Conflict detection comes before building.** The request is compared with every active rule, decision and scenario in the area.
- **Enforcement lives in one place.** A rule that appears in the prompt, in a node condition and in a tool is three chances to disagree. The design says which one is the source and the others point at it. Prefer fixed logic in the workflow over a request in the prompt when the rule is a hard limit.

## Who runs what

| Stage | Runs |
|---|---|
| preflight | script |
| understand, specify | `analyst` |
| decide (full only) | `architect` |
| explore | `explorer` |
| build | `builder` |
| verify | `tester`, `judge`, then the script |
| review | `workflow-reviewer`, plus lenses as computed below |
| deliver, learn | script and orchestrator |

## Required context

`business`, `rules`, `n8n` and `agent`. The agent must have a `design.md` that says where its behavior lives.

## Stages

### Standard

`preflight → understand → specify → explore → build → verify → review → deliver → learn`

- **understand** — `understanding.md` says whether the request adds, changes or retires a rule, names the rules it touches by id, lists conflicts with active rules and decisions, and lists every place the rule is currently enforced or assumed in the agent (prompt sections, node conditions, tools, data constraints). Anything the owner has not said (the exact threshold, exceptions, since when) is an open question.
- **specify** — The `analyst` writes the rule file `rules/BR-<NNN>-<slug>.md` (from `rules/BR-000-template.md`, `status: proposed`, with `agents` and `scenarios` filled and `Where it lives` from `understanding.md`) and `spec.md`, which holds the rule in draft in the owner's words: Rule, Rationale, Examples (each one becomes a scenario, including the boundary and the exception) and the `area` and `status` (`proposed` or `active`; `deprecated` when retiring). It also says what happens to data created under the old rule. The analyst writes the scenarios as drafts; the owner confirms the rule together with the scenarios; the orchestrator then sets the scenarios `active`, the rule `status: active` (`deprecated` when retiring) and runs `agentfactory rules index`. Then the `tester` runs the baseline run of each new scenario (`exam next --phase baseline --scenario <id>`, `exam record`) and the orchestrator reports which ones failed, in plain words. For a retired rule the failing scenario is the new situation: "a customer may now do X".
- **explore** — `impact.md`: every place that must change to enforce the rule consistently, the scenarios that encode the old rule, and the one place where enforcement should live.
- **build** — The `builder` changes the draft to enforce the rule and keeps `agent.json` true; it never writes rule files. Retiring a rule (marked for retirement by the analyst, confirmed by the owner, then set `status: deprecated` by the orchestrator) retires its scenarios and enforcement together in the same job.
- **review** — Lenses as computed below. Reviewers check that every example is a scenario, that no path still enforces the old rule, and that the rule file matches the workflow.
- **learn** — `agentfactory rules index` and `agentfactory rules check`; the brief and `design.md` are updated; `checkpoint`.

### Full

`preflight → understand → decide → specify → explore → build → verify → review → deliver → learn`

The same as standard, plus `decide`, for a rule that crosses workflows, changes the data model or needs new infrastructure: the `architect` chooses where enforcement lives and why, and writes an ADR when the choice is durable. The orchestrator uses the stronger model for the `builder`.

## Gate

Mode `by-risk` with two rules:

- `failing-scenario-first`: the job added or changed at least one scenario before the exam plan was frozen, and that scenario's baseline run failed. When the agent has no test door at the start and the scenario is a behavior one, the rule passes with the detail `baseline-not-runnable` and the job is marked as having untested behavior, which rules out publishing without a person.
- `rule-registered`: the job added or changed a file under `rules/`.

The exam follows the by-risk rule: light on a live agent with green or yellow risk, full otherwise.

## Reviews

`workflow` always; `prompt` when a prompt or tool file changed (a rule usually changes one); `security` when the risk is red (permission and money rules usually are); `conversation` when the agent is customer facing, the risk is yellow or red and a test door exists.

## Approval

`policy`. Because a rule is the owner's own statement, the orchestrator shows the final rule text before delivery even when the policy would publish without a person.

## Deliverables

- The rule file, linked to its scenarios, and a regenerated `rules/INDEX.md`.
- The enforcement in the workflow, published (or held).
- `delivery.md`, `learnings.md`, a release and its snapshot.

## Specific exits

- The new rule contradicts an active rule or decision: stop and show both. The owner retires the old one (continue, with the old one deprecated in the same job), narrows the new one, or drops the request.
- The rule cannot be expressed as a scenario: it does not belong in this flow. Point the owner to the brief or to `decision`.
- The owner cannot state the threshold or the exceptions: `needs-info`; the rule stays unwritten.
- Every new scenario passes its baseline run: the agent already complies. Offer to register the rule and its scenarios through `enhancement`, which does not require a failing scenario; do not weaken a scenario to make one fail.
- Existing data violates the new rule: continue only if the owner says how to treat that data; propose `data-migration` for the repair.
