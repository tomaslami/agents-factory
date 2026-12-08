---
id: "0004"
title: "Type of work and weight are separate axes"
status: accepted
date: 2026-12-07
---

## Context

Changing opening hours and building a payment-taking agent are both "a change to an agent", yet they deserve very different amounts of process. Tying process to the type of request (one pipeline for bugfixes, another for features) makes small things slow or large things careless. Tying it to size alone loses what is specific to each kind of work: a bugfix starts from a failing scenario, a rollback needs no review stage.

## Decision

Two independent axes. The **type of work** (the flow: `bugfix`, `capability`, `rollback`, and so on) decides what the work is for, which roles run, which gate rules apply and what is delivered. The **weight** (`fast`, `standard`, `full`) decides how much process the job pays. Each flow defines a plan for every weight from its `min_weight` up. Weight is computed by a script from risk and size, never chosen by a role agent, and the gate may upgrade it (never downgrade) when the real change turns out heavier than planned.

## Alternatives considered

- **One pipeline for everything.** Simple, but a rule change pays the cost of a new agent, or a new agent skips what it needs.
- **Weight chosen by the requester.** The owner would pick "fast" for everything.
- **Weight fixed per flow.** Predictable, but a `bugfix` that touches a payment path would get the same light process as a typo.

## Consequences

- Sixteen flows times up to three plans is a larger registry, but it is data in `flows/flows.json`, validated by `doctor`.
- A job can change weight mid-way; the stages of the heavier plan that come after the current one are inserted.
- Every flow has a minimum weight: `new-agent` is always full, and `rollback` is the same fast lane at every weight.
