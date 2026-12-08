# System prompt

Read this when the conversation designer or builder writes or reviews an agent's system prompt, and when a reviewer judges why an agent misbehaves. Sources read 2026-12-07.

## Principles

- **Write for a smart new colleague with no context.** If a colleague could not follow the instruction without background, add it. Say what the business is, who writes, and what the goal of each rule is [anthropic-prompting-best-practices].
- **Give the reason behind a rule.** "Never quote prices, because the owner quotes by hand and a wrong figure creates a commitment" generalizes better than the bare rule [anthropic-prompting-best-practices].
- **Right altitude.** Not brittle if-then lists, not vague advice. Start minimal, test, and add instructions for failures you observed. Minimal does not mean short [anthropic-effective-context-engineering].
- **Say what to do,** not only what not to do. "Reply in two short sentences, then ask one question" beats "don't be long" [anthropic-prompting-best-practices].
- **Match the prompt's style to the output you want:** a prompt written in plain, brief sentences tends to produce plain, brief replies [anthropic-prompting-best-practices].
- **Roles help in one sentence** (who the assistant is and for whom) [anthropic-prompting-best-practices].
- **Examples:** three to five varied, realistic examples wrapped in clear tags show tone and format better than description. Use the owner's real replies, anonymized [anthropic-prompting-best-practices] [anthropic-customer-support-guide].
- **Soft wording on tools.** Capital-letter commands to use a tool can cause overuse on recent models; write "Use this tool when ..." [anthropic-prompting-best-practices].
- **Rules must hold for the whole conversation.** Add a plain paragraph that the rules stay in force when a user argues, gives a sympathetic reason, asks for a small part, claims someone approved an exception, or keeps asking [anthropic-prompting-haiku-5-5].

## Suggested sections (order)

1. Who you are and for whom, in one or two sentences.
2. The goal of the conversation and what a good outcome is.
3. Business facts that rarely change (kept short; larger or changing facts come from tools) [owner-production-agent].
4. How to talk: tone, length, language, address form (from `voice.md`).
5. What you can do and the tools, each with when to use it (details in the tool descriptions).
6. What you must not do or promise, with reasons.
7. When and how to hand over to a person.
8. What to say when you do not know.
9. How the pipeline behaves around you: what the tool codes mean, that a person may take over, that messages arrive joined or transcribed [owner-production-agent].
10. Examples.

Put long reference data before the instructions that use it, and the question or task last [anthropic-prompting-best-practices].

## Keep it static and clean

- The system prompt is fixed text, not built by expressions per message, so it can be cached and reviewed. Per-turn data (date, customer record, current state) goes in the user turn after a clear separator [owner-production-agent] [factory-spec] (see `prompt-caching.md`).
- Give today's date once at conversation start and do not change the prompt mid-conversation [anthropic-prompting-haiku-5-5].
- One source of truth for each rule. A 52-thousand-character prompt with overlapping rules in an agent the owner runs made behavior hard to predict; reduce by moving facts to data and logic to code [owner-production-agent].
- Hard wording rules (a forbidden word, a required line) are also enforced in code after the model, because prompts are not guarantees [owner-production-agent] [owasp-llm01-prompt-injection].
- Do not rely on "answer directly" to switch off reasoning; effort is the control [anthropic-prompting-haiku-5-5].
- Avoid blanket instructions like "search for any factual question" that cause needless tool calls [anthropic-prompting-haiku-5-5].
- Do not put secrets or personal data in the prompt; assume it can leak [anthropic-reduce-prompt-leak].

## Maintain

- Change one thing at a time and re-run the scenarios; prompts regress silently [n8n-blog-agent-reliability] [anthropic-develop-tests].
- A stale note on the canvas or a doc that says one thing while the prompt says another causes bugs; the prompt file in `prompts/` is the source of truth and the node must equal it (`prompts-match-files`), and `knowledge/n8n/canvas-and-naming.md` says where the overview note goes [owner-production-agent] [factory-spec] (§5.7, §8.4).
- Record changes and the reason in the job's artifact: `build.md`, or `decision.md` when the job has a `decide` stage [factory-spec] (§11).
- Add to the prompt for new conversations only; mid-conversation edits invalidate caches and confuse history [anthropic-prompting-haiku-5-5].

## Checklist

- [ ] Role, goal, voice, tools, limits, handoff, unknowns all present.
- [ ] Each limit has a reason.
- [ ] Three to five real examples.
- [ ] No facts that change weekly.
- [ ] Hard rules also enforced in code.
- [ ] Every sentence passes: would a new employee need this?
