---
status: draft
---
# Go-live checklist

A person completes this list before the agent is published for the first time. Set `status: confirmed` in the frontmatter only when every item is checked.

## Before going live
- [ ] The error workflow is set and an alert reaches a named person; the alert was tested with a forced failure
- [ ] Handoff contacts are named, reachable during business hours, and a real handoff was tested end to end
- [ ] The agent stays silent while a person has the conversation, and resumes only when the person says so
- [ ] The test door has no address outside n8n, and its protection is written in `agent.json`
- [ ] The test tenant is emptied: no test conversations, memory or rows remain in production data
- [ ] Every inbound request is verified (signature or equivalent) and duplicate deliveries are ignored
- [ ] The agent tells customers that it is automated, with wording the owner approved
- [ ] The last full exam passed on the exact version to be published, with no skipped behavior scenarios
- [ ] Every credential the agent needs exists in n8n and was tested
- [ ] The owner knows how to pause the agent and who to call if it misbehaves
- [ ] The approver named in the client's `project.json` has approved this publication

## Channels
Paste below the "Every channel" list and the checklist of each channel in use from `knowledge/channels/go-live-checklists.md` and complete it. The agent is not ready while any item here or there is unchecked.
