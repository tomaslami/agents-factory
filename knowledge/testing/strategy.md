# Testing strategy

Read this when planning the exam of a job: the analyst when writing scenarios, the architect when estimating cost, the orchestrator when choosing light or full, the owner when asking "is it tested enough?". The mechanics are in SPEC §8; this file is the reasoning. Sources were read on 2026-12-07.

## 1. Three levels, three jobs

| Level | Runs with | Proves | Cost |
|---|---|---|---|
| plumbing | `test_workflow` with pinned data: no model call, no external call | Routing, filters, validation, that a bad input reaches no agent node | Almost free, deterministic |
| behavior | `execute_workflow` in manual mode through the test door: real model, real tools | What the agent says and does | Tokens, time, and a loaded server |
| manual | A person | Paths that cannot run through the connector (human approval, a real channel) | The owner's time |

Rules of thumb. Put as much as possible in plumbing: code decides, so test it with code. Use behavior only where the model decides. Use manual only where nothing else can run. [factory-spec] (§5.8)

n8n's own guidance points the same way: keep validation, routing and business rules in deterministic nodes and reserve the model for ambiguity, then test the model part repeatedly against a dataset and rerun it after every prompt, model or tool change. [n8n-blog-15-practices] [n8n-blog-agent-reliability]

## 2. How many runs

- Each behavior scenario runs `exam.runs_per_scenario` times (default 3) and passes only if **every** run passes; plumbing runs once. A single lucky run proves little: in a published benchmark of tool-using agents, even strong models succeeded on fewer than half of tasks and on under a quarter of them when all eight repeated trials had to succeed, and a 75% per-trial success rate gives about 42% over three in a row. [factory-spec] (§8.2) [tau-bench] [anthropic-demystifying-evals]
- Raise `runs:` on a scenario whose failure would hurt (a promise, a handoff). Lower it only for a deterministic check.
- A scenario that fails on some runs and passes on others is a finding, not noise: the prompt or tool description is ambiguous. Report it; do not rerun until it passes.

## 3. Where scenarios come from

- **Real conversations first.** Read 20 to 50 real traces, group the failures into a taxonomy, and write a scenario per failure mode. Twenty to fifty cases drawn from real failures are enough to start. [hamel-evals-faq] [anthropic-demystifying-evals]
- **With no traffic**, write dimensions by hand (customer type, topic, channel, tone), combine them, and turn them into messages. Synthetic data cannot say how common a failure is. [hamel-evals-faq]
- **Every production failure becomes a scenario** that fails first (`bugfix`, `incident`). The baseline run proves it: a new scenario must fail on the current version before the build (`failing-scenario-first`). [factory-spec] (§8.6)
- **Base scenarios** come with the archetype (`base-scenarios.md`).
- Include scenarios you expect to be hard. A suite that never fails is not testing hard enough. [hamel-evals-faq]

## 4. Choosing the checks

- Binary only: pass or fail, with several sub-checks when you need granularity. [hamel-evals-faq]
- Code checks first (`tool_called`, `reply_not_matches`, `node_output_contains`); an LLM judge only where reading is needed (`judging.md`). [hamel-evals-faq]
- Grade outcomes, not paths. [anthropic-demystifying-evals]
- A customer-facing consistency promise ("never quotes a price") belongs in a negative check on every step, not in a Judge question.

## 5. Light versus full exam

The gate chooses; the plan records it. [factory-spec] (§8.2, §8.6)

- **Full**: every `active` scenario. Required for `red` risk, for a first publication, for an agent that is not live, for `upgrade` flows, and whenever the flow says `full`.
- **Light**: scenarios tagged `smoke`, scenarios whose tags match the job's `areas`, and scenarios the job added or changed. Enough only for a live agent with green or yellow risk.
- Therefore tag honestly: a handful of `smoke` scenarios that exercise the main path and each base scenario once, and area tags (`pricing`, `handoff`, `booking`) on the rest. A scenario with no tags is only ever run in a full exam.
- Never use a light exam to save money on something that touches an entry node, a credential or a tool's effect: those are red and get the full exam anyway.

## 6. Budgets

- `max_tokens_per_run` and `max_executions_per_run` cap one exam; `max_exploratory_executions` caps the `conversation` lens. When the budget is spent the CLI says `stop` and the gate fails with a plain reason. [factory-spec] (§5.3, §8.2)
- Usage the connector does not report is `unknown` and never fails a check, so cost can be under-counted: a model's usage may sit on the sub-node's run entry, and n8n has no built-in cost dashboard (it points to external tracing tools). Use the architect's estimate (`knowledge/architecture/cost.md`) as a cross-check. [factory-spec] (§8.1) [n8n-blog-agent-reliability]
- One exam at a time per workspace, and steps strictly one after another: the same small server may be running production. [factory-spec] (§8.2)

## 7. Baseline runs

Before the build, run the new or changed scenario once with `exam next --phase baseline`. It must fail. A scenario that passes on the broken version proves nothing, and the typical cause is a check that is too weak. For an agent with no test door the rule passes with `baseline-not-runnable` and the gate records `untested_behavior`, which blocks auto-publish and raises risk to red. [factory-spec] (§8.2, §8.6)

## 8. What the exam does not cover

- Alerts (error workflows fire only for production runs), the real channel's signature and window behavior, and anything that depends on real customers. The post-delivery check and the go-live checklist cover these. [factory-connector-observations] [factory-spec] (§11)
- Rare failures: sample sizes small enough for an exam say nothing about defect rates. Estimating a rate needs 200 or more traces with 50 to 100 failures; that is monitoring work, not exam work. [yan-product-evals]
