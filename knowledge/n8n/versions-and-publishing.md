# Versions and publishing

Read this before any job that changes or delivers a workflow: the builder (what a draft is), the orchestrator (how delivery publishes), `security-reviewer` and `workflow-reviewer` (settings and dirty drafts). It explains SPEC §7.3, §9.4 and §9.5; where this file and the SPEC differ, the SPEC wins. Sources were read on 2026-12-07.

## 1. Draft and published

- Edits autosave to a **draft**. Production runs the **published version** and keeps running it until someone publishes again. [n8n-docs-save-publish]
- The connector shows both: `versionId` is the draft being edited, `activeVersionId` is what production runs (null when never published). [factory-connector-observations] [factory-spec] (§1)
- Publishing is asynchronous. Only trigger changes between the old and the new version are applied. The result can be published, **published with a failed trigger** (the new version is live, at least one trigger did not activate, and the workflow stays published), or **failed to publish** (nothing activated). A publish call is therefore not proof of a live workflow; fetch the workflow afterwards. [n8n-docs-save-publish] [factory-spec] (§9.5)
- n8n's own advice is never to edit production workflows directly and to test changes elsewhere first; in the factory the draft is that place. [n8n-blog-15-practices]

## 2. What a version holds

A version holds **nodes, connections and node groups**. `get_workflow_version` returns nothing else; credentials appear as id and name only. Two versions with the same content hash the same whatever their ids. [factory-connector-observations] [factory-spec] (§7.3)

Workflow **settings** (error workflow, caller policy, timeout, timezone, execution order, what executions are saved) belong to the workflow, not to a version. Whether a settings-only change creates a new draft version is not yet observed (SPEC §17). [n8n-docs-version-history] [factory-connector-observations]

## 3. Why settings are treated as production (SPEC §9.4)

A settings change takes effect without a publish, so the gate, which judges versions, would come too late to stop it. n8n does not even ask the person to republish: a settings-only change is applied automatically. [n8n-docs-save-publish] The factory therefore holds them with a rule, not with a gate:

- On an agent that is **not live**, the builder sets settings freely: nothing is in production.
- On a **live** agent, the orchestrator first describes the change and its effect to the owner in plain words. Only after the owner approves that specific change (`job approve --scope settings`) may the builder make the call; the guard hook denies it otherwise.
- The diff still reports the change and the gate still classifies it. Settings touching the error workflow, caller policy, caller ids, execution order or timezone are red; others yellow (`knowledge/operations/risk-guide.md`).
- If a job that changed settings is cancelled or blocked, the settings stay changed. The orchestrator tells the owner exactly what stays. [factory-spec] (§9.4)

## 4. Dirty drafts (SPEC §7.3)

A workflow has a single draft, so a person editing in n8n between jobs leaves unpublished changes behind. At the start of a job the CLI takes a start export and compares it with the snapshot of the agent's last release. A difference lists that workflow under the job's dirty drafts, and the orchestrator asks the owner what those changes are before anything else. Never build on top of unknown unpublished work, and never silently publish it. [factory-spec] (§7.3, §6.1)

A job also *holds the draft* of its agent from build to delivery; a second job on the same agent is refused until the first leaves delivery or ends. [factory-spec] (§6.2)

## 5. Publishing by version id (SPEC §9.5)

- `publish_workflow` takes a workflow id and an optional version id; without one it publishes **the current draft**. [n8n-docs-mcp-tools-reference]
- The factory always passes the version id the gate approved, which `agentfactory deliver` lists. An edit made to the draft after the gate then stays in the draft and shows up as a dirty draft in the next job instead of going live unreviewed. [factory-spec] (§9.5)
- Publish in the order error workflow, sub-workflows, main workflow, so a parent never goes live ahead of what it calls.
- Afterwards fetch each workflow again; `deliver record` checks that a capture newer than the publish shows `activeVersionId` equal to the listed version, then writes the snapshot and the release. [factory-spec] (§9.5)
- Which version of a sub-workflow runs when its parent is executed manually (draft or published) is not yet observed. Until the probe settles it, a job that changes a sub-workflow cannot be auto-published. [factory-spec] (§17)
- A review policy on the instance may block a publish and say which version needs approval; see `plans-and-features.md`. [n8n-docs-mcp-tools-reference]

## 6. History is short, so snapshots are ours

n8n keeps version history for a limited time that depends on the plan, and named versions are protected from pruning only on some plans. Restoring an old version replaces the current workflow with it; it is a draft operation, not a deployment. The factory therefore keeps its own snapshot of every release in the agent folder and names every edit. [n8n-docs-version-history] [n8n-docs-save-publish] [factory-spec] (§9.5, §12) The retention figures are in `plans-and-features.md`; the way back is in `knowledge/operations/rollback.md`.

## 7. Do not publish to test

A channel such as WhatsApp lets one webhook URL receive events per app, so publishing or unpublishing a live agent to test it halts or mixes production traffic. Tests run on the draft through the test door. [n8n-docs-whatsapp-trigger] [factory-spec] (§2)
