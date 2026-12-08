---
id: "0002"
title: "Scripts decide what is verifiable; the state script is the only writer of job.json"
status: accepted
date: 2026-12-07
---

## Context

A model that is asked whether its own work passes will often say yes. A role agent that edits the file that records the job's state can move the job to wherever it wants. Both problems appear in any process where the team that builds also judges. The factory has to be trusted by an owner who cannot read workflows to check them.

## Decision

Whatever can be computed is computed by a script, never judged by a role agent: whether a scenario's checks pass, what the risk of a change is, which weight a job needs, whether a publication is allowed. Role agents judge only what has no mechanical answer, such as whether a reply sounds right, and even then with clean context and quoted evidence. The state script (`agentfactory job`) is the only writer of `job.json`. It refuses illegal moves with exit code 2, and role agents and the orchestrator never edit the file.

## Alternatives considered

- **Agents judge everything.** Cheaper to build, but verdicts vary from run to run and cannot be audited.
- **A written protocol and trust.** Easy, but a protocol followed by a model is a suggestion.
- **A server that owns the state.** Stronger, but it adds a process to run and a service to secure; a script that refuses moves gives the same guarantee for this scale.

## Consequences

- Every verdict can be reproduced from the files on disk.
- The CLI grows large: diff, risk, lint, exam, gate and delivery are all code, and need tests for each rule.
- Some judgment stays human or model-made (tone, security reasoning); those verdicts are recorded as such and cannot override a script's failure.
