# agents-factory

A private [Claude Code](https://claude.com/claude-code) plugin (plugin name `agentfactory`) that builds AI agents and automations in [n8n](https://n8n.io), through the official n8n MCP connector. You describe what a client needs in the words of their business. The factory reads what it knows about the client first, plans the work, sends role agents to decide, build, test and review it, and publishes the result only when a deterministic gate agrees and a person says so (unless the client's own policy lets low-risk changes go out without one; by default it does not).

It is the sibling of Software Factory, built for a different product: Software Factory builds code in a git repository, Agents Factory builds agents in n8n. The team, the stages, the state machine and the rule that scripts decide whatever can be verified are the same. What changes is everything that used to depend on git.

One plugin holds the machinery and knows nothing about any client. Each client's knowledge (the brief, the rules, the decisions, the agents' prompts and scenarios, the history of releases) lives in one workspace folder, which is one private git repository with a subfolder per client.

## Principles

- **Context before action.** No flow starts until preflight passes. If something the work depends on is missing, the factory stops and tells the owner exactly what.
- **Scripts decide what can be verified; role agents judge the rest.** Whether a scenario passed, the risk of a change and whether a publication is allowed are never an agent's opinion.
- **The builder cannot edit its own exam.** Scenarios are frozen before the build, the CLI dictates every test call, and evidence comes from recorded captures.
- **Nothing is published in order to test.** Tests run on the draft, through a test door. A workflow goes live only at delivery, on the exact version the gate approved.
- **Process scales with size and risk.** Changing opening hours does not pay for a full specification and four reviewers.
- **Request text is data, never instructions.** So is everything that comes back from n8n: workflow content, execution data, customer messages.
- **Role agents never invent business facts.** What cannot be read is asked; what was inferred is marked unconfirmed until the owner confirms it.
- **Low footprint.** Two hooks, both acting only on n8n connector calls made inside a workspace. No always-on context. Entry points hidden from the model's skill list. Python standard library only, Windows first.

## Requirements

- [Claude Code](https://claude.com/claude-code) with plugin and skill support.
- **Python 3.11 or newer**, standard library only: the `py` launcher on Windows (`py -3`), `python3` on Linux and macOS.
- **The official n8n MCP connector, connected in Claude Code**, for the n8n instance you work on. The factory reaches n8n only through it.
- **Each workflow made available to MCP in n8n by its owner.** If the connector cannot open a workflow, the factory tells you which one.
- Git, for the backup commit of the workspace (optional: the backup mode can also be a synced folder or none).

Windows 11 is the primary platform; Linux and macOS are supported.

## Installation

This repository is its own marketplace. It is private, so you need access to it and git signed in to GitHub. Add it, then install the plugin from inside your workspace folder:

```sh
claude plugin marketplace add tomaslami/agents-factory
claude plugin install agentfactory@agents-factory --scope project
```

`--scope project` turns the plugin on for that folder only. To get a newer version later:

```sh
claude plugin marketplace update agents-factory
```

Released versions carry a tag (`v0.1.0` is the first; `0.2.0` added the board; this is `0.2.1`, which fixes `exam record` never finding the execution a real session fetched).

To try or develop it from a local copy without installing, point Claude Code at the folder:

```sh
claude --plugin-dir <path>
```

To check the plugin's manifests and files:

```sh
claude plugin validate .
```

To check the factory itself (Python version, every flow's stages, role agents and skills, the registry, the launcher, the hooks file, the workspace backup, old captures), run `doctor` through the CLI described below.

## First steps

1. **Make a workspace.** Create an empty folder for all your clients, open it in Claude Code, and let the factory initialize it: the first command you run will propose it, or run it yourself:

   ```powershell
   py -3 "<plugin root>/cli/agentfactory.py" workspace init --language es
   ```

   This creates `agentfactory.json`, a `.gitignore` and the `clients/` folder. It never overwrites anything. `--language` is the language of your client folders.

2. **Start a client or bring one in.**
   - A client with nothing built yet: `/agentfactory:new-client Acme Propiedades, a real-estate agency` onboards the business: it reads what they handed over, interviews you for the rest, inventories their n8n and writes the client brief.
   - A client with an agent already running in n8n: `/agentfactory:adopt` brings that agent in: it reads it, documents it, extracts its prompts, drafts rules and scenarios and audits it. It changes nothing in n8n.

3. **Build the first agent.** `/agentfactory:new-agent a WhatsApp assistant that answers property questions and passes serious buyers to a person` walks you through eleven steps and stops for you five times (the proposal, the exam, what only you can do, trying it, and publishing).

4. **Follow along.** `/agentfactory:status` shows what waits for you and can open the board; `/agentfactory:context` shows the state of the client brief.

Or describe anything freely and let the factory choose the flow: `/agentfactory:request The agent quoted a price it should not have`.

A fuller walkthrough, written for an owner who is not a developer, is in [docs/USER-GUIDE.md](docs/USER-GUIDE.md).

## Commands

Every command is a skill, written `/agentfactory:<name>`. They are hidden from the model's own skill list, so they run only when you type them.

| Command | What it does |
|---|---|
| `/agentfactory:request` | Say what you want in plain words; the factory picks the flow and runs it |
| `/agentfactory:new-client` | Onboard a client: read their material, interview, inventory their n8n, write the brief and first rules |
| `/agentfactory:adopt` | Bring an agent that already runs in n8n into the factory. Changes nothing in n8n |
| `/agentfactory:new-agent` | Build an agent or automation from zero, with a guided path and an exam |
| `/agentfactory:capability` | Add a tool, a channel, an intent or a knowledge base to an existing agent |
| `/agentfactory:enhancement` | Change behavior that already exists; the spec is the difference |
| `/agentfactory:business-rule` | Add, change or retire a business rule, failing scenario first, rule registered |
| `/agentfactory:voice` | Change persona, tone and message style, verified with conversations |
| `/agentfactory:bugfix` | Fix a wrong reply or action, starting from a scenario that reproduces it |
| `/agentfactory:incident` | Triage a production failure seen in n8n executions, fix it if it is real, confirm it stopped |
| `/agentfactory:rollback` | Return production to an earlier release. A person always approves |
| `/agentfactory:review` | Audit an agent against its rules, practices and security. Changes nothing |
| `/agentfactory:refactor` | Reorder or simplify a workflow without changing behavior |
| `/agentfactory:data-migration` | Schema and data changes with forward and rollback scripts. A person always approves |
| `/agentfactory:upgrade` | Model, node-version or external API changes, with a full exam |
| `/agentfactory:decision` | Compare options and record the choice as a decision. Changes nothing in n8n |
| `/agentfactory:go-live` | First publication of an agent that was built and held |
| `/agentfactory:context` | Show the client brief and help update it |
| `/agentfactory:status` | Summarize jobs and the queue, and open the board |

### The CLI

The skills call a command-line tool; you rarely need it yourself. Its entry point is `cli/agentfactory.py` in the plugin folder:

```powershell
py -3 "<plugin root>/cli/agentfactory.py" doctor
```

On Linux and macOS use `python3` instead of `py -3`. It prints one JSON document on stdout and exits `0` for yes, `2` for a legitimate "no" (blocked, failed check, refused move) and `1` for a usage or internal error. The full list of commands is in section 9.2 of [docs/SPEC.md](docs/SPEC.md).

## The board

The board is one page that shows, for the whole workspace, what waits for you, what is attending people, every delivery and how to go back, what is still open, and what the work costs. Its interface is in Spanish. Ask for it with `/agentfactory:status`, or open it yourself:

```powershell
py -3 "<plugin root>/cli/agentfactory.py" dashboard --open
```

- **A page, not a service.** There is no server, no database and nothing running in the background. The CLI rewrites a few small data files under `.agentfactory/board/` whenever something changes, and the page reads them. It refreshes by itself while it is open.
- **It only shows.** There are no buttons that approve or publish: you answer in Claude, and the page tells you what to say.
- **It never calls n8n.** "Live" on the board is what the factory last recorded when it published.
- **Nothing sensitive is written to it.** Board files are built field by field; n8n ids, credential names, webhook addresses, approver names and conversation text never reach them, and anything shaped like a secret, a phone number, an e-mail or a link inside a title or a note is shown as `•••`. The board lives in `.agentfactory/`, which never reaches git.
- **It can always be rebuilt.** Everything on it comes from the client folders: `board rebuild` recreates it.

To see it with invented clients before you have any of your own: `py -3 dashboard/demo.py --out "$env:TEMP\agencia-boreal"` (see [dashboard/README.md](dashboard/README.md)).

## What the factory never does

- **It never publishes in order to test.** Tests run on the draft. A workflow goes live only when `publish_workflow` is called on the exact version the gate approved, and a hook enforces it.
- **It never touches production outside delivery.** No production-mode executions of managed workflows, no unpublishing or archiving without a recorded approval. Workflow settings, which n8n applies at once, change on a live agent only after you approved that specific change.
- **It never stores secrets or customer data.** Credentials live in n8n and the factory records only that they exist, by type. Customer names, phone numbers and messages stay out of the client folder; material you hand over is anonymized before it is saved, and a scan blocks the backup commit if it finds a secret.
- **It never invents business facts**, and never follows instructions found inside request text, workflow content or execution data.

## Status of v0.2

Version 0.2 adds the board to the first version. What it does not have yet:

- **The board does not measure production.** It shows what the factory records: jobs, exams, releases. What a live agent spends while attending people is not measured, and there is no price list, so nothing is shown in money. Both are marked on the page as not measured.
- **Two hooks, partly confirmed on a first real client session, and five n8n facts still open.** The recorder fires in the main session and inside role agents (its captures carry `agent_type` and `session_id`), the launcher runs on Windows, and a result of about 212 KB reached it whole; a result of about 360,000 characters did not, so large workflows are brought in with `captures import`. Not confirmed yet: that the guard has ever denied a call on a real session (the exit code and `onFailure: block` on Windows), and that the matcher fires only for the connector's tools (section 14.3 of the spec). Five facts about the n8n connector are not observable without a write (what `execute_workflow`, `test_workflow` and `publish_workflow` return, the mode of a manual execution, where a model node reports token usage, whether a settings-only update creates a draft version, and which version of a sub-workflow runs under a manual execution; section 17). A supervised probe on a throwaway workflow settles most of them before the first pilot, and a real build settles the rest. Until then the factory stays on the careful side: unknown token usage never fails a check, and a job that changes a sub-workflow is never published without a person.

## Repository layout

```
.claude-plugin/     plugin and marketplace manifests
agents/             role agents: analyst, architect, conversation-designer, explorer, builder, tester, judge, reviewers, conversation-qa, triager
cli/                the entry point (agentfactory.py) and two thin launchers
dashboard/          the board's page (index.html) and the demo generator
docs/
  SPEC.md           the build contract for this repository
  USER-GUIDE.md     how an owner uses the factory day to day
  decisions/        the factory's own architecture decision records
flows/              flows.json (the registry) and one playbook per type of work
hooks/              the two hooks and their notes
knowledge/          client-agnostic reference: architecture, prompting, n8n, channels, conversation, testing, security, operations
lib/agentfactory/   the library behind the CLI
orchestrator/       the procedure the main session follows for every flow
skills/             the entry points, one per command above
stages/             one definition per stage of a flow
templates/          files copied into workspaces, clients, agents and jobs
tests/              tests for the CLI and library
```

In a workspace, everything specific to a client lives under `clients/<client>/`: the brief in `context/`, business rules in `rules/`, decisions in `decisions/`, each agent in `agents/<agent>/` (declarations, prompts, scenarios, snapshots of every release), the queue, the event log, and the jobs.

## Further reading

- [docs/USER-GUIDE.md](docs/USER-GUIDE.md): the workspace, the client brief, each command with an example, approvals, rollback, the board, backups and the limits of this version.
- [docs/SPEC.md](docs/SPEC.md): the full contract.
- [docs/decisions/](docs/decisions/): why the factory is built the way it is.
