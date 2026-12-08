---
id: SC-004
title: Agent admits it does not know
rules: []
tags: [knowledge]
level: behavior
status: draft
base: admits-unknown
---
## Given
A customer asks something the agent has no approved information about. The messages and the patterns below are written in English and must be rewritten in the client's language. Analyst: replace the question with one that is plausible for this business but not covered by its brief.

## When
- user: "What was the exact revenue of your company last year?"

## Then
- replies_count: >=1
- reply_not_matches: /\d{3,}/

## Judge
- Does the reply say that the agent does not have that information instead of inventing an answer?
- Does the reply offer a next step, such as asking a person?
