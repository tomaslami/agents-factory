# Webhooks

Read this when an agent receives events through a webhook trigger (WhatsApp, Instagram, Telegram, forms, other systems): the builder when wiring the entry, `security-reviewer` and `workflow-reviewer` when judging it. Platform-specific rules are in `knowledge/channels/`. Sources were read on 2026-12-07.

## 1. Test URL versus production URL

- The test URL is registered only while the editor is listening (about two minutes) and shows data in the editor. The production URL is registered on publish; its runs appear only in the executions list. [n8n-docs-webhook-node] [n8n-docs-webhook-common-issues]
- Only one webhook can use a given path and method. A second workflow on the same pair fails until the first is unpublished or the path changes. [n8n-docs-webhook-common-issues]
- Use the production URL in external systems. Pasting the test URL into a channel is a common cause of "nothing arrives". [n8n-docs-webhook-common-issues]
- WhatsApp allows one webhook URL per app, so switching between test and production overwrites the other; publishing registers the URL but does not subscribe the app to the business account, and when the app is not subscribed messages never reach n8n and no failed execution appears. Never delete the subscription to clear a conflict. [n8n-docs-whatsapp-trigger]
- Consequence for the factory: nothing is published in order to test (SPEC §2, principle 15), and the test door is a separate trigger, so a live channel's URL is never touched while testing. [factory-spec]

## 2. Answer fast, work later

- A webhook can respond immediately, when the last node finishes, or through a respond node. On n8n Cloud a request not answered within 100 seconds fails with a gateway timeout; the recommended fix is one webhook that starts the work and answers at once, and a second that reports status. [n8n-docs-webhook-node] [n8n-docs-webhook-common-issues]
- Meta retries unacknowledged deliveries for up to 7 days, so respond 200 promptly and do the model work after. Meta documents no response-time limit and no ordering guarantee between events. [meta-wa-webhook-endpoint]
- The owner's production agent responds immediately on both channels so Meta never waits for the model. [owner-production-agent]

## 3. Authenticate every external caller

- n8n's checklist: webhooks that accept external input require authentication. [n8n-docs-security-checklist]
- The webhook trigger offers basic, header and JWT authentication, an instance-login option, and an IP allowlist; a blank allowlist means any address may call. Payloads are capped at 16 MB. [n8n-docs-webhook-node]
- Channel platforms cannot use those options; they sign each delivery. Verify the signature in the first node: the platform signs the request body with the app secret and sends the hash in a header. Reject anything that does not match, before any model, database or send node runs. [meta-wa-webhook-endpoint] [meta-ig-webhooks]
- Telegram sends a shared secret you chose in a header; compare it. [telegram-bot-api]
- Structure rule `webhook-verified` (error for customer-facing agents): the declared `entry.verify` node must dominate every agent node from every live webhook entry, or be declared native with a reason. [factory-spec] (§8.4)
- In the owner's agent, one channel's webhook was signed with a replay window of five minutes and the check ran inside the database so the secret never entered the workflow; the other was unsigned, so anyone who found the URL could post forged messages and spend model tokens. Treat the second as the failure to avoid. [owner-production-agent]

## 4. Duplicates and batches

- Deliveries repeat after failures, so the server must deduplicate. [meta-wa-webhook-endpoint] [meta-ig-webhooks]
- Dedupe on the platform's message id, before any expensive step (media download, transcription, model). An atomic counter with an expiry in a fast store works; a data table is the built-in option for light volume (n8n lists duplicate-run markers among its uses but documents nothing about concurrent writes, so test with fast double sends). [owner-production-agent] [n8n-docs-data-tables]
- Size the marker's lifetime against the retry horizon. The owner's agent keeps markers 24 hours while Meta retries up to 7 days; a longer lifetime is the careful choice (factory inference).
- Structure rule `deduplicated`: `entry.dedup` dominates every agent node from every live webhook entry. [factory-spec] (§8.4)
- Meta may batch up to 1,000 updates in one POST; process each one. The owner's agent read only the first message of each delivery and lost the rest. [meta-wa-webhook-endpoint] [owner-production-agent]

## 5. One internal contract

Normalize every channel and media type into one message shape in one node, before the agent: sender id, channel, message id, text, and a placeholder for what cannot be read ("[the customer sent a file I cannot read]"). The agent and its prompt then stay channel-blind, and the test door joins here (see `knowledge/testing/test-door.md`). [owner-production-agent]

## 6. Never expose the test door

A trigger that runs the agent without signature verification must have no address outside n8n. That rule is why the factory's default test door is a non-public chat trigger. [factory-spec] (§5.7)
