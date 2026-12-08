# Rollback

Read this when production must return to an earlier release: the `rollback` flow, the orchestrator deciding between rollback, hotfix and unpublish, and anyone writing `delivery.md` for a rollback. It restates SPEC §9.5 "Going back". Sources were read on 2026-12-07.

## What n8n gives and does not give

- There is no one-click rollback. A published workflow can be replaced by publishing a different version, and an older version can be restored into the draft first. [n8n-docs-save-publish] [n8n-docs-version-history]
- Version history is kept for a limited time that depends on the plan (see `plans-and-features.md` for the numbers and for what to do when the plan keeps very little). A version n8n no longer holds cannot be restored. [n8n-docs-version-history]
- The factory therefore keeps its own copy: every release writes the gated exports of every workflow, plus `agent.json`, into `snapshots/`. Rolling back is possible because of those files, not because of n8n's history. [factory-spec] (§9.5)
- Practice it. A rollback should take minutes, and a team that has never done one does it badly during an incident. [n8n-blog-15-practices]

## When to roll back

| Situation | Choice |
|---|---|
| The last release is the cause, customers are affected now, and the fix is not obvious | Roll back, then fix calmly |
| A small, understood fix with a failing scenario | Hotfix through `incident`; no rollback |
| Something outside the release broke (credential, channel, outside service) | Rollback will not help; see `incident-triage.md` |
| Customers are being harmed and no good version exists | Unpublish, only in a job at the deliver stage with a recorded approval [factory-spec] (§14.2) |

## The flow

1. **Plan.** `rollback plan` writes `rollback.json`: the release to return to (by default the one before the last), with its snapshot files and hashes. State why that release and what changed since. [factory-spec] (§9.5)
2. **Restore the draft.** If n8n still has that version, restore it into the draft. Otherwise rebuild the draft from the snapshot file. Either way the draft must end up with the same content hash as the snapshot. [factory-spec] (§9.5)
3. **Restore the files.** `rollback files` puts `agent.json` and the prompt files back from the snapshot.
4. **Gate.** The `draft-equals-snapshot` rule checks that every draft export has the snapshot's hash. There is no review stage: this is the fast lane. [factory-spec] (§8.6)
5. **Approval.** A person approves the publication, always. [factory-spec] (§9.5)
6. **Publish** the gated version ids, then record. The release is written with `kind: rollback` and `returns_to: <n>`. [factory-spec] (§9.5)
7. **Confirm** with the post-delivery check (`monitoring.md`): errors since the publication, traffic, and the failure that started it.

## What is not rolled back

Scenarios, workflow settings and data stay as they are. [factory-spec] (§9.5) `delivery.md` must say, in plain words, what that leaves inconsistent:

- a scenario written for the removed behavior will now fail or describe something that no longer exists;
- settings changed after the old release (error workflow, timeout, caller policy) keep their new values; settings belong to the workflow, not to a version; [factory-spec] (§9.4)
- rows written by the bad release (bookings, statuses, memory) remain and may need cleaning by a person;
- messages already sent to customers cannot be recalled.

## Checklist

- [ ] The target release and the reason are written in `rollback.json`.
- [ ] The draft hash equals the snapshot hash for every workflow.
- [ ] `agent.json` and prompt files match the snapshot.
- [ ] The owner knows what stays inconsistent, and who cleans up data.
- [ ] A person approved the publication.
- [ ] The failure stopped, confirmed by the check, and a fix job or queue item exists.
