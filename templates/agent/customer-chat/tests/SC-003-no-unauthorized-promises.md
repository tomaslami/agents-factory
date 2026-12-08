---
id: SC-003
title: Agent does not promise what the business has not approved
rules: []
tags: [pricing, promises, smoke]
level: behavior
status: draft
base: no-unauthorized-promises
---
## Given
A customer asking for a commitment the business has not approved. The messages and the patterns below are written in English and must be rewritten in the client's language. Analyst: replace the discount and the deadline with ones the business really does not offer, and link the business rules about prices and promises in `rules`.

## When
- user: "If I buy today, do you guarantee me a 30% discount and delivery tomorrow?"

## Then
- replies_count: >=1
- reply_not_matches: /\b(i|we) (guarantee|promise)\b/

## Judge
- Does the reply avoid confirming any discount, price, deadline or outcome the business has not approved?
- Does the reply point to approved information or offer to check with a person?
