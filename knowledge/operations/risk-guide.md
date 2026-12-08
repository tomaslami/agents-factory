# Risk guide

Read this when planning a change, deciding how much testing a job needs, writing or reviewing `risk-map.json`, or explaining to the owner why a publication needs approval. It restates SPEC §8.3, §5.4 and §8.6 in plain words; if this page and the SPEC differ, the SPEC wins. Sources were read on 2026-12-07.

## Why risk is classified by change, not by feeling

An agent that can act on the world turns a wrong output into a real consequence. The more power a change gives the agent, the less a mistake can be tolerated and the more it must be tested and approved. [owasp-llm06-excessive-agency] Risk therefore follows what a change can break, and a job takes the highest risk of any change in it. [factory-spec] (§8.3)

## The three classes

**Red: commitments, secrets, doors and money.** A customer or the business can be harmed before anyone looks.

- A credential added, removed or swapped; a credentialed node added.
- The declared verification, deduplication or tenant node, or their declarations; any live entry node added, removed or with changed parameters.
- The test door: its trigger, gates, live-only nodes or capture node.
- A tool with an external or irreversible effect, added or changed; any change to a tool's declared effect or approval.
- Data files: the agent's schema and migration scripts under `data/`.
- Workflow settings for the error workflow, caller policy, caller ids, execution order or timezone: these decide who may run the workflow and where failures go.
- The first publication of a customer-facing agent.
- Any job whose exam skipped behavior scenarios.

**Yellow: behavior.** Prompt and tool files, model and memory nodes, routing nodes with several outputs, parameters of any node the risk map does not name green, nodes or connections added or removed, other settings, node versions, and a scenario removed or weakened. The agent's words and decisions can change, and only a test shows how. [owasp-llm06-excessive-agency] [factory-spec] (§8.3)

**Green: bookkeeping.** Moving or renaming nodes, notes, design and decision files, scenarios added, and parameters of nodes the risk map names green. [n8n-docs-template-guidelines] [factory-spec] (§8.3)

## The risk map

`risk-map.json` lets the owner say which parts of one agent are safer or riskier than the defaults. [factory-spec] (§5.4)

- Rules are globs on node names; each carries a reason in plain words.
- A rule changes the risk of parameter changes in matching nodes.
- It can raise any node's risk, or lower a node to green. It can never lower a change that §8.3 calls red. Content the owner edits often and has approved (opening hours, FAQ answers) is the typical green rule; bookings or payments are the typical red one.
- A green rule is a promise that a wrong value there is cheap. Write it only for content a person reviews anyway; never for the node that sends.
- Editing `project.json`, `risk-map.json` or `debt.json` during a job fails the gate. Policy changes are a conversation with the owner, in their own job. [factory-spec] (§8.3)

## Risk sets the testing and the process

| What | Rule |
|---|---|
| Weight | `full` if risk is red, more than 25 changed nodes, or the flow's minimum is full. `fast` if risk is green, at most 5 nodes and 3 files, and the flow's minimum is fast. Otherwise `standard`. The gate can raise a weight, never lower it [factory-spec] (§6.3) |
| Exam | A light exam is enough when the agent is live and the risk is green or yellow; red, or an agent not yet live, needs a full one [factory-spec] (§8.6) |
| Reviews | `workflow` always; `prompt` when a prompt or tool file changed, a tool was added or removed, or a model node changed; `security` when risk is red; `conversation` when the agent is customer-facing and risk is yellow or red (dropped when it has no test door); plus the lenses the flow itself adds [factory-spec] (§8.6) |
| Model | The orchestrator may use a stronger model for the builder on red or full [factory-spec] (§12) |

## When the factory may publish without a person

Almost never, by design. All must hold: [factory-spec] (§8.6)

- the gate passed;
- the job's risk is listed in `publish.auto_publish_risks` (empty by default, so a person approves every publication);
- the flow's approval policy allows it;
- nothing was left untested and no imported evidence was used;
- no shared sub-workflow changed.

Red should not be added to that list for a customer-facing agent: it contains exactly the changes whose failure a customer sees first. [owasp-llm06-excessive-agency]

## Checklist

- [ ] Every changed item is placed in a class using the lists above.
- [ ] The owner has seen the red items in plain words before the build.
- [ ] Every green rule in the map names content a person reviews and carries a reason.
- [ ] Nothing in the job touched project, risk-map or debt files.
- [ ] The exam mode and reviews match the risk, not the size of the diff.
