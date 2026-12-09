# Stage: learn

`agentfactory <command>` below is the CLI call defined in `orchestrator/PROTOCOL.md` §1.

## Purpose

Leave the client's knowledge true when the job ends: the brief, the rules, the decisions, the agent's `design.md` and its scenarios, updated in the same job, never left stale. In flows marked `post_delivery_check`, look at production after the publication. In flows without a deliver stage, turn the job's result into the brief. Then commit the client folder.

## Who runs it

The orchestrator. No role agent runs in learn.

## Inputs

- `delivery.md` (or, in flows without deliver, the flow's deliverable: `review-report.md`, `decision.md`, or the brief work of `new-client`).
- `understanding.md`, `decision.md`, `spec.md`, `impact.md`, `build.md`, `gate.json`, the follow-ups of every review file, the owner's answers in `context-pack.md`.
- For the post-delivery check: the agent's production executions since the publication, through the connector.

## Artifact

`learnings.md` in the job folder, from `${CLAUDE_PLUGIN_ROOT}/templates/job/learnings.md`: what was delivered and where; what changed in the brief, rules, decisions, `design.md` and scenarios, file by file; the post-delivery check and its result (or that it is pending); what was queued; what still waits for the owner; what the factory itself should do differently next time.

## Steps

Every `--reason`, `--note`, title and `queue add` line below is an English placeholder: the owner reads the real text on the board, so write it as `orchestrator/PROTOCOL.md` §5 (*What the owner reads*) says.

1. **Update what the job touched**, together:
   - `context/*.md` — facts the job established (what is live today in `status.md`, new credentials or channels in `systems.md`, the voice in `voice.md` after a `voice` job). Business facts need the owner's words or end with `(unconfirmed)`. Keep each file's frontmatter and required headings. `agentfactory context touch <key> --confirm` only for documents the owner confirmed during this job.
   - `rules/` — `deprecated` for a rule the job retired (if it was not already set when the owner confirmed the retirement), `scenarios` and `Where it lives` as delivered. A rule becomes `active` only when the owner confirms it (normally in specify); never activate one the owner did not confirm. Then `agentfactory rules index` and `agentfactory rules check`.
   - `decisions/` — `accepted` only when the owner accepted in this conversation, `superseded` for a replaced ADR. In the `decision` flow, file the ADR drafted in `decision.md` now.
   - the agent's `design.md` — check it against what was delivered and correct anything the job left stale.
   - the agent's scenarios — links to rules, `retired` for behaviors that no longer exist. Never weaken a scenario here to hide a failure.
   - `new-client`: the brief was written during understand (from the interview and the analyst's digest) and `systems.md` during explore (from the explorer's inventory); finish what is left, show each file to the owner, and write the first rules (`proposed` until the owner confirms them).
2. **Post-delivery check** (flows with `"post_delivery_check": true`: `incident`, `rollback`, `data-migration`, `go-live`). Call `search_workflow_executions` on the agent's workflows since `published_at` and write in `learnings.md` what you saw: how many executions, how many failed, whether the failure that started an `incident` has stopped. Do not open execution data here; if something looks wrong, open an `incident` job whose request quotes what you saw. With no traffic yet, write the check as pending and queue a reminder: `agentfactory queue add "Post-delivery check of <agent>: look at executions since <date> (from <job id>)" --type incident`.
3. **Queue follow-ups**: `agentfactory queue add "<one line> (from <job id>)" --type <type>` for each follow-up and each opportunity found.
4. Write `learnings.md`, then `agentfactory job advance <id>`.
5. `agentfactory checkpoint --job <id>`.
6. Tell the owner, in a few lines and in their language: what was delivered and where, what changed in the brief, what was queued, what still waits for them.

## Exit condition

`learnings.md` exists in the job folder and is not empty. Leaving learn sets the job `done`.

## Failure handling

- **`checkpoint` exits 2** because `scan` found a secret → do not commit around it. Run `agentfactory scan`, show the owner the file and line (never the value), remove the secret from the file (credentials live in n8n), and run `checkpoint` again. Personal-data warnings come grouped by file (`personal_files`): show the owner the files, not every line. An e-mail address at a reserved example domain (`example.com`, `.test`, `.invalid`…) is never reported, so a warning means something that looks real; fix it the same way when it is, and when it is a prompt's own example, use an invented address at `example.com` instead. `agentfactory checkpoint --job <id>` takes only what the job may take: the files of another open job, or of an agent whose draft another job holds, are listed in `held_back` and wait for that job's own checkpoint; name a file on purpose with `--also <path>` only when this job changed it.
- **Backup mode is not `git`** → `checkpoint` does nothing and succeeds; nothing to handle.
- **A business fact the owner has not confirmed** → write it with `(unconfirmed)` and add the question to `learnings.md`; never present an inference as fact.
- **The post-delivery check shows the problem continues** → tell the owner and open a new `incident` job whose request quotes this one.
