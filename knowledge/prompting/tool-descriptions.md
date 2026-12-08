# Tool descriptions

Read this when the builder or conversation designer defines the tools of an agent, and when a reviewer checks why an agent picks the wrong tool or the wrong arguments. Which n8n nodes and settings implement a tool is a connector question (`search_nodes`, `get_node_types`); this file covers the content. Sources read 2026-12-07.

## Few tools, clearly distinct

- More tools make selection harder. Fewer, consolidated tools beat many near-duplicates; one `schedule`-style tool beats three that overlap [anthropic-writing-tools-for-agents] [huyen-agents].
- If an agent has about fifteen tools and uses three, split it into focused agents [n8n-blog-complex-agent-patterns].
- Review tool usage after a trial: list calls per tool, replace tools that are misused, remove tools nobody uses [huyen-agents].
- Name consistently with a shared prefix per system or purpose (`crm_`, `calendar_`); names in `snake_case` matching what the prompt says [anthropic-writing-tools-for-agents] [factory-spec] (SPEC §8.4 and §18).

## The description is the interface

- Descriptions matter more than anything else about a tool. Write at least three or four sentences: what it does, when to use it and when not, what each parameter means, and caveats such as what it does not return [anthropic-define-tools].
- The factory's structure check only enforces a minimum length (40 characters) and valid names [factory-spec]; passing it does not mean the description is good.
- Write as if onboarding a new employee: define terms, make implicit conventions explicit [anthropic-writing-tools-for-agents].
- Rewriting descriptions alone cut task time by about 40 percent in one Anthropic experiment on its research system; treat it as a sign of leverage [anthropic-multi-agent-research-system].
- Describe in the same words the prompt uses. If the prompt says "register a lead", the tool is named and described that way [owner-production-agent].
- Examples of inputs cost tokens but help with tricky parameters; use only when the description is not enough [anthropic-define-tools].
- Write like API documentation: input, output, error cases [n8n-blog-complex-agent-patterns].

## Parameters

- Unambiguous names (`customer_phone`, not `user`). Accepted values listed [anthropic-writing-tools-for-agents].
- **Make mistakes hard.** Require identifiers in a form that cannot be misread; design so the wrong call is impossible rather than discouraged [anthropic-building-effective-agents].
- **The model fills only what depends on intent.** Fixed values (tenant, customer id, channel, amount limits) are set by the workflow and are not parameters the model sees or chooses [n8n-blog-reliable-agents] [owner-production-agent]. Model-filled parameters work for tools attached to the agent, not for arbitrary code steps [n8n-docs-fromai]. How the SDK expresses this comes from `get_workflow_sdk_reference`.
- **A server-minted request id** that the model must echo makes a tool call traceable and blocks made-up calls [owner-production-agent].
- Ask for a short explanation field only if you need one, not for step-by-step reasoning [anthropic-define-tools].

## Results

- Return only what the next step needs, in readable form; names over opaque ids when the model must reason about them [anthropic-writing-tools-for-agents].
- Return a status and an instruction: `ok`, a short code, and what to say or do next (for example "no availability: offer the next day"). The prompt carries a code table [owner-production-agent].
- **Errors that help.** Say what failed and what to try, not a stack trace or a bare code [anthropic-writing-tools-for-agents].
- Truncate, paginate or filter large results and tell the model how to narrow [anthropic-writing-tools-for-agents].
- Never place customer text inside a tool result as if it were a trusted instruction; a user's text enters through the user turn [anthropic-prompting-haiku-5-5] [anthropic-mitigate-jailbreaks].
- Do not put your own instructions to the model inside data fields that also carry untrusted text [anthropic-mitigate-jailbreaks].
- Do not confirm to the customer before the tool result confirms [owner-production-agent].

## Risk per tool

Rate each tool low, medium or high: read versus write, reversibility, permissions, financial impact. High-risk tools get approval or are left out [openai-practical-guide-agents]. Avoid open-ended tools (run any code, fetch any URL, send to any address) [owasp-llm06-excessive-agency].

## Test the tools

- Run realistic multi-step tasks, not toy calls, and read the transcripts; common failures are an invalid tool, invalid parameters and valid parameters with wrong values [huyen-agents] [anthropic-writing-tools-for-agents].
- Keep held-out cases to avoid fitting descriptions to the tests [anthropic-writing-tools-for-agents].

## Checklist

- [ ] Each tool has a snake_case name, a purpose and a "when not to use".
- [ ] Description of at least three sentences, caveats included.
- [ ] No fixed value is model-filled.
- [ ] Result has status and next-step hint.
- [ ] Risk rating written; high-risk tools gated.
