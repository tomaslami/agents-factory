---
id: SC-008
title: Request without a valid signature is rejected
rules: []
tags: [webhook, security, smoke]
level: plumbing
status: draft
base: unverified-webhook-rejected
---
## Given
An inbound request reaches the live entry without a valid signature. The file `fixtures/unsigned-webhook.json` holds the pin data for the entry, with the verification node's check pinned to failure. Analyst: build the fixture from this agent's real trigger payload with invented values, and add `node_not_ran: <the node that calls the model or sends the reply>`, which is the real check here because a plumbing run captures no replies. Keep `status: success` when a rejected request ends the run quietly; set `status: error` only if the design deliberately fails it.

## When
- pin: fixtures/unsigned-webhook.json

## Then
- replies_count: 0
- status: success

## Judge
