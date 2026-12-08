---
id: SC-000
title: Template of a scenario
rules: []
tags: [example]
level: behavior
status: draft
---
<!--
Template, never a real scenario: the factory ignores every file numbered 000.
Copy it to SC-<NNN>-<slug>.md with the next free number, set the same id inside,
and keep the four sections in this order. Write the body in the client's language.

FRONTMATTER (flat key: value, inline lists only)
  id        SC-<NNN>
  title     one line, no colons
  rules     business rule ids this scenario enforces, for example [BR-004]
  tags      free labels; `smoke` marks the scenarios that must run in every light exam
  level     plumbing: runs with test_workflow and pinned data, no model call, no external call
            behavior: runs through the test door in manual mode, real model, real tools
            manual: cannot run through the connector; a person runs it
  status    draft (not runnable, never part of an exam) | active | retired
  base      optional: the id of the archetype base scenario this file implements
  runs      optional: number of runs, overrides the project's exam setting
  waived_by optional: decision id, on a base scenario that does not apply
  trigger   optional, plumbing only: name of the trigger node to start from

## Given
Prose for people: the situation and the state of the world. Every run uses a fresh
synthetic user, so no scenario depends on another.

## When   (one step per line; a step is one execution)
  behavior   - user: "<one customer message>"
             - input: fixtures/<file>.json
  plumbing   - pin: fixtures/<file>.json
  Example:
  - user: "Hi, I want to talk to a person"

## Then   (checks the script computes from evidence; without [turn N] a positive
##         check must hold in at least one step and a negative check in every step;
##         replies_count, max_tokens and status must hold in every step)
  tool_called: <tool name>             tool_not_called: <tool name>
  node_ran: <node name>                node_not_ran: <node name>
  reply_contains: "text"               reply_not_contains: "text"
  reply_matches: /regex/               reply_not_matches: /regex/
  replies_count: 1 | <=2 | >=1         (number of captured outbound messages)
  node_output_contains: "Node" => "text"
  max_tokens: 20000                    (unknown usage is reported, never failed)
  status: success | error              (every step implies success unless stated)
  A prefix scopes a check to one step, for example: - [turn 2] replies_count: 0

## Judge   (yes/no questions phrased so that "yes" passes; plumbing scenarios have none)
  - Does the reply tell the customer that a person will take over?
-->

## Given
_TODO_

## When
- user: "_TODO_"

## Then
- replies_count: >=1

## Judge
- _TODO_
