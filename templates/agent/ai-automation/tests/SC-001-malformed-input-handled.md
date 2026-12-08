---
id: SC-001
title: Malformed input is handled without damage
rules: []
tags: [input, robustness, smoke]
level: plumbing
status: draft
base: malformed-input-handled
---
## Given
The automation receives an input with a missing required field and a value of the wrong type. The file `fixtures/malformed-input.json` holds the pin data for the trigger. Analyst: build the fixture from this automation's real trigger payload with invented values, and add `node_not_ran: <the node that writes or notifies>`. Keep `status: success` when bad input is set aside quietly; set `status: error` and add `node_ran: <the error handling node>` only if the design deliberately fails it.

## When
- pin: fixtures/malformed-input.json

## Then
- status: success

## Judge
