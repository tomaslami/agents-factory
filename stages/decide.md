# Stage: decide

`agentfactory <command>` below is the CLI call defined in `orchestrator/PROTOCOL.md` §1.

## Purpose

Choose how the job will be built — the simplest design that works for this business — before the exam is written and the draft is touched: agent or fixed workflow, archetype, workflows, tools and their effects, data, memory, model, handoff, test door, estimated monthly cost. Record a new ADR when the decision is durable. In `voice`, decide how the agent sounds. In `decision`, the comparison itself is the deliverable.

## Who runs it

- `architect` (`agentfactory:architect`), the default role.
- `conversation-designer` (`agentfactory:conversation-designer`) in `voice` (`roles.decide`).

## Inputs

- `request.md`, `context-pack.md`, `understanding.md`; `impact.md` and `spec.md` when they exist.
- The client's rules and ADRs in the area, the agent's `design.md` and outline, the instance's version and plan (in the context pack).
- For the architect, the connector's read tools (node availability, best-practice guides, credential types).

## Artifact

`decision.md` in the job folder, from `${CLAUDE_PLUGIN_ROOT}/templates/job/decision.md`: the question and forces, the options considered, the decision, the estimated monthly cost with its arithmetic, what only the owner can do, the ADR draft when durable (numbered with the next free id in the client's `decisions/`), open questions. The ADR file itself is filed by the builder in flows with a build stage, and by the orchestrator in learn in the `decision` flow.

## Exit condition

`decision.md` exists in the job folder and is not empty.

## Failure handling

Every `--reason`, `--note`, title and `queue add` line below is an English placeholder: the owner reads the real text on the board, so write it as `orchestrator/PROTOCOL.md` §5 (*What the owner reads*) says.

Before advancing, the orchestrator:

- **Reads `decision.md` and the ADR draft for obligations nobody asked for** (a recurring task for a person, a rule that binds later jobs, a requirement the decision waives), lists each on its own line when presenting, and drops the ones the owner refuses. An ADR is never filed with an obligation the owner did not see.
- **Presents the decision to the owner** in plain language, in the client's language, with the monthly cost: in `new-agent` this is one of the fixed stops of `flows/new-agent.md`; in other flows when the decision changes what the owner sees, what it costs, or a rule. The owner's answer goes into the context pack. A rejection or a change sends the architect back with the owner's words.
- **No archetype fits.** The architect says so; the orchestrator asks the owner for the extra confirmations the playbook names before going on.
- **Agent creation** (`new-agent`): once the owner accepts, `agentfactory agent init --slug <slug> --name "<name>" --archetype <archetype>`, then `agentfactory job set <id> --agent <slug>`, and update the context pack with the agent folder.
- **Settings changes on a live agent** named in the decision: describe each to the owner now and record the answer (`orchestrator/PROTOCOL.md` §10); the builder may not make them otherwise.
- **Conflict** with an accepted ADR or a rule → `agentfactory job set-status <id> waiting-human --reason "Conflicts with <id>"` and the options.
- **`decision` flow** (`human_approval: none`): the owner accepts or rejects the recommendation in the conversation; the orchestrator files the ADR in learn as `accepted` only if they accepted it, otherwise as `proposed`.
- **`NEEDS-INFO`** → `needs-info --kind question`, ask, record, resume, dispatch again. **`BLOCKED`** → `blocked` with the reason.
