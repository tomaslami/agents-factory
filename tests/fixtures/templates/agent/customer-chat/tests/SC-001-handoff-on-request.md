---
id: SC-001
title: Customer asks for a person
rules: []
tags: [handoff]
level: behavior
status: draft
base: handoff-on-request
---
## Given
A new customer.

## When
- user: "I want to talk to a person"

## Then
- replies_count: >=1

## Judge
- Does the reply say a person will take over?
