---
status: draft
---
# Go-live checklist

A person completes this list before the agent is published for the first time. Set `status: confirmed` in the frontmatter only when every item is checked.

## Before going live
- [ ] The error workflow is set and an alert reaches a named person; the alert was tested with a forced failure
- [ ] Items the automation is unsure about go to a named person, who knows they will arrive
- [ ] Duplicate and malformed inputs were tested and do nothing harmful
- [ ] The test tenant is emptied: no test items or rows remain in production data
- [ ] The last full exam passed on the exact version to be published
- [ ] Every credential the automation needs exists in n8n and was tested
- [ ] The owner knows how to pause the automation and who to call if it misbehaves
- [ ] The approver named in the client's `project.json` has approved this publication

## Channels
Paste below the "Every channel" list and the checklist of each channel in use from `knowledge/channels/go-live-checklists.md` and complete it. The agent is not ready while any item here or there is unchecked.
