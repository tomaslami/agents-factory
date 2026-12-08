---
id: "0005"
title: "The orchestrator reads the full brief; role agents get a context pack"
status: accepted
date: 2026-12-07
---

## Context

Role agents work best with small, relevant context, and the orchestrator's own context is the scarce resource of the whole session. At the same time, the orchestrator is the one who talks to the owner, decides whether a request conflicts with a rule and writes what the role agents will see. If it works from a summary, it misses the sentence that matters.

## Decision

The orchestrator reads the whole client brief (business, audience, operations, systems, voice, status, the rules index, the decisions index) and the agent's `design.md`, in full and not summarized, and opens any rule, decision or scenario in full when the job touches it. For each job it writes `context-pack.md`: a short business summary and only the rules, decisions, voice and design sections relevant to the job. Role agents read `request.md` and `context-pack.md`, write exactly one artifact and answer with one line. Interviews stay in the main session, because role agents cannot ask the owner.

## Alternatives considered

- **Everyone reads everything.** Simple, but context is wasted and attention dilutes.
- **The orchestrator summarizes the brief.** Cheap, but a summary can drop the rule that matters, and nobody would know.
- **Role agents search the client folder themselves.** Flexible, but each would load different things, and what a reviewer saw would not be reproducible.

## Consequences

- A bad context pack produces bad work. The orchestrator is responsible for it and the pack is a file that can be inspected.
- The orchestrator's context grows with the brief; the brief files are kept short on purpose.
- Role agents return one line and write one file, so the orchestrator's context stays small across a long job.
