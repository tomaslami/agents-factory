# n8n: agent building blocks

Researched 2026-12-07. Scope: what n8n itself publishes (docs.n8n.io, blog.n8n.io, n8n GitHub source, release notes) about the building blocks of AI agents: AI Agent node, chat models (Anthropic focus), memory, tools, output parsers and dedicated AI nodes, RAG, multi-agent patterns, Evaluations, and n8n's own best-practice lists. Production/operations topics (error handling, webhooks, deployment, security, canvas organization) are excluded. Docs pages rarely show a date; "no date shown" means the page was read on 2026-12-07 and displayed none. Docs were recently restructured (new /build/integrate-ai/ paths; old /advanced-ai/ paths partly redirect). Community forum posts are used only for pitfalls and are labelled as such. Some page summaries were produced by a fetch tool that condenses pages, so wording of node options should be re-checked in the editor before it is hard-coded into plugin templates.

## Key takeaways

- **Prompt caching IS exposed natively** on the Anthropic Chat Model sub-node (node version 1.6, default in current source): option **Prompt Caching** = Disabled (default) / 5 Minutes / 1 Hour. It sets a single request-level `cache_control: {type: ephemeral, ttl}`; there are no per-block markers. Community reports (n8n 2.45.4) say the breakpoint lands after the user message, so a changing user message means the system prompt and tools are not read back from cache. Treat caching as unproven for tool loops; measure cache read/write tokens.
- Before this option existed, the common workaround was pointing the Anthropic credential Base URL at a proxy (e.g. a Cloudflare Worker) that injects `cache_control`; community only, unofficial.
- The AI Agent node is now always a **Tools Agent** (agent-type setting deprecated in 1.82.0; v1 removed in n8n 3.0). Current default node version is 3.1. At least one tool must be connected.
- Agent options that matter: System Message, Max Iterations (default 10), Return Intermediate Steps, Enable Streaming (needs a streaming-capable trigger), fallback model (Enable Fallback Model), Require Specific Output Format (only three parsers), Batch Processing (documented on AI Agent Tool; not confirmed on the root Agent page).
- Anthropic Chat Model v1.5+ replaced "Enable Thinking" with **Thinking Mode** (Disabled / Adaptive (Recommended) / Manual (Deprecated)) plus an **Effort** setting; with thinking on, Temperature/Top K/Top P are hidden and not sent.
- **Simple Memory must not be used in active production workflows under queue mode** (calls may hit different workers). Simple Vector Store is development-only (in-memory, lost on restart, global keys).
- Token usage is not returned on the Agent's output; it sits on the Chat Model sub-node's run data in the execution. n8n's own blog points to external tools (LangSmith, LangFuse) for token/cost analysis; no built-in cost dashboard was found.
- **Human review of tool calls** is native (Tools panel > Human review; n8n 2.6, 2026-01-26): the workflow pauses until a person approves or denies; channels include Slack, n8n Chat, Teams, Gmail, Telegram, Discord, WhatsApp, Google Chat, Outlook. The system prompt must tell the agent how to react to a denial.
- n8n's own guidance: use AI only where ambiguity exists; keep validation, routing and business rules in deterministic nodes; use Switch for rule-based routing and agent routing only for genuinely ambiguous input; keep each agent's toolset small and tool descriptions specific.
- Multi-agent in n8n = **AI Agent Tool** (sub-agent as tool) or **Call n8n Workflow Tool** (sub-workflow as tool). Sub-agents do not share memory; multi-agent can cost 10-20x tokens of one agent (n8n blog).
- Evaluations: **light** (pre-production, small dataset, eyeball) vs **metric-based** (post-deployment, numeric metrics). Light evals are on all Cloud plans and registered self-hosted Community+; metric-based needs Cloud Pro/Enterprise or self-hosted Enterprise (Starter and registered Community: one workflow).
- Evaluations can be run programmatically via the public API (`POST /workflows/{id}/test-runs`, scopes `testRun:create` + `workflow:execute`), per the current API docs; older community posts said this was impossible, so verify on the target instance (API keys made before 2.30 may lack scopes - community/search claim, unverified on a docs page).
- A separate, newer product, **n8n Agents / Agent Builder** (Preview; blog 2026-09-25), has built-in memory, sessions, channels, approvals, sub-agents. It is not the AI Agent node and is not supported in queue mode. A plugin building through the MCP server should default to the AI Agent node unless the client wants this.
- Dedicated nodes (Text Classifier, Information Extractor, Sentiment Analysis, Guardrails, Basic LLM Chain) exist so single-step jobs do not need an agent; Basic LLM Chain has no memory or tools.
- RAG: ingest with Default Data Loader + text splitter + embeddings into a vector store; query either directly (Get Many) or as an agent tool (retrieve-as-tool modes). Rerank Results needs a reranker sub-node (Reranker Cohere is documented).
- Sub-node expressions always resolve against the first input item; this affects every tool, parser and memory sub-node and is a recurring pitfall.

## Practices

### AI Agent node

- **Rule:** Always build with the AI Agent node as a Tools Agent and connect a chat model plus at least one tool.
  **Why:** The agent-type selector was deprecated in n8n 1.82.0; every agent now behaves as a Tools Agent. Node v1 will be removed in n8n 3.0. Source defaults to node version 3.1 (v1-1.9 and 2-2.3 run the older implementation).
  **How in n8n:** AI Agent node, sub-node connectors Chat Model / Memory / Tool / Output Parser. Prompt = "Connected Chat Trigger Node" (reads `chatInput`) or "Define below".
  **Source:** [AI Agent node](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.agent/) - n8n docs, no date shown; [Agent.node.ts](https://github.com/n8n-io/n8n/blob/master/packages/@n8n/nodes-langchain/nodes/agents/Agent/Agent.node.ts) - n8n GitHub, master as read 2026-12-07.
  **Confidence:** high

- **Rule:** Set the options deliberately: System Message, Max Iterations, Return Intermediate Steps, Enable Streaming, Automatically Passthrough Binary Images.
  **Why:** System Message steers decisions. Max Iterations caps model runs (default 10) so a confused agent cannot loop. Return Intermediate Steps adds an `intermediateSteps` field, needed for debugging and for evaluating whether a tool ran. Streaming is on by default but works only with a streaming-capable trigger.
  **How in n8n:** Agent node > Options. Streaming needs Chat Trigger (Response Mode "Streaming") or a Webhook set to Streaming response. Tracing Metadata adds key-value pairs for LangSmith-style filtering.
  **Source:** [Tools Agent](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.agent/tools-agent/) - n8n docs, no date shown.
  **Confidence:** high

- **Rule:** Use a fallback model for agents that must stay up, and a structured output format only through the three supported parsers.
  **Why:** Fallback retries on a second model if the first call fails. With Require Specific Output Format on, only Auto-fixing, Item List or Structured Output parsers are accepted.
  **How in n8n:** "Enable Fallback Model" toggle (documented on the AI Agent Tool page; Agent source confirms fallback via a second model input) and "Require Specific Output Format" toggle; both force you to connect the extra sub-node or the configuration is incomplete.
  **Source:** [AI Agent Tool](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.toolaiagent/) - n8n docs, no date shown; Agent.node.ts (above).
  **Confidence:** medium (fallback and batching were documented on the AI Agent Tool page; the root Agent docs page I read did not list them)

- **Rule:** Use Batch Processing (Batch Size, Delay Between Batches in ms) when many items hit the agent against rate-limited providers.
  **Why:** Rate-limits the parallel calls. Parallel batches can scramble log order.
  **How in n8n:** Option "Batch Processing" on AI Agent Tool; check the root Agent node for the same option.
  **Source:** [AI Agent Tool](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.toolaiagent/) - n8n docs, no date shown.
  **Confidence:** medium

- **Rule:** Fix known Agent errors by checking prompt inputs: null `chatInput`, missing Chat Model, "No prompt specified".
  **Why:** Documented causes: null in Prompt gives "400 Invalid value for 'content'"; "No prompt specified" means the prompt is expected from a Chat Trigger; old Simple Memory (formerly Window Buffer Memory) errors until re-added.
  **How in n8n:** Switch Prompt from "Connected Chat Trigger Node" to "Define below" when no Chat Trigger feeds the agent; delete and re-add Simple Memory.
  **Source:** [AI Agent common issues](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.agent/common-issues/) - n8n docs, no date shown.
  **Confidence:** high

- **Rule:** Add per-tool approval for risky actions instead of relying on prompt instructions.
  **Why:** n8n's blog says enforced approval is more reliable than prompt-based safeguards; the agent builder release notes (2.40) also let sensitive tools require approval.
  **How in n8n:** See Human review below.
  **Source:** [Production AI Playbook: Human Oversight](https://blog.n8n.io/production-ai-playbook-human-oversight/) - n8n blog, 2026-03-09.
  **Confidence:** medium (vendor blog)

### Chat models and Anthropic

- **Rule:** Pick the Anthropic Chat Model node version and options knowing which settings apply: Maximum Number of Tokens (default 4096), Sampling Temperature (0.7), Top K, Top P, Thinking, Prompt Caching, Stream Responses.
  **Why:** Per the node source: v1.6+ defaults to `claude-sonnet-5`, v1.4-1.5 to `claude-sonnet-4-6`, v1.3 to `claude-sonnet-4-5-20250929`. Temperature/Top K/Top P are passed only to models that accept them and are silently dropped otherwise (and hidden when thinking is on). The published docs page for this node is stale (lists "Claude" and "Claude Instant", omits thinking), so the node source is the better reference.
  **How in n8n:** Anthropic Chat Model > Model (resource locator, list or ID) > Options. v1-1.4: "Enable Thinking" + "Thinking Budget (Tokens)" (default 1024). v1.5+: "Thinking Mode" = Disabled / Adaptive (Recommended) / Manual (Deprecated); "Effort" (Low/Medium/High; Opus also X-High and Max) in Adaptive; budget only in Manual. Manual mode on `claude-opus-4-7*` errors before any request.
  **Source:** [LmChatAnthropic.node.ts](https://github.com/n8n-io/n8n/blob/master/packages/@n8n/nodes-langchain/nodes/llms/LMChatAnthropic/LmChatAnthropic.node.ts) - n8n GitHub, master as read 2026-12-07; [Anthropic Chat Model](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.lmchatanthropic/) - n8n docs, no date shown.
  **Confidence:** medium-high (source read through a summarizer; GitHub master may be ahead of a user's installed version, so check the instance's node version)

- **Rule:** Enable the Prompt Caching option for Anthropic agents with a long static system prompt, then verify cache hits before assuming savings.
  **Why:** Docs describe it as caching system prompt, tool definitions and conversation history, with Disabled (default), 5 Minutes or 1 Hour. Source applies one top-level `cache_control: {type: 'ephemeral', ttl}` to the request, with a notice that cache reads/writes are billed differently so displayed tokens only approximate billing. Community thread (2026-10-27, n8n 2.45.4, Anthropic Chat Model 1.6, AI Agent 3.1) reports the breakpoint sits at the end of the request on the user message, so the system prompt is rewritten each call and never read back; a separate community thread reports multi-turn tool loops getting no cache reads (suspected cause: extended-thinking blocks changing between turns). Timeline from the forum: PR #22318 closed unmerged (May 2026); PR #34482 in 2.37.0 (2026-08-25); PR #35804 in 2.42.0 (2026-09-29); which PR introduced the option is not stated.
  **How in n8n:** Anthropic Chat Model > Options > Prompt Caching. If it does not help: (1) point the Anthropic credential Base URL at a proxy (community used a Cloudflare Worker) that adds `cache_control` to the system block and last tool definition; (2) call the Anthropic API through the HTTP Request node, losing agent features. Keep the cached prefix static (no timestamps or customer names), prefix must exceed about 1,024 tokens on Sonnet/Opus (community claim), disable extended thinking on tool-loop sub-agents when testing, and log `cache_creation_input_tokens` / `cache_read_input_tokens`.
  **Source:** [Anthropic Chat Model docs](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.lmchatanthropic/) - n8n docs, no date shown; node source above; community, used only to confirm pitfalls: [breakpoint placement](https://community.n8n.io/t/anthropic-prompt-caching-let-the-cache-breakpoint-sit-on-the-system-prompt-today-it-lands-after-the-user-message/325010) (2026-10-27), [Does n8n support Anthropic Prompt Caching in the AI Agent Node?](https://community.n8n.io/t/does-n8n-support-anthropic-prompt-caching-in-the-ai-agent-node/301467) (2026-06-30 onward), [tool-heavy agents](https://community.n8n.io/t/anthropic-prompt-caching-for-tool-heavy-agents-in-n8n/299640) (2026-06-16 onward).
  **Confidence:** medium (option exists: high; effectiveness in agent tool loops: low; community-confirmed)

- **Rule:** Do not expect a native token or cost figure on the Agent output; read it from the Chat Model sub-node's run data or an external tool.
  **Why:** Community threads agree usage sits on the sub-node run (path `runData['<Chat Model>'][i].data.ai_languageModel[0][0].json.tokenUsage`, with `tokenUsageEstimate` when the provider returns none), and the usual extraction is an Execution > Get node with Include Execution Details. n8n's own reliability blog says token/cost analysis comes from LangSmith or LangFuse and describes no built-in dashboard. The node source shows usage tracked via an Anthropic usage parser and a note that with caching on, reported tokens approximate billable usage.
  **How in n8n:** Open the execution, expand the Chat Model node's output; or use the Execution node; or self-hosted LangSmith/LangFuse. Anthropic Chat Model also supports "Use Gateway credits" on Cloud (release 2.36, 2026-09-02).
  **Source:** [AI Agent Reliability: Debug, Evaluate, and Monitor in Production](https://blog.n8n.io/ai-agent-reliability-debug-evaluate-and-monitor-in-production/) - n8n blog, 2026-09-08; community (pitfall confirmation only): [How to get AI token usage information from AI Agent?](https://community.n8n.io/t/how-to-get-ai-token-usage-information-from-ai-agent/94671).
  **Confidence:** low-medium (data path is from community posts and may change by version)

### Memory

- **Rule:** Use Simple Memory only for prototypes; use Postgres, Redis or MongoDB Chat Memory (or Chat Memory Manager with a store) in production.
  **Why:** n8n warns not to use Simple Memory in an active production workflow in queue mode because calls may not reach the same worker. n8n's blog lists Postgres/Redis/MongoDB for persistence across sessions and suggests 5-10 exchanges for window memory. Memory works with agents, not chains.
  **How in n8n:** Memory connector on the Agent. Parameters: Session Key, Context Window Length (number of previous interactions); Redis adds Session Time To Live (seconds); Postgres adds Table Name (auto-created). Provider nodes listed: Motorhead, Redis, Postgres, Xata, Zep, plus MongoDB per the blog.
  **Source:** [Simple Memory](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.memorybufferwindow/) - n8n docs, no date shown; [Complex agent patterns](https://blog.n8n.io/production-ai-playbook-complex-agent-patterns/) - n8n blog, 2026-06-09.
  **Confidence:** high for the queue-mode warning; medium for the rest

- **Rule:** Give every conversation its own session key, and set different keys when two memory nodes must not share history.
  **Why:** By default, all Postgres (and Redis) Chat Memory nodes in a workflow share one memory instance; separate instances need different session IDs. Playbook: session IDs can be shared across agents, isolated per agent, or keyed to a user ID.
  **How in n8n:** Session Key field on each memory node; with a Chat Trigger, "Load Previous Session" (Off / From Memory / Manually) needs the same memory sub-node connected to both trigger and agent.
  **Source:** [Postgres Chat Memory](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.memorypostgreschat/) - n8n docs, no date shown; [Chat Trigger](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-langchain.chattrigger/) - n8n docs, no date shown.
  **Confidence:** medium (the docs pages do not say what value to use for a non-chat trigger)

- **Rule:** Use Chat Memory Manager to read, insert (Insert Messages or Override All Messages) or delete (Last N or All Messages) chat history when the memory node alone is not enough.
  **Why:** Documented uses: no memory node can be attached, you need to trim an agent's response size, or you want to inject user-style messages. Override and delete are destructive and can erase context shared across nodes.
  **How in n8n:** Chat Memory Manager node: Operation Mode (Get Many Messages / Insert Messages / Delete Messages); message Type AI, System or User; Simplify Output; Hide Message in Chat.
  **Source:** [Chat Memory Manager](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.memorymanager/) - n8n docs, no date shown.
  **Confidence:** high

- **Rule:** Store critical facts in source systems and fetch them fresh, not in chat memory.
  **Why:** n8n's playbook states memory should not be the system of record.
  **How in n8n:** Tools or sub-workflows that query the CRM/database; Data Tables.
  **Source:** [Complex agent patterns](https://blog.n8n.io/production-ai-playbook-complex-agent-patterns/) - n8n blog, 2026-06-09.
  **Confidence:** medium

### Tools

- **Rule:** Choose the tool kind by job: node-as-tool for service actions, Call n8n Workflow Tool for multi-step logic, HTTP Request Tool for APIs with no node, Custom Code Tool for small functions, MCP Client Tool for external MCP servers, Think tool for reasoning, AI Agent Tool for sub-agents.
  **Why:** n8n lists these kinds: built-in service tools (Wikipedia, SerpAPI, plus app nodes used as tools), Call n8n Workflow Tool, Custom Code Tool, HTTP Request Tool, and an MCP-server registry. The Think tool lets the agent reason in a separate step (no parameters); the AI Agent Tool delegates to another agent without sub-workflow context management.
  **How in n8n:** Tool connector on the Agent. Call n8n Workflow Tool: Description, Source (Database or Define Below), Workflow Inputs (fixed, expression, "Let the model define this parameter", or `$fromAI()`); the sub-workflow must be published in production or the tool returns "Workflow is not active and cannot be executed" (surfaced to the agent as a tool result, so easy to miss). HTTP Request Tool adds "Optimize Response" (JSON field selection, HTML selectors, text truncation at default 1000 characters) to cut tokens. Custom Code Tool: JavaScript or Python, input in `query`, returns a string; `$fromAI()` does not work in it. MCP Client Tool: SSE endpoint, Authentication (None, Bearer, Header, Multiple Headers, OAuth2), Tools to Include = All / Selected / All Except.
  **Source:** [How tools work](https://docs.n8n.io/build/integrate-ai/understand-ai-components/how-tools-work.md); [Call n8n Workflow Tool](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.toolworkflow/); [HTTP Request Tool](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.toolhttprequest/); [Custom Code Tool](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.toolcode/); [MCP Client Tool](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.toolmcp/); [Think Tool](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.toolthink/) - all n8n docs, no date shown.
  **Confidence:** high (MCP Client Tool page names only SSE transport; the newer MCP Client node page leaves transport options unspecified)

- **Rule:** Let the model fill only the parameters that depend on user intent, using `$fromAI('key', 'description', 'type', defaultValue)`.
  **Why:** Only `key` is required (1-64 characters: letters, numbers, underscores, hyphens). `type` is string, number, boolean or json (default string). The arguments are hints for the model. Fix everything else in the tool config. Vague descriptions produce poor values; in chat workflows the model may ask the user for missing data.
  **How in n8n:** Expression in a tool parameter, e.g. `{{ $fromAI('city', 'The city to search for hotels', 'string', 'Berlin') }}`, or the "Let the model define this parameter" button (it overwrites a manual value). Works only in tools connected to the AI Agent; not in the Code tool or non-tool sub-nodes. Human review shows the `$fromAI()` values to the approver.
  **Source:** [Let AI specify tool parameters with $fromAI()](https://docs.n8n.io/advanced-ai/examples/using-the-fromai-function/) - n8n docs, no date shown; [How can I make AI Agents more reliable?](https://blog.n8n.io/make-ai-agents-more-reliable-and-restrict-the-actions-they-can-take/) - n8n blog, 2026-05-26.
  **Confidence:** high

- **Rule:** Name and describe each tool like API documentation and keep each agent's toolset small.
  **Why:** n8n's blog: descriptions drive tool choice and routing; say what the tool does, inputs, outputs, when to use it and what it does not handle; vague names (getData) misroute while specific ones (Search_Customer_Orders) do not. Every tool adds tokens to every request; the playbook's illustration is an agent with 15 tools using 3 most of the time, split into focused agents. No official tool-count limit was found (the docs "How tools work" page has no naming guidance).
  **How in n8n:** Tool node name and Description field; HTTP/Workflow tool Description; AI Agent Tool Description.
  **Source:** [Complex agent patterns](https://blog.n8n.io/production-ai-playbook-complex-agent-patterns/) - n8n blog, 2026-06-09; [How can I make AI Agents more reliable?](https://blog.n8n.io/make-ai-agents-more-reliable-and-restrict-the-actions-they-can-take/) - n8n blog, 2026-05-26.
  **Confidence:** medium (blog guidance; the "bad vs good name" example came via a search summary of a tutorial post I did not open)

- **Rule:** Require human approval on tools that delete data, send external messages, or spend money.
  **Why:** The workflow pauses until the reviewer approves (tool runs with the AI's parameters) or denies (action cancelled, AI told). n8n suggests starting broad and loosening as trust grows; the blog example suggests moving to autonomous with spot checks at roughly 99% approval.
  **How in n8n:** Click the Tools connector on the Agent, open "Human review", choose a channel (n8n Chat, Slack, Discord, Telegram, Microsoft Teams, Gmail, WhatsApp Business Cloud, Google Chat, Microsoft Outlook), connect the tools to the review step. Compose the reviewer message with `$tool.name` and `$tool.parameters`. Tell the agent in the system prompt which tools need approval and how to handle denial. Works for sub-agents. Docs list no timeout limits; set "Limit Wait Time" on approval nodes in the blog pattern. Release notes: n8n 2.6 (2026-01-26) added it; 2.30 (2026-07-07) records who approved and when for Send and Wait nodes.
  **Source:** [Human-in-the-loop for tools](https://docs.n8n.io/build/integrate-ai/ai-examples/human-in-the-loop-for-tools.md) and [Human review of tool calls](https://docs.n8n.io/advanced-ai/human-in-the-loop-tools/) - n8n docs, no date shown; [Release notes](https://docs.n8n.io/release-notes/) - n8n docs; [Human Oversight](https://blog.n8n.io/production-ai-playbook-human-oversight/) - n8n blog, 2026-03-09.
  **Confidence:** high

### Output parsers and dedicated nodes

- **Rule:** Use a Structured Output Parser (or the schema options on dedicated nodes) rather than asking for JSON in the prompt.
  **Why:** It enforces a JSON schema; Auto-fixing Output Parser wraps another parser and sends errors to a second LLM to correct. Pitfalls: "Generate from JSON Example" makes every field mandatory; JSON Schema `$ref` is not supported.
  **How in n8n:** Structured Output Parser > Schema Type = Generate From JSON Example or Define using JSON Schema; enable "Require Specific Output Format" on Agent/Chain. Add a Code node afterwards for semantic checks (ranges, allowed values).
  **Source:** [Structured Output Parser](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.outputparserstructured/) and [Auto-fixing Output Parser](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.outputparserautofixing/) - n8n docs, no date shown; [Deterministic Steps & AI Steps](https://blog.n8n.io/production-ai-playbook-deterministic-steps-ai-steps/) - n8n blog, 2026-04-02.
  **Confidence:** high

- **Rule:** Use a chain or dedicated node, not an agent, for single-step AI work with no tools or memory.
  **Why:** n8n says use an agent for tool use and memory; use Basic LLM Chain for a straightforward, stateless exchange (chains have no persistent memory). Dedicated nodes: Text Classifier (categories with descriptions; options Allow Multiple Classes To Be True, When No Clear Match = Discard Item or Other branch, Include Confidence Scores from n8n 2.45.0, System Prompt Template with `{categories}`, Enable Auto-Fixing; a category named `confidence` is reserved when scores are on); Information Extractor (Schema Type: From Attribute Descriptions, Generate From JSON Example, Define using JSON Schema); Sentiment Analysis (default Positive/Neutral/Negative, Include Detailed Results, set temperature near 0, scores are rough estimates); Guardrails.
  **How in n8n:** Text Classifier / Information Extractor / Sentiment Analysis / Basic LLM Chain nodes, each with a Chat Model sub-node. Route on classifier output with Switch.
  **Source:** [Agents vs chains](https://docs.n8n.io/build/integrate-ai/understand-ai-components/agents-vs-chains.md); [Text Classifier](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.text-classifier/); [Information Extractor](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.information-extractor/); [Sentiment Analysis](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.sentimentanalysis/); [Basic LLM Chain](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.chainllm/) - all n8n docs, no date shown.
  **Confidence:** high (the docs do not give a formal "always use X instead of agent" rule beyond agents vs chains; the rest is inference from node purpose and the blog)

- **Rule:** Put the Guardrails node before the agent for input checks and after it for output checks.
  **Why:** Check Text for Violations sends any violation to a Fail branch; Sanitize Text replaces PII, secret keys, URLs and regex matches with placeholders. Types: Keywords, Jailbreak, NSFW, PII, Secret Keys (Strict/Balanced/Permissive), Topical Alignment, URLs, Custom, Custom Regex. LLM-based types (Jailbreak, NSFW, Topical Alignment, Custom) need a Chat Model on the Model input and use a 0.0-1.0 threshold (higher = stricter).
  **How in n8n:** Guardrails node; blog pattern: input checks (PII, jailbreak) before the AI, output checks (URLs, secrets, NSFW) after.
  **Source:** [Guardrails](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-langchain.guardrails.md) - n8n docs, no date shown; [Deterministic Steps & AI Steps](https://blog.n8n.io/production-ai-playbook-deterministic-steps-ai-steps/) - n8n blog, 2026-04-02.
  **Confidence:** high (plan/version availability for Guardrails not found)

- **Rule:** Keep validation, cleaning, calculations and rule-based routing in deterministic nodes; reserve AI for ambiguity.
  **Why:** n8n's core rule is to use AI only where you need AI. IF/Switch for validation and routing, Set/Code for formatting and maths; route low-confidence AI results to a human.
  **How in n8n:** IF, Switch, Set, Code nodes around Agent/Classifier.
  **Source:** [Deterministic Steps & AI Steps](https://blog.n8n.io/production-ai-playbook-deterministic-steps-ai-steps/) - n8n blog, 2026-04-02.
  **Confidence:** medium-high (vendor blog, consistent across posts)

### RAG

- **Rule:** Build RAG as two parts: an ingestion workflow (load, chunk, embed, insert) and a query path (vector store as agent tool, or direct retrieval).
  **Why:** n8n's architecture: fetch data, Insert Documents into a vector store with an embedding model and a Default Data Loader that chunks content, optionally adding metadata. Query either as an agent tool (description, chunk limit, same embedding model as ingestion) or directly with Get Many. To save cost with an expensive model, retrieve first with the Vector Store Question Answer tool and pass the result to the agent. n8n supports only text embeddings.
  **How in n8n:** Vector store node modes: Get Many; Insert Documents; Retrieve Documents (As Vector Store for Chain/Tool); Retrieve Documents (As Tool for AI Agent) (name, description, limit); Update Documents (Supabase, by ID). Supabase Get Many has a Metadata Filter (multiple fields combine with AND; metadata is set at insert by the document loader); Supabase Query Name defaults to `match_documents` and must match your SQL function.
  **Source:** [Retrieve relevant context](https://docs.n8n.io/build/integrate-ai/understand-ai-components/retrieve-relevant-context.md); [Store and search data with vectors](https://docs.n8n.io/build/integrate-ai/understand-ai-components/store-and-search-data-with-vectors.md); [Simple Vector Store](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.vectorstoreinmemory/); [Supabase Vector Store](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.vectorstoresupabase/) - all n8n docs, no date shown.
  **Confidence:** high

- **Rule:** Never ship Simple Vector Store to production; use a persistent store (Supabase, Qdrant, Pinecone and similar).
  **Why:** n8n recommends it for development only: data lives in memory, is lost on restart and may be purged under low memory; memory keys are global to the instance; Cloud presets are 100MB and a 7-day inactivity TTL (`N8N_VECTOR_STORE_MAX_MEMORY`, `N8N_VECTOR_STORE_TTL_HOURS`).
  **How in n8n:** Simple Vector Store node warnings; swap to a persistent vector store node.
  **Source:** [Simple Vector Store](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.vectorstoreinmemory/) - n8n docs, no date shown.
  **Confidence:** high

- **Rule:** Start chunking with the Recursive Character Text Splitter and tune chunk size and overlap against retrieval tests.
  **Why:** n8n says it is recommended for most cases; small chunks suit fine-grained retrieval, large chunks carry context but get noisy; overlap preserves context; Markdown or code-block splitting can help. No default sizes or numeric guidance were found. Smaller embedding models (e.g. text-embedding-ada-002) are cheaper for short general documents; larger ones (text-embedding-3-large) suit long or accuracy-critical content.
  **How in n8n:** Recursive Character Text Splitter sub-node (Chunk Size, Chunk Overlap) under Default Data Loader.
  **Source:** [Retrieve relevant context](https://docs.n8n.io/build/integrate-ai/understand-ai-components/retrieve-relevant-context.md); [Recursive Character Text Splitter](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.textsplitterrecursivecharactertextsplitter/) - n8n docs, no date shown.
  **Confidence:** medium (no hard numbers published)

- **Rule:** Add reranking when top-k retrieval returns noisy results.
  **Why:** The Reranker reorders the returned documents so the most relevant come first.
  **How in n8n:** Enable "Rerank Results" on the vector store (works with Get Many and both Retrieve modes, not Insert/Update) and connect Reranker Cohere (Model option, Cohere credential).
  **Source:** [Reranker Cohere](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.rerankercohere/); [Supabase Vector Store](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.vectorstoresupabase/) - n8n docs, no date shown.
  **Confidence:** medium (other rerankers not checked)

### Multi-agent and decomposition

- **Rule:** Start flat; split only when a trigger from n8n's list applies.
  **Why:** n8n blog: keep flat for linear 3-5 step flows and single-owner prototypes. Extract sub-workflows when logic is duplicated, the workflow passes 15-20 nodes, different teams own parts, or sections need isolated testing. Add multi-agent coordination when input ambiguity needs reasoning, sub-tasks need different models or tools, or one context window would overflow. Multi-agent can use 10-20x the tokens of single-agent.
  **How in n8n:** Sub-workflows via Execute Workflow Trigger + Call n8n Workflow Tool; sub-agents via AI Agent Tool.
  **Source:** [Complex agent patterns](https://blog.n8n.io/production-ai-playbook-complex-agent-patterns/) - n8n blog, 2026-06-09.
  **Confidence:** medium (vendor blog; thresholds are rules of thumb)

- **Rule:** Use AI Agent Tool for runtime delegation to specialists and write each Description precisely; use Switch for routing that rules can decide.
  **Why:** The AI Agent Tool lets a root agent call other agents as tools, nestable, without sub-workflow context management; descriptions drive delegation. Child agents do not share memory (community), so the orchestrator must pass context. Playbook: Switch when the category is rule-determinable, agent routing only for ambiguous input.
  **How in n8n:** AI Agent Tool node (Description, Prompt, own System Message, Max Iterations, Enable Fallback Model, Batch Processing).
  **Source:** [AI Agent Tool](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.toolaiagent/) - n8n docs, no date shown; [Complex agent patterns](https://blog.n8n.io/production-ai-playbook-complex-agent-patterns/) - n8n blog, 2026-06-09; [community multi-agent thread](https://community.n8n.io/t/how-i-built-a-multi-agent-ai-system-in-n8n-using-sub-workflows-example/120176) - community, pitfall confirmation only.
  **Confidence:** medium

- **Rule:** Prefer a fixed chain or sub-workflow pipeline for predictable stages; add loops with hard caps.
  **Why:** Sequential chain is easy to debug; self-correcting loops (generate, validate with Code node or LLM-as-judge, retry with feedback) should be limited to 2-3 iterations, with timeouts on every sub-workflow and tool call (30 seconds suggested start). Other topologies named in the architecture post: orchestrator-executor, sequential chain, parallel fan-out/fan-in (branch + Merge), hierarchical, peer-to-peer (called rare in production).
  **How in n8n:** Chained nodes, Merge, Code validation; sub-workflow-as-tool wrapping multi-step operations so the agent cannot skip steps.
  **Source:** [AI agent architecture patterns](https://blog.n8n.io/ai-agent-architecture-patterns/) - n8n blog, 2026-05-07; [How can I make AI Agents more reliable?](https://blog.n8n.io/make-ai-agents-more-reliable-and-restrict-the-actions-they-can-take/) - n8n blog, 2026-05-26.
  **Confidence:** medium

- **Rule:** Treat n8n Agents (Agent Builder) as a distinct, Preview product; do not conflate it with the AI Agent node.
  **Why:** Agents are stored next to workflows, with model, instructions, tools, skills, knowledge, memory, sub-agents, channels (Slack, Telegram, Linear, Microsoft Teams), schedules, draft vs published versions. Preview; Cloud on all plans; self-hosted from n8n 2.32.3; knowledge uploads Cloud only; queue mode not supported; each agent turn is one execution; the AI Agent node is unchanged. Workflows used as tools must be published first.
  **How in n8n:** Agents section; call from workflows with the Message an Agent node; best practice: refine instructions before adding tools, test in Preview, give sub-agents explicit "when to call" descriptions.
  **Source:** [Build and manage agents](https://docs.n8n.io/build/build-and-manage-agents.md) - n8n docs, no date shown; [Introducing n8n Agents](https://blog.n8n.io/introducing-n8n-agents/) - n8n blog, 2026-09-25.
  **Confidence:** medium (Preview, changing release by release)

### Evaluations

- **Rule:** Test agents with light evaluations before production, then switch to metric-based evaluations built from production executions.
  **Why:** LLM output is not deterministic, so measure it. n8n's sequence: a small hand-written or AI-generated dataset, compare visually, iterate until releasable; after deployment build a larger dataset from production executions, add every bug-exposing input, score with metrics, rerun the full dataset after each fix. Also compare models and prompts. The blog adds: run evaluations whenever a prompt or tool changes.
  **How in n8n:** Evaluation Trigger + Evaluation node; Evaluations tab > Run Test (metric-based).
  **Source:** [Understand why to test](https://docs.n8n.io/build/integrate-ai/test-and-improve-ai-workflows/understand-why-to-test.md); [Evaluations overview](https://docs.n8n.io/advanced-ai/evaluations/overview/) - n8n docs, no date shown; [AI Agent Reliability](https://blog.n8n.io/ai-agent-reliability-debug-evaluate-and-monitor-in-production/) - n8n blog, 2026-09-08.
  **Confidence:** high

- **Rule:** Wire a light evaluation in four steps: dataset, Evaluation Trigger, "Set outputs", run.
  **Why:** The dataset (Data Table or Google Sheet) has a column per input, an optional expected-output column and blank columns for actual output. The trigger emits one item per row; "Set outputs" writes results back to the dataset columns.
  **How in n8n:** Evaluation Trigger: Source (Data table default / Google Sheets), Limit Rows (Max Rows to Process, default 10 for Data table), Filter Rows. Evaluation node operations: Set Outputs, Set Metrics, Check If Evaluating. Execute the trigger ("Evaluate all") or set max rows to 1 for a single test. If the workflow has another trigger, merge branches with an Edit Fields node and a No-op node. If the chat shows the wrong reply, add a second agent output branch to a No-op node. Only one evaluation trigger per workflow (split parts into sub-workflows to evaluate separately). Enable Return Intermediate Steps to read `intermediateSteps` and check tool use.
  **Source:** [Light evaluations](https://docs.n8n.io/advanced-ai/evaluations/light-evaluations/); [Evaluation node](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.evaluation/); [Evaluation Trigger](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.evaluationtrigger.md); [Fix common issues](https://docs.n8n.io/build/integrate-ai/test-and-improve-ai-workflows/fix-common-issues.md) - n8n docs, no date shown.
  **Confidence:** high

- **Rule:** Use the built-in metrics where they fit and custom numeric metrics otherwise; put metric logic behind Check If Evaluating.
  **Why:** Built-in (via Set Metrics): Correctness (AI-based, 1-5), Helpfulness (AI-based, 1-5), String Similarity (0-1 edit distance), Categorization (exact match 1/0), Tools Used (0-1). Custom metrics must be numeric (for example RAG relevance). AI metrics add latency and cost, so keep them off the production path. Scores vary between runs; duplicate dataset rows to smooth noise.
  **How in n8n:** Evaluation node > Set Metrics; results appear in the Evaluations tab per metric, with per-case execution links. Run concurrency per plan: default max 1 (self-hosted Community, Cloud Pro), 3 (self-hosted Business), 5 (Cloud Enterprise, self-hosted Enterprise); override with `N8N_CONCURRENCY_EVALUATION_LIMIT`; high concurrency can hit LLM rate limits.
  **Source:** [Metric-based evaluations](https://docs.n8n.io/advanced-ai/evaluations/metric-based-evaluations/) - n8n docs, no date shown.
  **Confidence:** high

- **Rule:** Check the plan before promising evaluations to a client.
  **Why:** Light: all Cloud plans; self-hosted needs a registered Community, Business or Enterprise plan. Metric-based: Cloud Pro and Enterprise, self-hosted Enterprise; Cloud Starter and registered Community only for a single workflow.
  **How in n8n:** Plan page of the instance.
  **Source:** [Run quick evaluations](https://docs.n8n.io/build/integrate-ai/test-and-improve-ai-workflows/run-quick-evaluations.md); [Metric-based evaluations](https://docs.n8n.io/advanced-ai/evaluations/metric-based-evaluations/) - n8n docs, no date shown.
  **Confidence:** high

- **Rule:** Run evaluations from automation only after confirming the instance exposes the evaluation endpoints.
  **Why:** Current API docs list: trigger a test run `POST /workflows/{workflowId}/test-runs` (scopes `testRun:create` and project `workflow:execute`; returns 201), list, get, get test cases, and cancel runs; supports an `Idempotency-Key` header; 402 and 429 responses possible; the workflow must contain a configured evaluation trigger; case `executionId` is returned only if the execution is retained. Community posts (older) said public endpoints were read-only; a third-party tool doc said triggering was unsupported. The docs page states no minimum n8n version.
  **How in n8n:** n8n public API with an API key that has the testRun scopes.
  **Source:** [Evaluation API](https://docs.n8n.io/connect/n8n-api/evaluation.md) - n8n docs, no date shown; [community request](https://community.n8n.io/t/public-api-expose-an-endpoint-to-trigger-an-evaluation-test-run/303410) - community, conflicting claim only.
  **Confidence:** medium (docs say yes; conflicting community reports are older)

### n8n's own best-practice lists for agents

- **Rule:** Follow the points n8n's posts agree on: deterministic around AI, small tool sets with precise descriptions, schema-enforced outputs, guardrails on input and output, human approval for high-impact actions, staged build-up with tests at each layer, and regression evaluations fed by real failures.
  **Why:** Across [Deterministic Steps & AI Steps](https://blog.n8n.io/production-ai-playbook-deterministic-steps-ai-steps/) (2026-04-02), [Complex agent patterns](https://blog.n8n.io/production-ai-playbook-complex-agent-patterns/) (2026-06-09), [Human Oversight](https://blog.n8n.io/production-ai-playbook-human-oversight/) (2026-03-09), [How can I make AI Agents more reliable?](https://blog.n8n.io/make-ai-agents-more-reliable-and-restrict-the-actions-they-can-take/) (2026-05-26) and [15 best practices for deploying AI agents in production](https://blog.n8n.io/best-practices-for-deploying-ai-agents-in-production/) (2026-01-08, Yulia Dmitrievna), the repeated points are: (1) AI only where ambiguity exists; (2) structured output plus code validation; (3) tools with specific names and descriptions, fixing parameters the model should not choose; (4) scope tools and prompts per stage and wrap multi-step operations in sub-workflows; (5) Guardrails before and after the model; (6) human-in-the-loop on risky tools with timeouts and escalation; (7) cap loops and iterations; (8) test with datasets, rerun after every prompt/model/tool change; (9) lower temperature for consistency (some Claude/OpenAI reasoning models fix it); keep prompts in version control or Data Tables. The 15-practice post adds infrastructure items (queue mode, environments, version control, staging, monitoring, retirement) that belong to the operations research slice.
  **How in n8n:** AI Agent, Structured Output Parser, Guardrails, IF/Switch, Evaluation nodes, Data Tables.
  **Source:** the five posts above - n8n blog, dates as listed.
  **Confidence:** medium (vendor-authored; consistent with docs)

## Could not verify

- Which n8n release first shipped the Anthropic "Prompt Caching" option. Forum threads cite PRs #34482 (2.37.0), #35804 (2.42.0) and the Chat Model v1.6 option, but no release note or doc page confirms the mapping. No docs-page date for the Anthropic Chat Model page.
- Whether caching actually produces cache reads in multi-turn agent tool loops, and the exact breakpoint placement; only community reports (conflicting between "works for single-shot", "no reads in tool loops", "lands after the user message").
- A native, documented token/cost output for the AI Agent node: none found; the sub-node data path comes from community posts.
- Batch Processing and Enable Fallback Model on the root AI Agent node: documented only on the AI Agent Tool page; the root Agent and Tools Agent docs pages did not list them. Agent node source confirms fallback only.
- Official tool-count limits and an official tool-naming rule: not found (blog guidance only, a 15-tool example is an illustration).
- Guardrails node: plan and version availability not found. Anthropic Chat Model docs do not document thinking; it comes from node source.
- Reranker support beyond Cohere, and default chunk size/overlap values: not found.
- Evaluation limits (maximum dataset size or run count): not found. Minimum n8n version for the Evaluation public API: not stated in the docs; a search summary claimed 2.30 and re-created API keys, unverified.
- MCP Client Tool transport options (SSE vs streamable HTTP): docs inconsistent between pages.
- The docs pages generally show no last-updated date; dates above come from blog bylines, release notes and forum posts.
- The "bad vs good tool name" tutorial example was seen only in a search summary, not on a page I opened.

## Sources

Docs (publisher n8n, docs.n8n.io, no date shown unless noted; accessed 2026-12-07):
- [AI Agent node](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.agent/)
- [Tools Agent](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.agent/tools-agent/)
- [AI Agent common issues](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.agent/common-issues/)
- [Agents vs chains](https://docs.n8n.io/build/integrate-ai/understand-ai-components/agents-vs-chains.md); [What agents do](https://docs.n8n.io/build/integrate-ai/understand-ai-components/what-agents-do.md)
- [Build and manage agents](https://docs.n8n.io/build/build-and-manage-agents.md)
- [Anthropic Chat Model](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.lmchatanthropic/)
- [Simple Memory](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.memorybufferwindow/); [Postgres Chat Memory](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.memorypostgreschat/); [Redis Chat Memory](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.memoryredischat/); [Chat Memory Manager](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.memorymanager/); [How memory works](https://docs.n8n.io/build/integrate-ai/understand-ai-components/how-memory-works.md); [Chat Trigger](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-langchain.chattrigger/)
- [How tools work](https://docs.n8n.io/build/integrate-ai/understand-ai-components/how-tools-work.md); [$fromAI()](https://docs.n8n.io/advanced-ai/examples/using-the-fromai-function/); [Call n8n Workflow Tool](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.toolworkflow/); [HTTP Request Tool](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.toolhttprequest/); [Custom Code Tool](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.toolcode/); [MCP Client Tool](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.toolmcp/); [MCP Client](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-langchain.mcpclient.md); [Think Tool](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.toolthink/); [AI Agent Tool](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.toolaiagent/)
- [Human-in-the-loop for tools](https://docs.n8n.io/build/integrate-ai/ai-examples/human-in-the-loop-for-tools.md); [Human review of tool calls](https://docs.n8n.io/advanced-ai/human-in-the-loop-tools/)
- [Structured Output Parser](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.outputparserstructured/); [Auto-fixing Output Parser](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.outputparserautofixing/); [Text Classifier](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.text-classifier/); [Information Extractor](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.information-extractor/); [Sentiment Analysis](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.sentimentanalysis/); [Basic LLM Chain](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.chainllm/); [Guardrails](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-langchain.guardrails.md)
- [Retrieve relevant context](https://docs.n8n.io/build/integrate-ai/understand-ai-components/retrieve-relevant-context.md); [Store and search data with vectors](https://docs.n8n.io/build/integrate-ai/understand-ai-components/store-and-search-data-with-vectors.md); [Simple Vector Store](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.vectorstoreinmemory/); [Supabase Vector Store](https://docs.n8n.io/integrations/builtin/cluster-nodes/root-nodes/n8n-nodes-langchain.vectorstoresupabase/); [Reranker Cohere](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.rerankercohere/); [Recursive Character Text Splitter](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.textsplitterrecursivecharactertextsplitter/)
- [Evaluations overview](https://docs.n8n.io/advanced-ai/evaluations/overview/); [Light evaluations](https://docs.n8n.io/advanced-ai/evaluations/light-evaluations/); [Metric-based evaluations](https://docs.n8n.io/advanced-ai/evaluations/metric-based-evaluations/); [Tips and common issues](https://docs.n8n.io/advanced-ai/evaluations/tips-and-common-issues/); [Understand why to test](https://docs.n8n.io/build/integrate-ai/test-and-improve-ai-workflows/understand-why-to-test.md); [Run quick evaluations](https://docs.n8n.io/build/integrate-ai/test-and-improve-ai-workflows/run-quick-evaluations.md); [Fix common issues](https://docs.n8n.io/build/integrate-ai/test-and-improve-ai-workflows/fix-common-issues.md); [Evaluation node](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.evaluation/); [Evaluation Trigger](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.evaluationtrigger.md); [Evaluation API](https://docs.n8n.io/connect/n8n-api/evaluation.md)
- [Release notes](https://docs.n8n.io/release-notes/) (entries 2.5, 2.6, 2.30, 2.36, 2.40 read; dated per entry)

GitHub (publisher n8n-io, master branch as read 2026-12-07): [Agent.node.ts](https://github.com/n8n-io/n8n/blob/master/packages/@n8n/nodes-langchain/nodes/agents/Agent/Agent.node.ts); [LmChatAnthropic.node.ts](https://github.com/n8n-io/n8n/blob/master/packages/@n8n/nodes-langchain/nodes/llms/LMChatAnthropic/LmChatAnthropic.node.ts)

Blog (publisher n8n, blog.n8n.io):
- [15 best practices for deploying AI agents in production](https://blog.n8n.io/best-practices-for-deploying-ai-agents-in-production/) - 2026-01-08
- [Production AI Playbook: Human Oversight](https://blog.n8n.io/production-ai-playbook-human-oversight/) - 2026-03-09
- [Production AI Playbook: Deterministic Steps & AI Steps](https://blog.n8n.io/production-ai-playbook-deterministic-steps-ai-steps/) - 2026-04-02
- [AI agent architecture patterns](https://blog.n8n.io/ai-agent-architecture-patterns/) - 2026-05-07
- [How can I make AI Agents more reliable?](https://blog.n8n.io/make-ai-agents-more-reliable-and-restrict-the-actions-they-can-take/) - 2026-05-26
- [Production AI Playbook: Complex agent patterns](https://blog.n8n.io/production-ai-playbook-complex-agent-patterns/) - 2026-06-09
- [AI Agent Reliability: Debug, Evaluate, and Monitor in Production](https://blog.n8n.io/ai-agent-reliability-debug-evaluate-and-monitor-in-production/) - 2026-09-08
- [Introducing n8n Agents](https://blog.n8n.io/introducing-n8n-agents/) - 2026-09-25

Community forum (community.n8n.io; used only to confirm pitfalls; unofficial):
- [Breakpoint on system prompt](https://community.n8n.io/t/anthropic-prompt-caching-let-the-cache-breakpoint-sit-on-the-system-prompt-today-it-lands-after-the-user-message/325010) - 2026-10-27
- [Does n8n support Anthropic Prompt Caching in the AI Agent Node?](https://community.n8n.io/t/does-n8n-support-anthropic-prompt-caching-in-the-ai-agent-node/301467) - from 2026-06-30
- [Anthropic Prompt Caching for Tool-Heavy Agents](https://community.n8n.io/t/anthropic-prompt-caching-for-tool-heavy-agents-in-n8n/299640) - from 2026-06-16
- [How to get AI token usage information from AI Agent?](https://community.n8n.io/t/how-to-get-ai-token-usage-information-from-ai-agent/94671) - search summary only
- [Public API: expose an endpoint to trigger an evaluation test run](https://community.n8n.io/t/public-api-expose-an-endpoint-to-trigger-an-evaluation-test-run/303410) - search summary only
- [Multi-agent system with sub-workflows](https://community.n8n.io/t/how-i-built-a-multi-agent-ai-system-in-n8n-using-sub-workflows-example/120176) - search summary only
