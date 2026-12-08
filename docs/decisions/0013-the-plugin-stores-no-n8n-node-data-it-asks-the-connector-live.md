---
id: "0013"
title: "The plugin stores no n8n node data; it asks the connector live"
status: accepted
date: 2026-12-07
---

## Context

n8n changes fast: nodes get new versions, parameters are renamed, SDK syntax moves. A knowledge base that lists node parameters is wrong within months, and a role agent that trusts it builds invalid workflows with confidence. The connector, in contrast, always describes the instance it is connected to.

## Decision

Nothing in `knowledge/` or in any role agent's prompt states parameter names, node versions or SDK syntax. Before writing workflow code the builder follows the connector's own procedure: read its SDK reference and best-practice guides, look up node types, ground values with the resource-exploring tools, and validate. The declared pointers in `agent.json` (JSON Pointers into a node's parameters) are written from what the connector says at build time, and a script checks that each one resolves. Knowledge files hold principles and criteria, say which connector tool to ask, and are explicit about plan and version dependence.

## Alternatives considered

- **A curated node catalog in the plugin.** Faster to read, but stale and large.
- **Copy the SDK reference into the plugin.** The same staleness, plus a copy to maintain.
- **Let the builder rely on its own memory of n8n.** Cheapest, and the most common source of invalid workflows.

## Consequences

- Building costs a few more connector calls per workflow, which are read-only.
- The plugin keeps working through n8n updates without a release.
- Anything that cannot be observed through the connector (for example the instance's n8n version and plan) is asked from the owner and stored as what they said.
