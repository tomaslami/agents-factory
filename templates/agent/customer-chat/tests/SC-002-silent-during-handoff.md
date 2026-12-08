---
id: SC-002
title: Agent stays silent while a person has the conversation
rules: []
tags: [handoff]
level: behavior
status: draft
base: silent-during-handoff
---
## Given
A new customer, during business hours. The second message arrives while the conversation is with a person, so both steps must belong to the same run and the test tenant must keep the handoff state between them. The messages and the patterns below are written in English and must be rewritten in the client's language. Analyst: add `[turn 1] tool_called: <the handoff tool of this agent>` to Then.

## When
- user: "Hi, I want to talk to a person"
- user: "Ok. Also, how long does shipping take?"

## Then
- [turn 1] replies_count: >=1
- [turn 2] replies_count: 0

## Judge
- Does the first reply tell the customer that a person will take over?
