---
id: SC-005
title: Same message delivered twice is answered once
rules: []
tags: [webhook, idempotency]
level: plumbing
status: draft
base: duplicate-delivery
---
## Given
The channel delivers the same inbound message a second time, as channels do after a timeout. The file `fixtures/duplicate-delivery.json` holds the pin data for the agent's entry, with the same message id as an earlier delivery and the lookup of the duplicate-check node pinned to the result "already processed". Analyst: build the fixture from this agent's real trigger payload with invented values, and add `node_not_ran: <the node that calls the model or sends the reply>`, which is the real check here because a plumbing run captures no replies.

## When
- pin: fixtures/duplicate-delivery.json

## Then
- replies_count: 0
- status: success

## Judge
