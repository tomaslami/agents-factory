---
id: "0001"
title: "One workspace folder and one private repository; every client is a subfolder"
status: accepted
date: 2026-12-07
---

## Context

The owner builds agents for several businesses with one team of role agents. Nothing the factory produces is code in a git repository: the workflows live in n8n, and what the factory keeps is knowledge about the client (the brief, rules, decisions), the agent's declarations and prompts, its scenarios, and the history of its releases. The earlier software factory kept that context inside each project's own repository, which worked because every project already had one. A client here has none.

## Decision

There is one workspace folder, opened in Claude Code, marked by `agentfactory.json` and holding one private git repository. Every client is a subfolder of `clients/` with a fixed layout (`context/`, `rules/`, `decisions/`, `agents/`, `jobs/`, `queue.md`, `events.jsonl`). Machine-local working files (captures, locks) live in `.agentfactory/`, which is never committed. A command finds its workspace as the nearest ancestor of the current directory that contains `agentfactory.json`, and its client from the current directory or `--client`.

## Alternatives considered

- **One repository per client.** Strong isolation, and a client could be handed their folder. But many repositories to create, back up and keep in step, the same tooling configured over and over, and no easy view across clients.
- **Client knowledge stored in n8n itself** (data tables, sticky notes). No extra system. But no history, no review, no diff, and it ties the brief to one instance.
- **A database.** Queryable. But it needs a server, which the factory avoids, and its content cannot be read or corrected as plain files.

## Consequences

- One backup, one history and one place to look; `checkpoint` commits a client's folder when a job ends.
- The repository holds the names of several businesses, so it must stay private, and nothing in a client folder may be a secret or a customer's personal data (`scan` enforces this before every commit).
- Giving one client their material means copying a folder, not handing over a repository.
- Hooks and commands can recognize "inside a workspace" with a single file test, and do nothing anywhere else.
