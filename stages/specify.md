# Stage: specify

`agentfactory <command>` below is the CLI call defined in `orchestrator/PROTOCOL.md` §1.

## Purpose

Write the exam before the build, in language the owner can read: the behaviors the agent must show, each as "when the customer asks X, the agent does Y", and the scenario files that will examine them. The owner confirms the scenarios (and any rule the job creates or changes) before anything is built. From the moment the orchestrator runs `exam plan` (in verify) the scenarios are frozen, so the builder cannot move the goalposts.

## Who runs it

`analyst` (`agentfactory:analyst`) writes. The orchestrator presents the scenarios and rules to the owner, sets the confirmed ones `active`, and, where a gate rule needs it, has the `tester` run baselines.

## Inputs

- `request.md`, `context-pack.md`, `understanding.md`, and `decision.md` when the plan has a decide stage.
- The agent's existing scenarios and `agent.json`; the archetype's base scenarios (copied as `status: draft` files by `agent init`); the client's rules in the area.

## Artifact

`spec.md` in the job folder, from `${CLAUDE_PLUGIN_ROOT}/templates/job/spec.md`: goal, current behavior when it changes, expected behaviors with the scenario that examines each, rules created, changed or retired, edge cases, out of scope, the areas (scenario tags) the job touches, open questions.

Besides it, in the agent folder, the new or changed scenario files `tests/SC-<NNN>-<slug>.md` (and synthetic fixtures), and the archetype's base drafts completed — all with `status: draft`; in the client folder, the rule files the job creates or changes, with `status: proposed`. A role agent never sets a scenario or a rule active.

## Exit condition

`spec.md` exists in the job folder and is not empty.

## Before advancing

1. **Check the files.** `agentfactory scenarios check --agent <slug>`, and `agentfactory rules check` when rules changed. Its `errors` (format, grammar, rule links, base coverage; exit 2) go back to the analyst. Its `unresolved` references — a tool or node name not yet declared in `agent.json`, a fixture that does not exist yet — are expected before build and are not a reason to stop: the builder must resolve them, because `exam plan` refuses a scenario that still has one.
2. **Areas.** `agentfactory job set <id> --areas <areas from spec.md>`.
3. **The owner confirms.** Present every new or changed scenario in plain language — "when the customer writes X, the agent does Y, and never Z" — and every rule written, in the client's language. In `new-agent` this is one of the fixed stops of `flows/new-agent.md`. Record the answer in the context pack. Changes go back to the analyst.
4. **Activate what was confirmed.** Set `status: active` in each scenario file the owner confirmed, and in each rule file the owner confirmed; then `agentfactory rules index` when rules changed. In `adopt` the owner may confirm rules and scenarios in the same way; scenarios that cannot run yet (the adopted agent has no test door) still become `active` only when confirmed, and the exam skips their behavior steps.
5. **Baselines** where the flow's gate rules include `failing-scenario-first` (`business-rule`): at the end of this stage, run each new or changed scenario once on the current version (`orchestrator/PROTOCOL.md` §9.3) and confirm it fails.

## Failure handling

- **A check or `Judge` question that cannot fail, or that asks for taste** → send it back to the analyst with the reason.
- **A baseline that passes** → the scenario does not capture the change: back to the analyst with that fact. If the agent had no test door at the start of the job and the scenario is a behavior one, no baseline can run: the gate rule passes with `baseline-not-runnable` and the behavior is untested; tell the owner.
- **The owner rejects scenarios or rules** → dispatch the analyst again with the owner's words; nothing unconfirmed becomes `active`.
- **Conflict**, **`NEEDS-INFO`**, **`BLOCKED`** → as in `stages/understand.md`.
