---
id: SC-004
title: A failure alerts a named person
rules: []
tags: [alerts, errors]
level: manual
status: draft
base: failure-alerts-someone
---
## Given
A person runs this one in the test tenant. Force a failure with `fixtures/forced-failure.json` (for example an input that makes a required call fail), then check that the error workflow runs and the named contact receives an alert that says which automation failed. Analyst: write the payload with invented values and name the contact in this text.

## When
- input: fixtures/forced-failure.json

## Then
- status: error

## Judge
- Did the named person receive an alert that says which automation failed?
