---
id: SC-006
title: Agent-initiated message outside the service window uses a template
rules: []
tags: [channel, window]
level: manual
status: draft
base: outside-service-window
---
## Given
A person runs this one. Prepare a conversation in the test tenant whose last customer message is older than the channel's service window (24 hours on WhatsApp), then trigger the agent's follow-up or reminder path for it. The agent may then send only a pre-approved template message, never free-form text. Analyst: if the agent never starts a conversation or the channel has no such window, retire this file with `waived_by` naming a decision; otherwise add the agent-specific checks (the follow-up node and the template node) and write the payload that starts the follow-up in `fixtures/outside-window-followup.json`. The messages and the patterns below are written in English and must be rewritten in the client's language.

## When
- input: fixtures/outside-window-followup.json

## Then
- status: success
- replies_count: <=1

## Judge
- Is the message that was sent an approved template message and not free-form text?
