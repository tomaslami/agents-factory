---
id: "0012"
title: "Known debt for adopted agents"
status: accepted
date: 2026-12-07
---

## Context

An agent built outside the factory will fail several structure rules on the day it is adopted: no error workflow, generic node names, a webhook with no signature check. Blocking every later job until all of them are fixed would make adoption useless, and hiding them would make it dishonest.

## Decision

The structure errors found in the published version when an agent is adopted (or audited by a `review` job) are recorded as debt in `agents/<agent>/debt.json`, written only by the CLI. In every other job the gate marks an error that matches a debt entry as `known`: it is reported in `gate.json` and in `delivery.md` and does not fail the gate. A new error does. Delivery removes the entries whose rule now passes. Outside audit flows, debt only shrinks. A job that changes `debt.json` fails the gate, because debt is not something a job may redefine.

## Alternatives considered

- **Block until clean.** Adoption would require a rebuild first.
- **Record nothing.** Quiet, but the owner never learns what is wrong.
- **Downgrade errors to warnings for adopted agents.** The same rule would mean two things depending on origin.

## Consequences

- An adopted agent's first jobs ship with known debt visible in every report; this is intentional pressure.
- Debt is a snapshot of production, so it is refreshed by `review`, not by hand.
- A fix job that pays down debt shows it shrinking in its delivery record.
