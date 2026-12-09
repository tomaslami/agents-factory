# User guide

How an owner uses Agents Factory day to day. The owner is the person who knows the business and decides what gets built. You do not need to read code or workflows to use it. A technical word is explained the first time it appears.

All examples are invented.

## 1. What you do, and what the factory does

You say what a client needs, in the words of their business. The factory:

1. checks that it knows enough about the client to do the work (this check is called **preflight**),
2. plans the work and decides how much process it deserves,
3. sends its team of role agents to understand, design, build, test and review it,
4. runs a script, the **gate**, that decides whether the tests pass and how risky the change is,
5. publishes the result only when the gate agrees and you have said yes, and otherwise waits for you,
6. updates what it knows about the client, so the next job starts better informed.

The main Claude Code session plays the **orchestrator**: it talks to you, runs the script commands and sends the work to the team. It never edits a workflow itself.

A few words you will meet:

- **Agent**: what the factory builds for a client. It can be a chat assistant for customers, an assistant for the client's team, or an automation that uses a model to read, sort or write. It is made of one or more **workflows** in n8n, plus prompts (the instructions given to the model) and a small data structure.
- **Workflow**: a chain of steps in n8n. Each workflow has a **draft** (the version being edited, which nobody outside n8n sees) and a **published** version (the one that runs for real).
- **Job**: one unit of work, such as "fix this wrong reply". Each job has its own folder and a record of where it is.

## 2. The workspace and its clients

Everything lives in one folder, the **workspace**, which you open in Claude Code. It is one private git repository, which is a history of every change kept for you. Each business you build for is a **client**, a subfolder.

```
my-workspace/
├── agentfactory.json     marks the folder as a workspace
├── .agentfactory/        working files of this computer, never saved to git
└── clients/
    └── acme/
        ├── project.json      settings for this client
        ├── risk-map.json     which parts of an agent are sensitive
        ├── context/          the client brief (section 3)
        ├── rules/            the business rules, one file each
        ├── decisions/        choices made and why
        ├── agents/ventas/    one folder per agent
        ├── queue.md          requests waiting
        ├── events.jsonl      a log of what happened
        └── jobs/             one folder per job
```

File and folder names are fixed, in English, because scripts read them. What is written inside a client's folder is in the client's own language (`language` in `project.json`), and the factory talks to you in that language too.

Keep the repository private: it holds the names and the working details of your clients. It never holds secrets or customers' personal data (section 13).

To start, make an empty folder, open it in Claude Code and run any command: the factory will propose creating the workspace (`workspace init`). It never overwrites anything.

## 3. The client brief

The brief is a set of short documents in `clients/<client>/context/`. It is what lets the factory judge a request against the business instead of guessing.

| File | Answers |
|---|---|
| `business.md` | What the business is, what it sells, who buys, pricing and commercial policy, goals, non-negotiables, what is out of scope |
| `audience.md` | Who writes to the agent, what they ask, sensitive topics, how they write |
| `operations.md` | Hours, team and roles, when to hand off to a person, processes worth automating, response times |
| `systems.md` | Where data lives, which channels exist and their status, which credentials exist in n8n, integrations and limits |
| `voice.md` | Persona, tone, vocabulary, always and never, example replies |
| `status.md` | What is live today, known problems, current priorities |
| `glossary.md` | The client's own terms |

### The interview

When something required is missing, the factory stops and interviews you. It asks a few questions at a time, offers options when it can, and offers drafts for you to confirm ("From the material you sent, this looks like a real-estate agency in two cities. Is that right?"). Three things to know:

- **"Not known yet" is a valid answer.** It is recorded as unknown and the section counts as answered. The factory will not push you to invent an answer.
- **Inferred is not confirmed.** Anything the factory inferred ends with `(unconfirmed)`, and the file stays a `draft` until you confirm it. Only your word makes a file `confirmed`.
- **The factory never invents a business fact.** If it cannot read it and you have not said it, it asks.

### Status of each item

Preflight reports each item as one of:

| Status | Meaning | Effect |
|---|---|---|
| `present` | The required sections are filled | Fine |
| `partial` | A required section is empty | **Blocks** a flow that needs it |
| `missing` | The file does not exist | **Blocks** a flow that needs it |
| `draft` | The file exists but you have not confirmed it | A warning and a question, not a block |
| `stale` | It has not been reviewed for longer than its review period | A warning and a question: "is this still true?" |

Review periods are in `project.json` (for example 60 days for `status`, 180 for `business`). Use `/agentfactory:context` to see the state of the whole brief or to update one file.

## 4. Connecting n8n

The factory reaches n8n only through the **official n8n MCP connector**, which you connect in Claude Code once. It never calls n8n by itself and never holds a key to n8n. Two things are on you:

- The connector must be connected in the session. If it is not, the factory stops and tells you how to connect it.
- **Each workflow must be made available to MCP, in n8n, by its owner.** If the connector cannot open a workflow, the factory tells you which one.

The factory also asks, once, which version and plan of n8n you use, because some features depend on them. It stores what you say; the connector does not report it.

## 5. The commands

Each command is typed in Claude Code. You can always give it free text; if it is empty, the factory asks.

### Starting out

**`/agentfactory:new-client`** — onboard a business.

> `/agentfactory:new-client Acme Propiedades, a real-estate agency in two cities. Their website and price list are in the folder.`

The factory reads what they handed over, interviews you for the rest, looks at the client's n8n (which workflows exist, which kinds of credentials), writes the brief and the first business rules, and queues any opportunity it noticed. Nothing is built.

**`/agentfactory:adopt`** — bring in an agent that already runs.

> `/agentfactory:adopt The sales assistant of Acme that answers on WhatsApp`

It reads the agent in n8n, writes down how it works, takes its prompts out of the workflow into files, drafts rules and tests for you to confirm, and audits it. It changes nothing in n8n. Problems it finds in the published version are recorded as **debt** (section 10).

**`/agentfactory:new-agent`** — build from zero (section 7 describes the guided path).

> `/agentfactory:new-agent For Acme: a WhatsApp assistant that answers questions about listed properties and passes serious buyers to a salesperson`

### Changing an agent

**`/agentfactory:capability`** — the agent must be able to do something new: a tool, a channel, a new kind of question, a knowledge base.

> `/agentfactory:capability Let the sales assistant check availability of a viewing slot in the agency's calendar`

**`/agentfactory:enhancement`** — the agent does something and you want it done differently.

> `/agentfactory:enhancement Change the weekend hours to 10:00 to 14:00`

A change this small is processed in the lightest way: no long specification, no reviewers.

**`/agentfactory:business-rule`** — something the agent must always or never do.

> `/agentfactory:business-rule The agent never gives a price outside the published list; a custom quote goes to a salesperson`

The rule is written down as a record, linked to tests that prove it, and the tests are shown to fail before the change.

**`/agentfactory:voice`** — how the agent sounds.

> `/agentfactory:voice More formal, address customers as "usted", no emoji`

### Fixing

**`/agentfactory:bugfix`** — the agent did something wrong.

> `/agentfactory:bugfix The agent told a customer the apartment on Rivera Street costs 90,000, which is not in the list`

First a test that reproduces the problem is written and shown to fail. Then the fix, then the test passes.

**`/agentfactory:incident`** — something fails in n8n.

> `/agentfactory:incident Executions of the sales workflow have been failing since this morning with a timeout`

The factory first decides if it is real, noise or a duplicate; fixes it if real; and afterwards checks that the failures stopped.

**`/agentfactory:rollback`** — go back to an earlier release (section 12).

> `/agentfactory:rollback Go back to the release before yesterday's, the replies got worse`

### Maintaining

**`/agentfactory:review`** — an audit that changes nothing.

> `/agentfactory:review The sales assistant, focus on security`

The result is a report. Each finding that is worth a job goes to the queue.

**`/agentfactory:refactor`** — tidy the workflow without changing what it does.

> `/agentfactory:refactor The main workflow is hard to follow; split out the booking part`

**`/agentfactory:data-migration`** — change how data is stored.

> `/agentfactory:data-migration Add a field for the customer's preferred language to the leads table`

The factory writes the scripts to make the change and to undo it. It never applies them to your database: you apply them yourself, by running in n8n a small workflow the factory prepared, when you decide.

**`/agentfactory:upgrade`** — a new model, a new version of a node, a change in an external service.

> `/agentfactory:upgrade The model we use will be retired next quarter; move to the newer one`

### Deciding and publishing

**`/agentfactory:decision`** — compare options and keep the reasoning.

> `/agentfactory:decision One assistant for sales and support, or two?`

**`/agentfactory:go-live`** — first publication of an agent that was built and held (section 10).

> `/agentfactory:go-live The Acme sales assistant, the WhatsApp number is now verified`

### Everything else

**`/agentfactory:request`** — say what you want in plain words; the factory picks the right command, tells you which, and runs it. If two fit, it asks one short question.

**`/agentfactory:context`** — shows the brief and what is missing; helps update a file.

**`/agentfactory:status`** — what is open, what waits for you, what is queued. Say "open the board" and it opens the page described in section 16.

## 6. What the factory will ask, and why

| It asks | Because |
|---|---|
| Who is the business, what does it sell, what must the agent never say | It cannot judge a request against a business it does not know |
| What must be true afterwards, as a number if possible ("reply within 2 minutes", "30% fewer missed leads") | So that success can be checked, not just felt |
| When should the agent hand off to a person, and to whom | A wrong handoff is the most common way an agent hurts a business |
| What is out of scope | To stop the agent growing into things nobody approved |
| What the agent costs per month you can accept | The design changes with the budget (a smaller model, fewer steps) |
| To confirm the tests, in sentences ("when a customer asks X, the agent does Y") | The tests are the exam the agent is graded by; it must be yours |
| To create credentials, or finish channel steps | Only you can: the factory never holds your keys, and some steps are in a provider's own pages |
| To say what unpublished changes are in n8n | Someone left edits in the draft; the factory must not overwrite them or publish them by accident |
| To approve | Publishing changes what customers see |

## 7. The guided path of `new-agent`

Building an agent from zero has eleven steps. The factory always tells you which step you are on and what comes next, in your language and without jargon. It stops and waits for you at five of them (marked **you**).

| Step | What happens |
|---|---|
| 1 | **Check.** The client is onboarded and n8n is connected; anything missing is named |
| 2 | **What it should do.** The expected result as a before-and-after number, what is out of scope, when to hand off, how it works today |
| 3 | **Proposal (you).** In plain language: what the agent will be and do, and an estimated monthly cost with what it depends on. You agree, change it or drop it |
| 4 | **The exam (you).** A list of "when the customer asks X, the agent does Y", including the standard cases every agent of this kind must handle. You confirm or correct each |
| 5 | **What only you can do (you).** Credentials to create in n8n, channel steps in the provider's pages, one by one. Each is verified or confirmed by you and recorded |
| 6 | **Build.** The factory builds in n8n's draft. Nothing is published |
| 7 | **Exam result.** How many situations were tried, which failed and why, in plain language |
| 8 | **Review findings.** What the reviewers found and what was fixed |
| 9 | **Try it yourself (you).** You talk to the agent through the test door (section 8) and say whether it is right |
| 10 | **Publish or hold (you).** You approve. If the channel checklist is complete the agent goes live; if not, it is held (section 10) |
| 11 | **What was learned.** The brief and rules are updated and next suggestions are queued |

If your request does not fit any of the usual kinds of agent, it is still built, and the factory asks for more confirmations along the way.

## 8. The exam and the test door

**Scenarios** are the test cases of an agent: a situation, what comes in, and what must be true afterwards ("a new customer writes 'I want to talk to a person'; the agent hands off and does not discuss prices"). Some checks are exact (the agent called the handoff tool; the reply does not contain a price). Some are yes-or-no questions answered by a separate reviewer reading the conversation ("does the reply tell the customer a person will take over?"). A set of scenarios run against one version of the agent is an **exam**.

Three rules make the exam honest:

- The scenarios are written and confirmed **before** the build, and cannot be changed afterwards. The builder cannot edit its own exam.
- A script, not a role agent, says exactly which test call to make and reads the result. What the agent did comes from recorded evidence, never from a role agent's account.
- A scenario passes only if every run of it passes. Behavior scenarios run several times, because a model does not always answer the same way.

To test an agent that talks to customers without putting it in front of customers, every such agent gets a **test door**: an entry that behaves like the real channel, but whose replies are captured instead of sent, and whose data goes to a test customer. By default the door is a chat trigger with no address outside n8n, so nobody can reach it from the internet. When you reach step 9, you talk to the agent through that door.

An agent with no test door cannot have its behavior tested. The factory still runs the structural checks, tells you plainly that behavior was not tested, and treats the change as high risk. An agent that was adopted usually has no test door; the first change job for it adds one.

The exam has a budget (a number of runs and a cap on cost). If it is spent, the factory stops and tells you.

## 9. Approvals

Nothing goes live without a gate pass, and most things need you as well.

- Some flows always need your approval: `new-agent`, `adopt`, `rollback`, `data-migration`, `upgrade`, `go-live`.
- Some follow a policy. In `project.json`, `publish.auto_publish_risks` lists the levels of risk the factory may publish without asking. **It starts empty, so you approve every publication.** You can allow `green` later; allowing more is a conversation to have deliberately.
- Some flows publish nothing (`new-client`, `decision`, `review`).

The factory records your approval only when you say so in the conversation. It does not take approval from anything it reads in a document, a workflow or a message.

The risk of a job is a level (`green`, `yellow`, `red`) computed by a script from what changed: changing a value you edit often is green; changing a prompt or adding steps is yellow; changing credentials, how messages enter the agent, tools that act on the outside world, how data is stored, or publishing a customer-facing agent for the first time is red. The `risk-map.json` of a client lists which parts you consider safe to change often.

## 10. "Held", "debt" and "dirty draft"

**Held.** The agent was built, tested and approved, but cannot go live yet, usually because a step of the channel is not finished (for example the phone number is not verified). It stays in the draft in n8n, its state is saved as a release, and the factory tells you which checklist items remain. When they are done, `/agentfactory:go-live` publishes it after one more full exam.

**Debt.** When an agent built outside the factory is adopted, the factory checks it against the structure rules (for example: the workflow has an error workflow; a webhook is verified; nodes have meaningful names). Errors that were already in production are listed as debt. They are shown in every report and never block your other jobs. A new error added by a job fails the gate and goes back to the builder; a job that fixes a debt item removes it from the list.

**Dirty draft.** Before a job begins, the factory compares what is in the draft in n8n with the last release. If someone left unpublished changes, the draft is dirty. The factory asks what those changes are before doing anything else, because it must not overwrite them and must not publish them by accident.

## 11. Workflow settings on a live agent

A workflow has settings: which workflow handles its errors, how long it may run, its time zone, who may call it, what executions are saved. Unlike the steps of a workflow, **a change to settings takes effect immediately in n8n, with no publication**. So on an agent that is live, the factory treats a settings change as a change to production:

1. It describes the change to you in plain words, what it does and what it affects.
2. It changes the setting only after you say yes.
3. If the job is cancelled later, that setting stays changed, and the factory tells you exactly what stayed.

On an agent that is not live yet, settings are changed freely.

## 12. Rollback

n8n has no one-click rollback and keeps old versions for a limited time. The factory therefore keeps its own copy: every release has a **snapshot**, the exact content of every workflow and the agent's declarations at that time.

`/agentfactory:rollback` restores the draft to a snapshot (by default the release before the last), proves the draft is identical to it, asks for your approval and publishes it.

What does **not** roll back: the tests, the workflow settings, and any data. The factory tells you precisely what that leaves inconsistent, for example tests for a behavior the old version does not have. Unpublished changes in the draft are lost when it is restored, and the factory asks first.

## 13. What lives in n8n, and what lives in the folder

| In n8n | In the workspace folder |
|---|---|
| The workflows (draft and published) | A snapshot of each release, so you can go back |
| The credentials (keys, tokens) | Only the fact that a credential type exists |
| The executions (what actually happened) | Saved captures of what the factory read, **on this computer only**, deleted after 14 days |
| The data tables, if you use them | The data structure as scripts (`data/schema.sql`, migrations), never real rows |
| The live behavior | The prompts as files, the business rules, the decisions, the tests, the client brief, the history of jobs |

Rules for the folder: no passwords, keys or tokens; no customers' names, phone numbers, e-mail addresses or messages. Material you hand over (for example a real chat) is anonymized before it is saved. The factory scans the folder and refuses to back it up if it finds a secret; it lists any personal data it sees so you can remove it.

The prompts are kept as files, and from then on the files are the source of truth: the workflow must match them, and the checks fail if it does not.

## 14. Backups

In `agentfactory.json`, `backup.mode` is one of:

- `git` (default): when a job ends, the factory saves the client's folder as a git commit. With `auto_push` on, it also sends it to your remote. By default it does not.
- `synced-folder`: the workspace is in a folder your cloud drive already syncs; the factory commits nothing.
- `none`: no backup. Preflight warns you, never blocks.

The folder is the only place the factory's knowledge lives, so a backup is worth setting up before the first real client.

## 15. The queue

`clients/<client>/queue.md` is a list of requests that are waiting, one per line. The factory adds items when it finds something that deserves its own job (an opportunity, a finding from an audit, another instance of a bug). You can add items by hand:

```
- [ ] [bugfix] The agent quotes prices it should not
- [ ] Look at the first real traffic of the sales assistant
```

The `[type]` tag is optional. A line marked `- [x]` has been taken. `/agentfactory:status` shows the next items.

## 16. The board

The board is a page, in Spanish, that shows everything at once. Ask `/agentfactory:status` to open it, or keep the address it gives you and open it from your browser whenever you like.

| View | What it answers |
|---|---|
| **Hoy** | What waits for you, oldest first, with what to say in Claude to answer each one; the jobs in progress; the few open things most worth a look and how each is closed; the next requests in the queue; which agents are attending people; what moved lately |
| **A client** | Its brief, its rules, its agents, the jobs in progress and the queue |
| **An agent** | What is live, the exam scenario by scenario, every release and how to go back to it, what the agent may touch |
| **A job** | What is asked of you, the path it took through the stages, and the evidence: the gate, the exam, what changed, the reviews |
| **Entregas** | Every finished job, day by day, and how it ended |
| **Riesgo abierto** | Everything the factory knows is still open (untested behavior, debt, blocked jobs, rules without a scenario, agents held, parts of the brief to review) and how each one is closed |
| **Métricas** | Time from request to delivery, how often the gate passes the first time, rollbacks, what the exams cost, and how much of the time was spent waiting for you |

Things worth knowing:

- **It only shows.** Nothing is approved or published from the page. Where something is asked of you, it says what to answer in Claude.
- **It keeps itself current.** Every time the factory changes something, it rewrites a few small files and the open page picks them up within seconds. There is no program to keep running.
- **"Live" means the last thing the factory published.** The page does not look at n8n. If someone edits a workflow by hand, the factory notices the next time it reads the draft, and the page then shows it as changes that were not published by the factory.
- **What it does not know, it says.** The cost of an agent in production and anything in money are shown as not measured, not as an estimate.
- **Nothing sensitive is on it.** No n8n ids, credential names, webhook addresses, approver names or conversations; a phone number, an e-mail, a link or a key typed into a title or a note appears as `•••`. The board's files live in `.agentfactory/` inside the workspace and are never part of the backup.
- **The agent page has a "vista para mostrar"** that hides the menu, the other clients and the jobs in progress, for when you share your screen with a client.
- If it ever looks out of date or a client cannot be read, ask the factory to rebuild the board: everything on it is derived from the client folders, so nothing is lost.

## 17. The limits of this version

- **The board does not measure production.** What a live agent spends while attending people is not recorded, and there is no price list, so the board shows tokens and executions of the exams only, never money.
- **Two protective hooks are built, but still to be confirmed on a first real session**, and some behaviors of n8n's connector can only be seen by trying them. Until the first supervised session, the factory takes the careful side: a change to a sub-workflow is never published without you, and behavior that cannot be measured is reported as unknown, not as a pass.
- **It cannot see edits you make by hand in n8n's editor**, except by re-reading the draft before a gate. If you edit a workflow while a job runs, the gate will say so and the job will have to start again.
- **One draft, one job.** While a job holds an agent's draft, another job for the same agent waits. Different agents can be worked on at once.
- **It does not apply data migrations to your database on its own.**
- **Evidence from very large results may need a manual import.** The factory tells you when it does.
- It builds in n8n only, and only through the official connector.

## 18. When something looks wrong

| You see | What it means | What to do |
|---|---|---|
| The factory stops at the start and lists what is missing | Preflight found a gap | Answer the interview or say "not known yet" |
| A job is `waiting-human` | It needs your approval or a decision | `/agentfactory:status` shows exactly what |
| A job is `blocked` | The attempts were used up, or something must be fixed outside | Read the reason; the factory proposes a next step |
| The factory says the connector cannot open a workflow | The workflow is not available to MCP | Make it available in n8n, then say so |
| The gate fails with reasons | A test failed or a rule was broken | The factory sends the reasons back to the builder; you do not need to act unless it asks |
| "The draft changed during the exam" | Something edited the workflow while it was being tested | Stop editing in n8n during a job and run it again |
