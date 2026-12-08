---
id: "0007"
title: "n8n is reached only through the official connector; the CLI never calls n8n"
status: accepted
date: 2026-12-07
---

## Context

The factory needs to read and change workflows and run tests in n8n. The official n8n MCP connector is the supported route: it handles authentication and permissions, and it is the only thing the owner has to set up. A CLI that spoke to n8n's REST API would need an API key stored somewhere, and a key in a workspace is exactly the secret a client folder must never hold.

## Decision

All contact with n8n goes through the connector as it appears in the Claude Code session. The plugin never names the connector's server id; the orchestrator reads the tool-name prefix from its own tool list and stores it with `n8n bind`. The CLI never calls n8n and holds no n8n credential. It works on captures of connector responses (ADR 0009) and tells the orchestrator which calls to make. Each workflow must be made available to MCP by its owner in n8n; if the connector cannot open one, the owner is told.

## Alternatives considered

- **The n8n REST API from the CLI.** Direct and scriptable, but it needs an API key on disk and bypasses the connector's own access rules.
- **n8n's CLI or database access.** Needs the same machine as n8n, which is not where the owner works.
- **Exporting workflows by hand.** No setup, but nothing is checkable and the owner becomes the integration.

## Consequences

- The CLI is testable with synthetic captures and needs no n8n.
- Everything the factory knows about n8n arrives through calls that a hook can record (ADR 0008).
- When the connector changes, the factory changes with it; what is not observable (ADR 0013) is asked live.
