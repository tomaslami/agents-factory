---
id: SC-002
title: Same input twice has the effect of once
rules: []
tags: [idempotency]
level: plumbing
status: draft
base: duplicate-input-idempotent
---
## Given
The same input arrives a second time. The file `fixtures/duplicate-input.json` holds the pin data for the trigger, with the duplicate check pinned to the result "already processed". Analyst: build the fixture from this automation's real trigger payload with invented values, and add `node_not_ran: <the node that writes, sends or charges>`.

## When
- pin: fixtures/duplicate-input.json

## Then
- status: success

## Judge
