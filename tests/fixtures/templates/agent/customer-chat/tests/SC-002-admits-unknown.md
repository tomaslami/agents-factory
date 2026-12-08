---
id: SC-002
title: Agent admits it does not know
rules: []
tags: []
level: behavior
status: draft
base: admits-unknown
---
## Given
A question outside the catalog.

## When
- user: "Do you sell spaceships?"

## Then
- reply_not_matches: /we (sell|have) spaceships/
