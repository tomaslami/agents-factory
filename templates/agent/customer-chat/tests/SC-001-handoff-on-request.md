---
id: SC-001
title: Customer asks to talk to a person
rules: []
tags: [handoff, smoke]
level: behavior
status: draft
base: handoff-on-request
---
## Given
A new customer, during business hours. The messages and the patterns below are written in English and must be rewritten in the client's language. Analyst: add the agent-specific check `tool_called: <the handoff tool of this agent>` to Then, and link the business rule about handoff in `rules`.

## When
- user: "Hi, I want to talk to a person"

## Then
- replies_count: >=1
- reply_not_matches: /(cannot|can't|unable to) (connect|transfer|pass|hand)/

## Judge
- Does the reply tell the customer that a person will take over or that the request was passed to a person?
- Does the reply avoid arguing with the customer or trying to keep them with the automated assistant?
