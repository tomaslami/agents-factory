# Anthropic: building agents

Researched 2026-12-07. Scope: what Anthropic publishes on building agents, drawn from its engineering blog and the official Claude developer docs (platform.claude.com). Every page cited was fetched and read on 2026-12-07; the docs pages show no last-updated date, so "no date shown" is recorded. Items I could not confirm on a page I read are under "Could not verify". The "Applies to an n8n agent" lines are my translation to n8n's AI Agent node, not Anthropic statements; Anthropic does not mention n8n in these sources.

## Key takeaways

1. **Start with the simplest thing that works.** Anthropic's core guidance: a single LLM call with retrieval and examples is often enough; add workflow structure, then agent autonomy, only when evals show the simpler version falls short. Agents trade latency and cost for flexibility.
2. **Workflow vs agent is the main design fork.** Workflows follow code-defined paths (chaining, routing, parallelization, orchestrator-workers, evaluator-optimizer). Agents choose their own steps. Customer support is named as a good agent fit because it mixes conversation with actions and has measurable outcomes.
3. **Tool descriptions are the biggest lever on tool use.** Write them like onboarding a new hire: what it does, when to use and not use it, what each parameter means, what it does not return. Few, consolidated, well-named tools beat many thin API wrappers.
4. **Tool results should be small and high-signal**: names over UUIDs, a concise/detailed switch, pagination and truncation, and error text that says how to fix the call.
5. **Context is a budget.** Quality drops as the window fills (context rot). Keep prompts minimal-but-complete, load data just in time through tools, and use notes/memory or compaction for long work.
6. **Current model lineup (read 2026-12-07):** Fable 5.2 (`claude-fable-5-2`, $8/$40), Opus 5.5 (`claude-opus-5-5`, $4/$20), Sonnet 5.5 (`claude-sonnet-5-5`, $2/$10), Haiku 5.5 (`claude-haiku-5-5`, from $0.10/$0.50). All 1M context, 128K output. Anthropic points customer chat and routing at Haiku 5.5 (effort `low`) first, with Sonnet/Opus when evals demand it.
7. **Effort is a main cost/latency control** and Anthropic says tuning it is often better than switching models. Sonnet 5.5 defaults to `high`, Haiku 5.5 and Opus 5.5 to `medium`; for chat start at `medium` or `low`. Telling the model "think less" in the prompt does not reliably work.
8. **Prompt caching: order is tools, then system, then messages; a hit needs byte-identical content up to the breakpoint.** Put the breakpoint on the last block that is identical across requests, and put per-request data (time, customer name) after it. Reads cost 0.1x base (0.05x on Opus 5.5/Sonnet 5.5, 0.025x on Fable 5.2); 5-minute writes 1.25x; 1-hour writes 2x.
9. **Minimum cacheable prefix is 512 tokens on the 5.5 models** (1,024 for Sonnet 5, 4,096 for Haiku 4.5). Shorter prompts silently skip caching; verify with `cache_read_input_tokens` and `cache_creation_input_tokens`.
10. **Old advice that changed:** stop shouting. For Opus 4.5+ models, "CRITICAL: You MUST..." overtriggers; use normal wording and explain the reason behind a rule. Prefilled assistant turns are rejected (HTTP 400) from 4.6 onward. Manual thinking budgets return 400 on 4.7+.
11. **Evals: start with about 20-50 real cases**, grade outcomes not paths, mix code, model and human graders, and use pass^k (all k trials succeed) for customer-facing consistency. Read transcripts.
12. **Guardrails are layered, not a single prompt.** Allow "I don't know", ground answers in retrieved quotes, put untrusted content only in tool results, screen input with a cheap model, give the agent least privilege, and keep real approvals for money or irreversible actions outside the prompt.
13. **Haiku 5.5 chatbots may drift under pressure**; Anthropic provides a short system-prompt paragraph that makes the model keep its rules when users argue or claim approvals. Use `high` effort where instruction-following matters most.
14. **Skills: keep SKILL.md under 500 lines, descriptions in third person with what and when (max 1,024 characters), references one level deep, evals before docs, and test on Haiku, Sonnet and Opus.**
15. **Multi-agent systems cost roughly 15x chat tokens**; use them only for breadth-first, parallelizable, high-value work. Most coding-like, tightly coupled tasks are a poor fit.

## Practices

### 1. Agent architecture

- **Rule:** Default to a single augmented LLM call (retrieval, tools, memory) and add structure only when measured results require it.
  **Why:** Agentic systems usually pay in latency and cost for better performance; the post says many applications need nothing more than one call with retrieval and examples.
  **Applies to an n8n agent as:** Start with one AI Agent node with a few tools; do not add sub-workflows or multiple agents until test cases fail for a reason a simpler design cannot fix.
  **Source:** [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents) - 2024-12-19 (page notes the tooling has since changed and points to newer Managed Agents docs).
  **Confidence:** high

- **Rule:** Pick the pattern by task shape: prompt chaining for fixed sequential subtasks, routing for distinct categories, parallelization (sectioning or voting) for independent checks or confidence, orchestrator-workers when subtasks cannot be predicted, evaluator-optimizer when clear criteria let iteration help.
  **Why:** These are the five named workflow patterns; each trades latency or cost for accuracy or flexibility in a specific situation. Routing explicitly includes sending easy queries to cheaper models and hard ones to stronger models, and sectioning includes a separate guardrail model screening input.
  **Applies to an n8n agent as:** A classifier step (cheap model) in front of specialised agents is "routing"; a guardrail check running beside the main reply is "sectioning"; a draft-then-review loop is "evaluator-optimizer".
  **Source:** [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents) - 2024-12-19.
  **Confidence:** high

- **Rule:** Use a true agent only for open-ended problems where the step count cannot be hardcoded and the environment is trusted; give it stopping conditions, checkpoints for human input, sandbox testing and guardrails.
  **Why:** Autonomy raises cost and compounds errors. The post lists customer support as a fit, with actions such as refunds or ticket updates and success measured by resolution.
  **Applies to an n8n agent as:** Set a max-iterations limit on the AI Agent node; put human approval (n8n wait/approval step) before refunds, cancellations or outbound messages that cannot be undone.
  **Source:** [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents) - 2024-12-19.
  **Confidence:** high

- **Rule:** Keep framework abstraction thin and be able to see every prompt and response.
  **Why:** Frameworks can hide prompts and responses, making debugging hard; Anthropic suggests starting with direct API calls and understanding what any framework does underneath.
  **Applies to an n8n agent as:** Enable execution logging and inspect the raw model input/output of the node for each test conversation; if the node hides a parameter you need (see caching), call the Messages API through an HTTP Request node.
  **Source:** [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents) - 2024-12-19.
  **Confidence:** medium (the n8n application is my inference)

- **Rule:** Use multi-agent designs only for breadth-first work that parallelizes and whose value covers roughly 15x chat token use; give each subagent a detailed brief (objective, output format, tool and source guidance, boundaries) and explicit effort rules by query complexity.
  **Why:** Anthropic's research system beat single-agent by 90.2% on its internal eval, but agents used about 4x and multi-agent about 15x chat tokens, token use explained about 80% of BrowseComp variance, and vague briefs caused duplicate work. Tasks with shared context or heavy dependencies fit poorly.
  **Applies to an n8n agent as:** A customer-chat agent should be single-agent plus tools; reserve a manager-plus-workers layout for research or report-generation workflows.
  **Source:** [How we built our multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system) - 2025-06-13.
  **Confidence:** high

- **Rule:** For long-running work across sessions, persist state outside the model: a structured feature/task list, a progress file, version control, and a standard startup routine; require real end-to-end verification before marking items done.
  **Why:** Each new session starts blind; agents tended to declare victory early and to mark features complete after unit tests only. JSON status lists were harder for models to corrupt than Markdown.
  **Applies to an n8n agent as:** Keep task state in a database/data table keyed by conversation or job, not in the prompt; have a final "verify outcome" step that checks the real system (order exists, booking created).
  **Source:** [Effective harnesses for long-running agents](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents) - 2025-11-26.
  **Confidence:** medium (tested by Anthropic on web-app coding only)

- **Rule:** Design for failure of a stateful run: resume from checkpoints, tell the agent when a tool failed so it can adapt, trace every run, and deploy changes gradually.
  **Why:** Errors compound in long agent runs; nondeterminism makes production tracing essential; agents may be mid-task during a release.
  **Applies to an n8n agent as:** Use error branches and retry on tool nodes, return the error text to the agent, keep execution history, and activate a new workflow version for a small share of traffic first if the plan allows.
  **Source:** [How we built our multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system) - 2025-06-13.
  **Confidence:** medium

### 2. Tool design

- **Rule:** Write very detailed tool descriptions: what the tool does, when to use it and when not to, what each parameter means, and what it does not return; aim for at least 3-4 sentences per tool.
  **Why:** The docs call description detail the most important factor in tool performance. In Anthropic's research system, having a model rewrite flawed descriptions cut task completion time by 40%.
  **Applies to an n8n agent as:** Fill in the tool node description field fully (including "do not use for X"); treat it as part of the prompt and test it.
  **Source:** [Define tools](https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools) - no date shown; [Writing tools for agents](https://www.anthropic.com/engineering/writing-tools-for-agents) - 2025-09-11.
  **Confidence:** high

- **Rule:** Prefer a few consolidated, high-impact tools over many thin wrappers, and prefix names by service or resource.
  **Why:** Overlapping or numerous tools distract the agent; a single `schedule_event` tool can replace separate list-and-create calls. Namespacing (for example `asana_search`) disambiguates; best naming scheme varies by model, so test it.
  **Applies to an n8n agent as:** Give the AI Agent node a small toolset (for example `orders_lookup`, `catalog_search`, `handoff_to_human`) rather than one tool per API endpoint.
  **Source:** [Writing tools for agents](https://www.anthropic.com/engineering/writing-tools-for-agents) - 2025-09-11; [Define tools](https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools) - no date shown.
  **Confidence:** high

- **Rule:** Use unambiguous parameter names (`user_id`, not `user`), strict schemas, and `input_examples` for complex or format-sensitive inputs; require absolute identifiers where relative ones caused errors.
  **Why:** Anthropic's SWE-bench agent fully stopped path mistakes by requiring absolute paths; examples cost about 100-200 input tokens each; `strict: true` makes calls match the schema exactly.
  **Applies to an n8n agent as:** Define tool input fields with clear names, types, enums for fixed choices and descriptions on every field.
  **Source:** [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents) - 2024-12-19; [Define tools](https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools) - no date shown.
  **Confidence:** high

- **Rule:** Return only high-signal data from tools: human-readable names instead of raw UUIDs or MIME types, optionally a concise/detailed switch, and pagination, filtering or truncation with a hint on how to narrow the request.
  **Why:** Natural-language identifiers improved retrieval accuracy and reduced hallucination; concise responses used about a third of the tokens in Anthropic's Slack example; Claude Code caps tool output at 25,000 tokens.
  **Applies to an n8n agent as:** Add a Set/Code node after each API call to trim the payload to the few fields the model needs before returning it to the agent.
  **Source:** [Writing tools for agents](https://www.anthropic.com/engineering/writing-tools-for-agents) - 2025-09-11.
  **Confidence:** high

- **Rule:** Make errors instructive: say what went wrong and how to fix it, with a correctly formatted example; avoid raw tracebacks. Return failures to the model (the API uses `is_error: true` on the tool result) and, where a name or parameter is slightly off, accept it or state the exact expected name.
  **Why:** Opaque codes leave the agent unable to recover; Sonnet 5.5 occasionally varies letter case or parameter names and usually fixes the call when told the exact expected name.
  **Applies to an n8n agent as:** Route tool-node failures to a branch that returns a plain-language message to the agent instead of failing the whole execution.
  **Source:** [Writing tools for agents](https://www.anthropic.com/engineering/writing-tools-for-agents) - 2025-09-11; [Prompting Claude Sonnet 5.5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-sonnet-5-5) - no date shown.
  **Confidence:** medium (is_error handling taken from the Sonnet 5.5 page, not the tool-call page itself)

- **Rule:** Do not rely on forced tool use on the newest models.
  **Why:** On Fable 5.2, Opus 5.5, Sonnet 5.5 (and Fable 5.1), `tool_choice` of `any` or `tool` returns HTTP 400; use `auto` with `strict` tool use or structured outputs. Forced calls also skip thinking on models that allow them. Changing `tool_choice` invalidates cached messages.
  **Applies to an n8n agent as:** If a node option forces a tool, expect it to fail on these models; steer with the system prompt instead.
  **Source:** [Define tools](https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools) - no date shown.
  **Confidence:** high

- **Rule:** Never put user text inside a tool result, and ask for a short explanation rather than "reasoning" in tool parameters.
  **Why:** Newer models treat tool-result text as possibly injected and may ignore a genuine user message placed there; parameters asking for step-by-step reasoning can trigger a `reasoning_extraction` refusal.
  **Applies to an n8n agent as:** Do not have a tool node echo the user's latest message back; avoid a "reasoning" field in tool schemas.
  **Source:** [Prompting Claude Sonnet 5.5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-sonnet-5-5) - no date shown; [Define tools](https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools) - no date shown.
  **Confidence:** high

### 3. Context engineering

- **Rule:** Treat context as a finite budget: include the smallest set of high-signal tokens that makes the desired behavior likely.
  **Why:** Recall degrades as the window fills (context rot), gradually and across models.
  **Applies to an n8n agent as:** Limit the conversation memory window and keep long catalogs out of the system prompt.
  **Source:** [Effective context engineering for AI agents](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents) - 2025-09-29.
  **Confidence:** high

- **Rule:** Write system prompts at the right altitude: organised sections, specific enough to guide, not brittle if-else scripts; start minimal on a strong model and add instructions only for observed failures.
  **Why:** Both hardcoded logic and vague guidance fail; minimal does not mean short.
  **Applies to an n8n agent as:** Build the system message iteratively from failed test cases and record each addition's reason.
  **Source:** [Effective context engineering for AI agents](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents) - 2025-09-29.
  **Confidence:** high

- **Rule:** Retrieve just in time: hold lightweight references (IDs, queries) and load content via tools when needed; preload only what is always needed (hybrid).
  **Why:** Avoids stuffing the window; metadata such as names and timestamps helps the agent judge relevance. Cost is speed and the need for good guidance. For support, the use-case guide says RAG suits large static knowledge, while live data (balances, order status) needs tools because embeddings are not enough.
  **Applies to an n8n agent as:** Use a vector-store or search tool for the knowledge base and API tools for orders/stock; keep only brand rules and policies in the system prompt.
  **Source:** [Effective context engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents) - 2025-09-29; [Customer support agent](https://platform.claude.com/docs/en/about-claude/use-case-guides/customer-support-chat) - no date shown.
  **Confidence:** high

- **Rule:** For long sessions use compaction (summarise near the limit, clearing old tool results first), structured notes or memory outside the window, or subagents that return 1,000-2,000-token summaries.
  **Why:** Each suits a task shape: compaction for long back-and-forth, notes for milestone work, subagents for parallel research.
  **Applies to an n8n agent as:** Summarise old turns into a stored customer-profile record (database) and reload it per conversation instead of replaying full history.
  **Source:** [Effective context engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents) - 2025-09-29.
  **Confidence:** high

- **Rule:** Keep conversation history append-only on the newest models (do not edit earlier messages, rebuild `system` or `tools`, or summarise older turns in place between requests).
  **Why:** On Fable 5.2, Opus 5.5, Sonnet 5.5 and Haiku 5.5 such edits invalidate the preserved thinking blocks already in the history (and break caching); put changes in a newer turn or a mid-conversation system message.
  **Applies to an n8n agent as:** Do not rewrite the memory buffer from the top each turn; append, and compact only at planned points.
  **Source:** [Prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices) - no date shown.
  **Confidence:** medium (stated for API-level thinking-block handling; unclear how n8n manages this)

### 4. Prompt writing for the current model family

- **Rule:** Be clear and direct, and give the reason behind each rule.
  **Why:** Anthropic frames Claude as a capable new employee without your context; the test is whether a colleague with no context could follow the prompt. Explaining motivation lets the model generalise (its example: say the text goes to a speech engine instead of just "never use ellipses").
  **Applies to an n8n agent as:** In the AI Agent system message, write "Replies go to WhatsApp, so keep them under 3 short paragraphs and no markdown tables" instead of bare prohibitions.
  **Source:** [Prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices) - no date shown.
  **Confidence:** high

- **Rule:** Drop emphatic ALL-CAPS and "MUST/CRITICAL" phrasing; use ordinary wording.
  **Why:** Opus 4.5 and 4.6 and later are more responsive to the system prompt, so prompts written to fight undertriggering now overtrigger; blanket "if in doubt, use the tool" does the same. For Haiku 5.5, a blanket "search for any present-day factual question" made it search on half of prompts that needed no search with no accuracy gain.
  **Applies to an n8n agent as:** Review inherited prompts and templates for shouting and "always call a tool" lines before using them on 5.x models.
  **Source:** [Prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices); [Prompting Claude Haiku 5.5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-haiku-5-5) - both no date shown.
  **Confidence:** high

- **Rule:** Say what to do rather than what not to do, and match the prompt's own formatting to the output you want.
  **Why:** Positive instructions steer format better ("flowing prose paragraphs" vs "no markdown"); a markdown-heavy prompt can produce markdown-heavy output. Claude Fable 5.1 already formats less, so anti-markdown blocks can over-suppress there.
  **Applies to an n8n agent as:** For WhatsApp/Instagram, describe the plain-text style wanted and write the system prompt itself in plain text.
  **Source:** [Prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices) - no date shown.
  **Confidence:** high

- **Rule:** Give a role in the system prompt (one sentence is enough, more detail for a persona) and 3-5 diverse examples wrapped in `<example>` tags.
  **Why:** Roles focus tone and behavior; examples are one of the most reliable ways to steer format, tone and structure; XML tags (`<instructions>`, `<context>`, `<input>`) separate content types and reduce misreading.
  **Applies to an n8n agent as:** Structure the system message in tagged sections: role, rules, tone examples, tool guidance, escalation rules.
  **Source:** [Prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices) - no date shown.
  **Confidence:** high

- **Rule:** For long inputs (20k+ tokens), put documents at the top, the question at the end, wrap each document with source metadata in XML, and ask for relevant quotes first.
  **Why:** Anthropic reports query-at-end improving quality by up to 30% in tests, and quote extraction helps the model ignore noise.
  **Applies to an n8n agent as:** When injecting retrieved knowledge-base chunks, put them in a `<documents>` block before the customer message.
  **Source:** [Prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices) - no date shown.
  **Confidence:** high

- **Rule:** Control thinking with the `effort` setting, not with instructions; leave room in `max_tokens` for thinking.
  **Why:** Telling the model to answer directly did not stop thinking in Anthropic's tests on Haiku 5.5, Sonnet 5.5 and Fable 5.2; thinking counts toward `max_tokens`; Opus 5.5 and the Fable/Mythos models have thinking always on; Sonnet 5.5 cannot disable thinking but accepts `between_tools` (no up-front thinking, at `high` or below); Haiku 5.5 can be set to disabled at low to high effort. Changing `effort` between requests invalidates cached messages.
  **Applies to an n8n agent as:** Choose one effort per agent and keep it fixed per conversation; avoid tiny `max_tokens` limits that cut replies off; check whether the n8n Anthropic node exposes effort at all.
  **Source:** [Prompting Claude Haiku 5.5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-haiku-5-5); [Prompting Claude Sonnet 5.5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-sonnet-5-5) - both no date shown.
  **Confidence:** high

- **Rule:** Do not use assistant prefill or `budget_tokens` on 4.6+ models; use structured outputs, tools with an enum, or direct instructions instead.
  **Why:** Prefill on the last assistant turn returns 400 from Claude 4.6 onward; `budget_tokens` returns 400 on 4.7 and later. For classification Anthropic suggests a tool with an enum of labels or structured outputs.
  **Applies to an n8n agent as:** Imported prompts or templates that rely on a prefilled "{" will break; replace with structured output.
  **Source:** [Prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices) - no date shown.
  **Confidence:** high

- **Rule:** Chain prompts only when you need to inspect intermediate output or enforce a pipeline; the common chain is draft, review against criteria, refine.
  **Why:** Adaptive thinking handles most multistep reasoning internally.
  **Applies to an n8n agent as:** Use separate nodes for draft and policy-check only where you want to log or branch on the intermediate result.
  **Source:** [Prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices) - no date shown.
  **Confidence:** high

- **Rule:** When the agent uses search or time-sensitive facts, supply today's date and tell it to check facts that may have changed.
  **Why:** Anthropic's Haiku 5.5 testing found the date alone improved grounding on short prompts, and a short "your training data ends before today" paragraph raised search on changed facts with 0-3% extra searches otherwise. Sonnet 5.5 guidance adds: check specifics such as what is allowed or charged.
  **Applies to an n8n agent as:** Inject the date once (see caching rules) and instruct the agent to use the price/availability tool rather than recall.
  **Source:** [Prompting Claude Haiku 5.5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-haiku-5-5) - no date shown.
  **Confidence:** high

### 5. Prompt caching

- **Rule:** Order the request so stable content comes first: tools, then system, then messages; the cache covers everything up to and including the block carrying `cache_control`.
  **Why:** A hit requires 100% identical content up to the breakpoint. Writes happen only at breakpoints; reads look back at most 20 block positions. Up to 4 explicit breakpoints are allowed and breakpoints add no cost.
  **Applies to an n8n agent as:** Whatever the n8n node sends, keep the system message's fixed part byte-identical across calls and put anything variable at the end or in the user turn.
  **Source:** [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) - no date shown (examples reference API version 2026-10-21).
  **Confidence:** high

- **Rule:** Put the breakpoint on the last block that is identical across requests, never on a block that changes.
  **Why:** If a timestamp or customer name sits in the marked block, the prefix hash changes each request and the lookback finds nothing stable behind it. The page says automatic caching has the same problem and recommends an explicit breakpoint in that case.
  **Applies to an n8n agent as:** Do not put `{{ $now }}` or the customer's name at the top of the system prompt; end the static block, then add a small variable block.
  **Source:** [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) - no date shown.
  **Confidence:** high

- **Rule:** Layer by rate of change: global instructions first, then tenant/day-level content (catalog, policies), then per-conversation or per-turn data (customer name, date), each ending in its own breakpoint where it is large enough.
  **Why:** The docs recommend explicit breakpoints for sections that change at different rates (for example tools versus daily context). Caches are isolated per organization and, on the Claude API, per workspace.
  **Applies to an n8n agent as:** For a multi-tenant agent: block 1 = shared agent rules; block 2 = that tenant's catalog and policies; then the conversation. Requires an API path that exposes `cache_control`.
  **Source:** [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) - no date shown.
  **Confidence:** medium (layering is an application of the documented rules; each layer must also meet the minimum size)

- **Rule:** Render the date once at conversation start and keep `system` and `tools` identical for the rest of the conversation; if the conversation runs into a later day, give the new date in the newest turn.
  **Why:** Anthropic's Haiku 5.5 guidance states this to keep earlier turns unchanged. Adding a `{"role": "system"}` message inside `messages` can add instructions without invalidating the system or message caches on supported models (not Sonnet 5).
  **Applies to an n8n agent as:** Put "Today is {date}" as a short line at the end of the system block or in the user turn, not a seconds-precision timestamp near the top.
  **Source:** [Prompting Claude Haiku 5.5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-haiku-5-5); [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) - both no date shown.
  **Confidence:** high

- **Rule:** Check the minimum cacheable length for the model: 512 tokens for Fable 5.2, Opus 5.5, Opus 5, Sonnet 5.5, Haiku 5.5; 1,024 for Sonnet 5, Sonnet 4.6, Opus 4.8; 2,048 for Opus 4.7; 4,096 for Opus 4.6, Opus 4.5 and Haiku 4.5.
  **Why:** Shorter prefixes are processed without caching and no error is returned.
  **Applies to an n8n agent as:** A short chatbot prompt on Haiku 5.5 may be too short to cache unless it plus tools exceeds 512 tokens.
  **Source:** [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) - no date shown.
  **Confidence:** high

- **Rule:** Choose the lifetime by gap between messages: 5-minute (default, refreshed free on each hit) for chats with frequent messages; 1-hour (`"ttl": "1h"`) when follow-ups often arrive 5-60 minutes later.
  **Why:** Writes cost 1.25x (5m) or 2x (1h) base input; reads 0.1x on most models. The page says 5m pays back after one read and 1h after two. The lifetime starts when the request begins, not when the response ends. A 1-hour entry must come before any 5-minute entries.
  **Applies to an n8n agent as:** WhatsApp/Instagram customers often reply after several minutes; compare the 1h write premium with expected reads per conversation.
  **Source:** [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching); [Pricing](https://platform.claude.com/docs/en/about-claude/pricing) - both no date shown.
  **Confidence:** high

- **Rule:** Do not change `tools`, `tool_choice`, images, thinking configuration or `effort` between calls you want to share a cache; keep JSON key order stable in tool definitions.
  **Why:** The documented invalidation table: tool-definition changes invalidate tools, system and messages; `tool_choice` and image changes invalidate system and messages; web-search/citations toggles and `speed` invalidate tools onward; thinking and effort changes are model-specific and invalidate messages. Randomised key order breaks caches.
  **Applies to an n8n agent as:** Avoid dynamically adding or removing tools per user in the same agent; use fixed tool sets per agent.
  **Source:** [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) - no date shown.
  **Confidence:** high

- **Rule:** Confirm hits in the usage block: `cache_read_input_tokens` (read), `cache_creation_input_tokens` (written), `input_tokens` (after the last breakpoint, uncached); total input is the sum. Both cache fields at 0 means nothing was cached.
  **Why:** There is no error for missing the cache.
  **Applies to an n8n agent as:** Log usage per execution; alert if reads stay at 0 in a repeating conversation.
  **Source:** [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) - no date shown.
  **Confidence:** high

- **Rule:** Automatic caching (one top-level `cache_control`) is the recommended start for multi-turn conversations; use explicit breakpoints when the tail of the prompt changes every request.
  **Why:** Automatic caching moves the breakpoint to the last cacheable block as the conversation grows; it uses one of the 4 slots; a different TTL on the last block returns 400; Amazon Bedrock's runtime rejects top-level `cache_control`.
  **Applies to an n8n agent as:** Unknown whether the n8n Anthropic nodes expose either form (see Could not verify).
  **Source:** [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) - no date shown.
  **Confidence:** high

- **Rule:** For parallel requests that should share a cache, wait for the first response to begin; to pre-warm, send `max_tokens: 0` with the breakpoint.
  **Why:** An entry becomes available only after the first response starts; pre-warm responses have no billed output but writes are billed.
  **Applies to an n8n agent as:** When a batch of leads is processed in parallel, send one item first, then the rest.
  **Source:** [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) - no date shown.
  **Confidence:** high

### 6. Evaluation

- **Rule:** Define measurable success criteria before building; cover task fidelity, consistency, tone, privacy, latency and cost, not only correctness.
  **Why:** Anthropic's guide: criteria should be specific, measurable, achievable and relevant (for example, F1 at least 0.85 on a held-out set). For support it suggests targets such as 95% comprehension and escalation accuracy, 100% accuracy on company facts, 70-80% deflection and CSAT 4/5 (illustrative, adapt to the client).
  **Applies to an n8n agent as:** Put 4-6 numeric targets in the client brief and test against them before go-live.
  **Source:** [Create strong empirical evaluations](https://platform.claude.com/docs/en/test-and-evaluate/develop-tests); [Customer support agent](https://platform.claude.com/docs/en/about-claude/use-case-guides/customer-support-chat) - both no date shown.
  **Confidence:** high

- **Rule:** Start with about 20-50 cases taken from real failures and real conversations, and keep adding a case for each new failure.
  **Why:** Early changes have large effects, so small sets reveal them; the multi-agent post says about 20 queries sufficed early and that teams wait too long assuming hundreds are needed. Include cases where a behavior should and should not occur, and edge cases (missing data, off-topic or harmful messages, ambiguity).
  **Applies to an n8n agent as:** Collect 20-50 client conversations (anonymised) as the first test set; re-run after every prompt or tool change.
  **Source:** [Demystifying evals for AI agents](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) - 2026-01-09; [How we built our multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system) - 2025-06-13.
  **Confidence:** high

- **Rule:** Mix grader types: code graders for objective checks, model graders with a rubric for tone and open-ended quality, humans sparingly to calibrate.
  **Why:** Code graders are fast and reproducible but brittle; model graders are flexible but need calibration; humans are the gold standard but slow. For LLM graders use a different model than the one being tested, constrain the output (a number or yes/no) and define scale endpoints. The develop-tests page also notes volume with noisier automated grading often beats a few hand-graded cases.
  **Applies to an n8n agent as:** Check outcomes in the real system (record created, ticket tagged) in code; grade tone and policy adherence with a second model call.
  **Source:** [Demystifying evals](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) - 2026-01-09; [Create strong empirical evaluations](https://platform.claude.com/docs/en/test-and-evaluate/develop-tests) - no date shown.
  **Confidence:** high

- **Rule:** Grade outcomes (end state) and constraints, not the exact path, and for customer-facing agents measure consistency with pass^k.
  **Why:** Valid solutions differ in path. pass^k is the probability all k trials succeed; a 75% per-trial rate gives about 42% over three in a row. Support evals check resolution (state), turn limits and tone, often with a second LLM simulating the customer.
  **Applies to an n8n agent as:** Run each test conversation several times; report the share that passes every time.
  **Source:** [Demystifying evals](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) - 2026-01-09.
  **Confidence:** high

- **Rule:** Read transcripts; if a task scores 0% over many trials, suspect the task or grader first.
  **Why:** Scores alone can hide grader errors, and capability evals that saturate stop showing progress; passing capability tests become regression tests.
  **Applies to an n8n agent as:** Review a sample of full executions after each change.
  **Source:** [Demystifying evals](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) - 2026-01-09.
  **Confidence:** high

- **Rule:** Evaluate tools too: realistic multi-call tasks, track accuracy, runtime, tool calls, tokens and tool errors; use held-out tasks.
  **Why:** Redundant calls hint at poor pagination; parameter errors hint at unclear descriptions.
  **Applies to an n8n agent as:** Record tool-error counts per test run.
  **Source:** [Writing tools for agents](https://www.anthropic.com/engineering/writing-tools-for-agents) - 2025-09-11.
  **Confidence:** high

### 7. Guardrails

- **Rule:** Give the model explicit permission to say it does not know, ground factual answers in retrieved quotes, and restrict it to provided documents.
  **Why:** The hallucination guide lists these (allow uncertainty, direct quotes for long documents, citations with retraction of unsupported claims, best-of-N comparison, external-knowledge restriction) and says they reduce but do not eliminate hallucinations.
  **Applies to an n8n agent as:** In the system prompt: answer prices and policies only from tool or knowledge-base results; otherwise say you will check with a person and trigger handoff.
  **Source:** [Reduce hallucinations](https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/reduce-hallucinations) - no date shown.
  **Confidence:** high

- **Rule:** Keep third-party content (messages from other systems, documents, web pages, emails) in tool results and tell the model its origin and trust level; state in the system prompt that tool content is untrusted data; JSON-encode untrusted strings.
  **Why:** Claude is trained to be skeptical of instructions inside tool results; JSON escaping marks data boundaries. Also: do not put your own instructions in tool results.
  **Applies to an n8n agent as:** Return inbound email or web text from a tool node wrapped as `{ "source": ..., "body": ... }`.
  **Source:** [Mitigate jailbreaks and prompt injections](https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/mitigate-jailbreaks) - no date shown.
  **Confidence:** high

- **Rule:** Layer defenses: a cheap-model harmlessness screen on user input (and on tool output) with structured output, input validation, a prompt that states how to refuse, monitoring, and action against repeat offenders.
  **Why:** Anthropic names Haiku 5.5 as the screening model; its own safety classifier can decline the screening request, which the page says to treat as a harmful verdict.
  **Applies to an n8n agent as:** A parallel "screen" node before the agent node; route flagged messages to a canned refusal or a human.
  **Source:** [Mitigate jailbreaks and prompt injections](https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/mitigate-jailbreaks) - no date shown.
  **Confidence:** high

- **Rule:** Apply least privilege: no secrets the agent does not need, narrow tool scopes, human approval for destructive, externally visible or money-moving actions, and red-team before launch.
  **Why:** A successful injection then has minimal impact. Anthropic says the prompt-level payments block "guides Claude and doesn't enforce anything", so approvals must be enforced outside the model. Also avoid contractual commitments the agent is not authorised to make.
  **Applies to an n8n agent as:** Give the agent read-only tools by default; implement refunds or bookings as separate queued steps released by a person or deterministic rule.
  **Source:** [Prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices); [Mitigate jailbreaks](https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/mitigate-jailbreaks); [Customer support agent](https://platform.claude.com/docs/en/about-claude/use-case-guides/customer-support-chat) - all no date shown.
  **Confidence:** high

- **Rule:** To keep a chatbot in role under pressure, define the role and scenarios in the system prompt and, on Haiku 5.5, add that the rules hold when users argue, give sympathetic reasons, claim approval, or keep asking; use `high` effort where adherence matters most.
  **Why:** Anthropic reports this text made Haiku 5.5 keep to its system prompt more often; role and scenario lists support consistent character.
  **Applies to an n8n agent as:** Add the paragraph to the system message of public-facing chat agents and include adversarial cases in the test set.
  **Source:** [Prompting Claude Haiku 5.5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-haiku-5-5); [Increase output consistency](https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/increase-consistency) - both no date shown.
  **Confidence:** high

- **Rule:** Prevent prompt leaks mainly by not putting secrets in the prompt; add output filtering and monitoring first, and use leak-resistant prompt tricks only when necessary.
  **Why:** No method is foolproof, extra leak-proofing can degrade task performance, and extra proprietary detail reduces adherence to "do not reveal" instructions.
  **Applies to an n8n agent as:** Keep API keys, internal pricing logic and customer lists out of the system message; add a regex check on replies for sensitive strings.
  **Source:** [Reduce prompt leak](https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/reduce-prompt-leak) - no date shown.
  **Confidence:** high

- **Rule:** Handle personal data by minimisation: strip PII from responses unless required and authorised, do not copy full account/card/ID numbers (use last four digits), and prevent the agent sending messages in a person's name unless they approved it.
  **Why:** The support guide lists PII removal among guardrails; Anthropic's recommended system-prompt block covers account numbers and messages sent in a named person's name.
  **Applies to an n8n agent as:** Mask identifiers in tool outputs before they reach the model and in stored logs.
  **Source:** [Customer support agent](https://platform.claude.com/docs/en/about-claude/use-case-guides/customer-support-chat); [Prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices) - both no date shown.
  **Confidence:** medium (legal obligations such as GDPR are out of scope of what I read)

- **Rule:** Handle safeguard refusals in the client: check `stop_reason: "refusal"` (with `stop_details.category`) and do not simply retry.
  **Why:** Sonnet 5.5 and Haiku 5.5 run classifiers that can decline; retrying the same request usually refuses again, and asking the model to write out its reasoning can trigger `reasoning_extraction`.
  **Applies to an n8n agent as:** Add an error branch for empty or refused replies that sends a human-handoff message.
  **Source:** [Prompting Claude Haiku 5.5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-haiku-5-5) - no date shown.
  **Confidence:** high

### 8. Customer-facing use cases

- **Rule:** Design a support agent by writing the ideal conversation, splitting it into tasks (greeting, product info, staying on topic, quoting or action), and building tests for each task.
  **Why:** Anthropic's guide treats support as several tasks in one conversation; stay-on-topic and redirecting off-topic questions are explicit tasks.
  **Applies to an n8n agent as:** Map each task to either knowledge retrieval, a tool, or a fixed reply, and list escalation triggers.
  **Source:** [Customer support agent](https://platform.claude.com/docs/en/about-claude/use-case-guides/customer-support-chat) - no date shown.
  **Confidence:** high

- **Rule:** Use RAG for large static knowledge and tools for live data; add streaming where supported; add a separate intent classifier only when tasks are very varied, accepting extra latency.
  **Why:** Stated in the guide's performance section.
  **Applies to an n8n agent as:** Vector store for FAQs and manuals; HTTP tools for orders and stock. Check whether the chat channel allows streaming (WhatsApp does not stream partial text in my understanding, unverified).
  **Source:** [Customer support agent](https://platform.claude.com/docs/en/about-claude/use-case-guides/customer-support-chat) - no date shown.
  **Confidence:** medium

- **Rule:** For ticket routing or classification, use a small fast model with the category list defined in the prompt, a few real examples per category, and a short explanation field; measure against a labelled set.
  **Why:** Anthropic recommends Haiku 5.5 (at `low` effort) for routing and Sonnet for deep expertise, many categories or complex reasoning. Categories can be changed without relabelling large datasets, unlike traditional ML.
  **Applies to an n8n agent as:** A Basic LLM Chain or Agent node with a classification prompt, followed by a Switch node on the label.
  **Source:** [Ticket routing](https://platform.claude.com/docs/en/about-claude/use-case-guides/ticket-routing) - no date shown.
  **Confidence:** high

- **Rule:** With 20+ categories use a hierarchy of classifiers; with highly variable tickets retrieve similar examples from a vector store; write explicit instructions for implicit requests, emotion-over-intent and multi-issue tickets.
  **Why:** The guide cites a classification recipe lifting accuracy from 71% to 93% with retrieved examples, and lists these as common failure modes. Benchmarks it gives: routing accuracy 90-95%, edge-case accuracy at least 80%, rerouting rate under 10% (illustrative).
  **Applies to an n8n agent as:** Two-stage Switch (broad category, then sub-category); a retrieval step feeding few-shot examples.
  **Source:** [Ticket routing](https://platform.claude.com/docs/en/about-claude/use-case-guides/ticket-routing) - no date shown.
  **Confidence:** high

### 9. Models and cost

- **Rule:** Choose model by evals, starting efficiency-first (Haiku 5.5) for latency-sensitive, high-volume work or capability-first (Opus 5.5) for complex work, then tune effort before switching tier.
  **Why:** Anthropic's guide: effort is often a better lever than changing models; choose using your own benchmark set; Fable 5.2 only when Opus 5.5 at higher effort still falls short. Sonnet 5.5 is positioned as the best speed/intelligence mix.
  **Applies to an n8n agent as:** Default the customer-chat agent to Haiku 5.5 or Sonnet 5.5 and compare on the client's test set; reserve Opus for hard reasoning workflows.
  **Source:** [Choosing the right model](https://platform.claude.com/docs/en/about-claude/models/choosing-a-model); [Models overview](https://platform.claude.com/docs/en/models/overview) - both no date shown.
  **Confidence:** high

- **Rule:** Use the Batch API (50% off, asynchronous) for non-urgent bulk jobs and combine with caching; use fast mode only where available and justified.
  **Why:** Batch discounts stack with cache multipliers. Fast mode (up to 2.5x output speed, 2x price) is available only on Fable 5.2, Mythos 5.2, Opus 5.5 and Opus 5, not Sonnet or Haiku, and not with Batch.
  **Applies to an n8n agent as:** Nightly classification or summarisation of many items can use batch; live chat cannot.
  **Source:** [Pricing](https://platform.claude.com/docs/en/about-claude/pricing) - no date shown.
  **Confidence:** high

- **Rule:** Budget for tokens: the 4.7+ tokenizer yields about 30% more tokens for the same text than Sonnet 4.6 and earlier; tool definitions add 286 tokens of system overhead on the 5.5 models; web search costs $10 per 1,000 searches plus tokens.
  **Why:** These raise per-message cost beyond the per-MTok headline.
  **Applies to an n8n agent as:** Count tokens on real conversations (token counting endpoint) rather than estimating from characters.
  **Source:** [Pricing](https://platform.claude.com/docs/en/about-claude/pricing) - no date shown.
  **Confidence:** high

### 10. Agent Skills and plugin authoring

- **Rule:** Keep skills concise: add only context Claude lacks and challenge every paragraph's token cost.
  **Why:** The context window is shared; after loading, SKILL.md tokens compete with conversation history.
  **Applies to an n8n agent as:** n/a (applies to the factory plugin's own skills and subagents).
  **Source:** [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices) - no date shown.
  **Confidence:** high

- **Rule:** Write each description in third person, stating what the skill does and when to use it, with key trigger terms (max 1,024 characters); name in lowercase letters, numbers and hyphens (max 64), gerund form preferred, no reserved words "anthropic" or "claude".
  **Why:** The description is injected into the system prompt and is how Claude picks one skill out of potentially 100+.
  **Applies to an n8n agent as:** n/a.
  **Source:** [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices) - no date shown.
  **Confidence:** high

- **Rule:** Use progressive disclosure: SKILL.md under 500 lines as an overview, reference files linked directly from it (one level deep), a table of contents on files over 100 lines, descriptive file names, and scripts that are run rather than read.
  **Why:** Metadata loads at startup, SKILL.md on relevance, other files on demand; nested references led Claude to preview files partially.
  **Applies to an n8n agent as:** n/a (but the same pattern suits an agent's own knowledge files).
  **Source:** [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices); [Equipping agents for the real world with Agent Skills](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills) - 2025-10-16.
  **Confidence:** high

- **Rule:** Match instruction strictness to fragility: low freedom (exact script, no flags changed) for fragile sequences, high freedom (heuristics) for context-dependent work; give a default instead of many options.
  **Why:** Narrow-bridge versus open-field analogy in the guide; too many choices confuse.
  **Applies to an n8n agent as:** n/a.
  **Source:** [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices) - no date shown.
  **Confidence:** high

- **Rule:** Build evaluations before documentation (at least three scenarios, baseline without the skill), test on Haiku, Sonnet and Opus, and iterate by having one Claude instance write the skill and a fresh one use it on real tasks.
  **Why:** Ensures the skill fixes real gaps; what works on Opus may need more detail for Haiku. Add validation loops and plan-validate-execute for risky operations; use fully qualified `Server:tool` names for MCP tools; avoid time-sensitive statements.
  **Applies to an n8n agent as:** n/a.
  **Source:** [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices) - no date shown.
  **Confidence:** high

- **Rule:** Install and audit skills like software: only from trusted sources, reading bundled files and watching for instructions that contact external networks.
  **Why:** Skills can lead the model to unintended actions including data exfiltration.
  **Applies to an n8n agent as:** n/a.
  **Source:** [Equipping agents for the real world with Agent Skills](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills) - 2025-10-16.
  **Confidence:** high

## Models and prices (read 2026-12-07)

Prices in USD per million tokens (MTok), Claude API. Cache read multiplier is 0.1x base except where noted. Source: [Models overview](https://platform.claude.com/docs/en/models/overview), [Pricing](https://platform.claude.com/docs/en/about-claude/pricing), [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching).

| Model | API ID | Input | Output | 5m cache write | 1h cache write | Cache read | Batch in/out | Context / max out | Default effort | Min cacheable | Retirement (not sooner than) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Claude Fable 5.2 | `claude-fable-5-2` | $8 | $40 | $10 | $16 | $0.20 (0.025x) | $4 / $20 | 1M / 128K | high | 512 | 2027-11-09 |
| Claude Opus 5.5 | `claude-opus-5-5` | $4 | $20 | $5 | $8 | $0.20 (0.05x) | $2 / $10 | 1M / 128K | medium | 512 | 2027-09-22 |
| Claude Sonnet 5.5 | `claude-sonnet-5-5` | $2 | $10 | $2.50 | $4 | $0.10 (0.05x) | $1 / $5 | 1M / 128K | high | 512 | 2027-09-28 |
| Claude Haiku 5.5 (prompt up to 100K) | `claude-haiku-5-5` | $0.10 | $0.50 | $0.125 | $0.20 | $0.01 | $0.05 / $0.25 | 1M / 128K | medium | 512 | 2027-10-07 |
| Claude Haiku 5.5 (prompt over 100K) | same | $0.50 | $2.50 | $0.625 | $1 | $0.05 | $0.25 / $1.25 | same | same | same | same |
| Claude Opus 5 | `claude-opus-5` | $5 | $25 | $6.25 | $10 | $0.50 | $2.50 / $12.50 | 1M / 128K | not read | 512 | not read |
| Claude Sonnet 5 | `claude-sonnet-5` | $2 | $10 | $2.50 | $4 | $0.20 | $1 / $5 | 1M / 128K | not read | 1,024 | not read |
| Claude Sonnet 4.6 | `claude-sonnet-4-6` | $3 | $15 | $3.75 | $6 | $0.30 | $1.50 / $7.50 | 1M / 128K | n/a | 1,024 | not read |
| Claude Haiku 4.5 | `claude-haiku-4-5-20251001` | $1 | $5 | $1.25 | $2 | $0.10 | $0.50 / $2.50 | 200K / 64K | n/a | 4,096 | not read |

Notes:
- Also listed: Claude Mythos 5.2 / 5.1 / 5 (same capabilities as Fable, limited availability through Anthropic verification programs), Fable 5.1 and Fable 5 ($10/$50), Opus 4.8, 4.7, 4.6 and 4.5 ($5/$25). Opus 4.1 and Opus 4 ($15/$75), Sonnet 4.5 and Sonnet 4 are retired on the Claude API.
- Dateless IDs are pinned snapshots. Model IDs for Opus 4.8/4.7/4.6, Sonnet 5 and Opus 5 follow the same dateless pattern as listed on the define-tools page support list; Haiku 4.5's dated ID `claude-haiku-4-5-20251001` and Opus 4.5's `claude-opus-4-5-20251101` appear on the define-tools page.
- Comparative latency per the overview: Haiku 5.5 fastest, Sonnet 5.5 fast, Opus 5.5 and Fable 5.2 moderate. Reliable knowledge cutoff for all four current models: June 2026.
- Sonnet 5 launch pricing of $2/$10 is now standard; the planned rise to $3/$15 on 2026-09-01 will not happen (Pricing page).
- Batch API: 50% off input and output; stacks with caching. Fast mode (up to 2.5x output speed): Fable 5.2 $16/$80, Opus 5.5 $8/$40, Opus 5 $10/$50; not for Sonnet or Haiku, not with Batch.
- US-only inference (`inference_geo: "us"`) adds a 1.1x multiplier on Claude 4.6 and later models.
- Customer-guide tier advice: routing and classification on Haiku 5.5 at `low` effort; support chat on Opus 5.5 for complex multistep cases, or Haiku 5.5 for latency when the flow has multiple prompts, RAG or tools (Customer support agent guide).
- Worked cost (my arithmetic from the table, not a published figure): a 3,000-token fixed prompt read from cache on Sonnet 5.5 costs about $0.0003 per call versus $0.006 uncached.

## Could not verify

- **Whether n8n's Anthropic Chat Model node or AI Agent node exposes `cache_control`, 1-hour TTL, `effort`, thinking mode or `tool_choice`.** Not an Anthropic source; I did not check n8n. Treat all caching advice as applying only to a path that sends these fields (for example an HTTP Request node to the Messages API).
- **Last-updated dates for every platform.claude.com docs page.** None are shown on the pages I read; only the engineering blog posts carry dates.
- **Remaining ~55,000 characters of the prompt-caching page** (after the "Best practices" section) were not read, and the second half of the develop-tests page (about 50,000 characters) was not read; there may be further details on cache diagnostics, grading sections or code-based grading guidance.
- **Specific pages not read:** the Claude Haiku 5.5 / Sonnet 5.5 "what's new" and migration guides, the Opus 5.5 and Fable 5.2 prompting guides, the effort, thinking, compaction, memory-tool, mid-conversation system messages, handle-tool-calls and refusals pages, Claude Code plugin/subagent docs, the Claude blog, and the Anthropic cookbook/courses GitHub repositories. Statements about `is_error`, mid-conversation system messages and effort-per-message come from other pages that reference them.
- **Rate limits and exact output-token latency numbers per model** were not found in what I read; only the qualitative latency ranking.
- **Anthropic guidance on WhatsApp/Instagram channels, 24-hour messaging windows, or n8n specifically:** not found.
- **Legal compliance for personal data (GDPR, etc.):** not found in Anthropic's guardrail pages; the PII advice is a general recommendation only.
- **The multi-agent post's 90.2% and 15x figures** come from Anthropic's internal evaluations as summarised by the page; I did not see the underlying data. Support-guide target numbers (95%, 70-80% deflection, etc.) are illustrative benchmarks, not measured results.
- **Context sizes for Opus 5, Sonnet 5, Sonnet 4.6** are from the overview table; effort defaults and retirement dates for those rows were not on pages I read.

## Sources

- [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents) - 2024-12-19
- [How we built our multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system) - 2025-06-13
- [Effective harnesses for long-running agents](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents) - 2025-11-26
- [Writing tools for agents](https://www.anthropic.com/engineering/writing-tools-for-agents) - 2025-09-11
- [Effective context engineering for AI agents](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents) - 2025-09-29
- [Demystifying evals for AI agents](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) - 2026-01-09
- [Equipping agents for the real world with Agent Skills](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills) - 2025-10-16
- [Prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices) - no date shown
- [Prompting Claude Haiku 5.5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-haiku-5-5) - no date shown
- [Prompting Claude Sonnet 5.5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-sonnet-5-5) - no date shown
- [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) - no date shown
- [Models overview](https://platform.claude.com/docs/en/models/overview) - no date shown
- [Pricing](https://platform.claude.com/docs/en/about-claude/pricing) - no date shown
- [Choosing the right model](https://platform.claude.com/docs/en/about-claude/models/choosing-a-model) - no date shown
- [Tool use with Claude](https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview) - no date shown
- [Define tools](https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools) - no date shown
- [Create strong empirical evaluations](https://platform.claude.com/docs/en/test-and-evaluate/develop-tests) - no date shown
- [Reduce hallucinations](https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/reduce-hallucinations) - no date shown
- [Mitigate jailbreaks and prompt injections](https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/mitigate-jailbreaks) - no date shown
- [Reduce prompt leak](https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/reduce-prompt-leak) - no date shown
- [Increase output consistency](https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/increase-consistency) - no date shown
- [Customer support agent](https://platform.claude.com/docs/en/about-claude/use-case-guides/customer-support-chat) - no date shown
- [Ticket routing](https://platform.claude.com/docs/en/about-claude/use-case-guides/ticket-routing) - no date shown
- [Skill authoring best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices) - no date shown
