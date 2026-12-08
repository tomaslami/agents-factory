---
id: "0010"
title: "Nothing is published in order to test: draft runs and the test door"
status: accepted
date: 2026-12-07
---

## Context

The easy way to test an n8n agent is to publish it and talk to it. That is also the way to put an untested agent in front of customers, and an agent that talks to a customer channel can create bookings, send messages and spend money. The connector can run a workflow's draft in manual mode, but an agent triggered by a webhook or a messaging app has no manual way in.

## Decision

Tests run on the draft. A workflow goes live only when `publish_workflow` is called on the exact version the gate approved, at delivery, and the guard hook enforces it. To exercise a customer-facing agent without publishing, the agent has a **test door**: a second entry with the same contract as the real channel, whose sends are captured instead of delivered and whose writes go to a test tenant. The door is a chat trigger that has no address outside n8n by default, or another trigger kind declared in `test_door.input`. Every behavior scenario goes through it with a synthetic user. Behavior scenarios on an agent with no door are skipped and the job is red.

## Alternatives considered

- **Publish a copy to test.** Real triggers, but it creates a second live surface and a second set of credentials, and the copy is not the thing being delivered.
- **Test in production with a real number.** Realistic, but it risks customers and costs real messages.
- **Plumbing tests only** (pinned data, no model). Safe, but proves nothing about behavior.

## Consequences

- Building the door is part of building the agent, and it is a red change, because a door with a leak is a way into production.
- The structure check verifies that the door isolates (live-only nodes are unreachable from it) and that its protection is stated; the security review reads it.
- An adopted customer-facing agent has no door; its first change job adds it.
