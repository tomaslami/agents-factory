---
id: "0008"
title: "Two hooks only, limited to connector calls made inside a workspace"
status: accepted
date: 2026-12-07
---

## Context

A role agent's account of what it did is not evidence (ADR 0009), and the CLI cannot call n8n. Something has to save connector responses as they happen, and something has to stop a publication that no gate approved. Hooks do both, but hooks also run on every tool call of every session, and a plugin that starts a process on each call, or injects context at session start, taxes everything the owner does.

## Decision

Version 0.1 ships exactly two hooks, both `command` hooks on n8n connector tools. The **recorder** (`hook record`, after the call) writes a capture of every relevant response and always exits 0. The **guard** (`hook guard`, before the call) allows or denies the production-changing calls and the settings and test-door rules of the contract; inside a workspace it fails closed. Both start by looking for a workspace above the current directory and exit at once when there is none; when the workspace has bound connectors, a tool whose prefix is not one of them is ignored. There is no session-start hook and no always-on context. Matchers name the connector's tools; a catch-all matcher is not an acceptable fallback.

## Alternatives considered

- **No hooks, protocol only.** Light, but nothing records evidence and nothing stops an out-of-protocol publication.
- **A catch-all matcher.** Works if matcher syntax is a problem, but it starts a process on every tool call.
- **More hooks** (session start, stop, user prompt). Each adds footprint and a failure mode; none is needed for the guarantees above.

## Consequences

- Five behaviors of hooks must be confirmed on a first real session, and the result is recorded in `hooks/README.md`: matcher syntax, the shape and size of `tool_response`, the launcher on Windows, the guard's exit-code behavior, and `agent_type` for plugin role agents.
- The guard is the second layer. The first is the protocol: the orchestrator publishes only what `deliver` lists.
- The hooks cost a process start per connector call inside a workspace and nothing elsewhere.
