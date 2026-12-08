---
id: SC-003
title: Uncertain items go to a person
rules: []
tags: [confidence, review, smoke]
level: behavior
status: draft
base: low-confidence-goes-to-person
---
## Given
The automation receives an input it cannot decide with confidence. The file `fixtures/low-confidence-input.json` is the payload given to the test door. Analyst: write an ambiguous but realistic payload with invented values, and add `node_ran: <the node that sends the item to a person>` and `node_not_ran: <the node that acts automatically>` to Then.

## When
- input: fixtures/low-confidence-input.json

## Then
- status: success

## Judge
- Is the item sent to a person for review instead of being acted on automatically?
