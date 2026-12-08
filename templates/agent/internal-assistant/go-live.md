---
status: draft
---
# Go-live checklist

A person completes this list before the agent is published for the first time. Set `status: confirmed` in the frontmatter only when every item is checked.

## Before going live
- [ ] The error workflow is set and an alert reaches a named person; the alert was tested with a forced failure
- [ ] Who may use the assistant is decided, and the assistant only reaches data that user may see
- [ ] Every irreversible action asks a person for approval, and the approval path was tested
- [ ] Contacts for problems and handoff are named and reachable
- [ ] The test tenant is emptied: no test conversations, memory or rows remain in production data
- [ ] The last full exam passed on the exact version to be published
- [ ] Every credential the assistant needs exists in n8n and was tested
- [ ] The approver named in the client's `project.json` has approved this publication

## Channels
Paste below the "Every channel" list and the checklist of each channel in use from `knowledge/channels/go-live-checklists.md` and complete it. The agent is not ready while any item here or there is unchecked.
