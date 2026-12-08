---
id: "0014"
title: "English repository; client folders in the client's language"
status: accepted
date: 2026-12-07
---

## Context

The factory is one codebase maintained by one person and read by role agents, while its clients may speak any language. Mixing languages inside the codebase makes prompts and scripts harder to keep consistent; writing client material in English would make the brief and the agent's prompts unfaithful to the people they serve and to the owner who has to read them.

## Decision

Everything in this repository is English: folder and file names, code, comments, prompts, docs, templates. In a client folder, file and folder names and required headings stay fixed and English because scripts read them; the content is written in the client's language (`project.json` → `language`). The orchestrator talks to the owner in the client's language and without jargon, and explains an unavoidable technical term once. Examples in this repository are invented and in English.

## Alternatives considered

- **Everything in English.** Uniform, but the brief and the prompts would not match the client's real speech.
- **Everything in the owner's language.** Natural for the owner, but a second language for every contributor and tool, and prompts for role agents are most reliable in one language.
- **Translate on the fly.** Drift between the file and what the owner reads.

## Consequences

- Headings are an exact-text contract: a brief in another language still uses English headings.
- Tests and tooling can rely on English names.
- The owner's language setting travels with the client, so one workspace can hold clients in several languages.
