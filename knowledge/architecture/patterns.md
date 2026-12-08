# Patterns

Read this when the architect chooses a structure for an agent or automation, or a reviewer asks "why is it built this way". Patterns are described by intent; node names and settings come from the connector (`search_nodes`, `get_node_types`, `get_workflow_best_practices`), never from this file. Sources read 2026-12-07.

## Workflow patterns

| Pattern | Use when | Source |
|---|---|---|
| Prompt chaining | A task splits into fixed steps, and a check between steps catches errors | [anthropic-building-effective-agents] |
| Routing | Distinct categories need different handling; classify first, then branch | [anthropic-building-effective-agents] |
| Parallelization | Independent checks or several viewpoints can run at once | [anthropic-building-effective-agents] |
| Orchestrator and workers | Subtasks cannot be predicted in advance | [anthropic-building-effective-agents] |
| Generate then review | Clear criteria exist and a second pass improves the result | [anthropic-building-effective-agents] |

Prefer a deterministic switch for routing on known values, and a model to route only when the input is ambiguous [n8n-blog-complex-agent-patterns]. Use a small, fast model with a few dozen labeled examples for classification; go to a larger model only when categories are many or need deep expertise [anthropic-ticket-routing].

## Patterns for a safe agent

- **Fixed-parameter tools.** The model fills only parameters that depend on intent. Customer id, tenant, channel and account come from the incoming message, not from the model [n8n-blog-reliable-agents] [owner-production-agent]. Where the n8n tool supports model-filled parameters, only tools attached to the agent can use them [n8n-docs-fromai].
- **Wrap multi-step operations** in one sub-workflow so the agent cannot skip a step or reorder them [n8n-blog-reliable-agents].
- **Restrict by stage.** Offer only the tools that make sense in the current conversation state [n8n-blog-reliable-agents] [owner-production-agent].
- **Bounded loop.** Cap iterations, give stopping conditions, and send a human checkpoint when the cap is reached [anthropic-building-effective-agents] [factory-spec].
- **Human approval as a gate.** Approval on irreversible or customer-reaching actions is enforced by the platform, not asked of the model in the prompt. n8n offers human review of tool calls; a plan or version requirement is not stated on its page, so check the release notes and, if the feature is missing, build an approval branch in the workflow that waits for a reply [n8n-docs-human-review-tools] [n8n-blog-human-oversight].
- **Approval outcomes:** approved, rejected and timed out are three branches; on timeout default to not sending and escalate [n8n-blog-human-oversight].
- **Confidence thresholds** for automations: high confidence goes through, middle goes with a review flag, low goes to a person. Start with a high bar and lower it as measured accuracy supports it. The numbers in the n8n post (0.85 and 0.6) are an example, not a rule [n8n-playbook-deterministic-ai].
- **Validate model output in code.** Parse structured output, check it, retry at most two or three times, then escalate [n8n-playbook-deterministic-ai].

## Patterns for a chat agent with a messaging channel

- **One text contract.** Normalize every channel and media type (text, voice note, image, document) into one text input before the agent; a placeholder for unreadable input. Image description by a separate, constrained call [owner-production-agent].
- **Dedupe and debounce.** Drop repeated deliveries with an atomic counter and an expiry; wait for a short quiet period so a burst of messages becomes one turn, using a turn token so only the last one answers [owner-production-agent].
- **Reserve, call once, record.** For a tool with side effects, reserve the action, call without automatic retry, then record the result; keep an explicit "processing" state [owner-production-agent].
- **Tool results that guide.** Return a status the model can read, a short code and an instruction on what to say; the prompt carries a table of codes. Never confirm to the customer before the tool confirms [owner-production-agent] [anthropic-writing-tools-for-agents].
- **State machine.** Keep conversation state (bot active, paused for a person, closed) in the data layer, not in the prompt [owner-production-agent].
- **Scheduled follow-ups** run outside the model, claim rows so two runs do not send twice, and only inside the channel's allowed window [owner-production-agent].
- **Error path.** Every agent has an error workflow that tells a person, and the customer does not get silence. An agent the owner runs lacked this and customers saw nothing on failure [owner-production-agent].

## Patterns to avoid

- A 15-tool agent where three tools do most of the work: split into focused agents [n8n-blog-complex-agent-patterns].
- Long prompts with overlapping rules and hard business facts inside the prompt; put facts in data the agent reads at run time [owner-production-agent] [anthropic-effective-context-engineering].
- Unscoped updates that touch records of other tenants [owner-production-agent].

## Checklist

- [ ] Routing done by code unless input is ambiguous.
- [ ] No model-supplied identity, tenant or amount.
- [ ] Bounded loop, error path and approval gate named in `decision.md`.
- [ ] Channel-specific patterns defer to `knowledge/channels/` for platform rules.
