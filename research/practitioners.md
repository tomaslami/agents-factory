# Practitioners: building agents that work

Researched 2026-12-07. Scope: what practitioners and non-Anthropic, non-n8n organisations publish about running LLM agents in production: OpenAI, Meta, Cognition, LangChain, OWASP, Microsoft, Hamel Husain and Shreya Shankar, Eugene Yan, Chip Huyen, Simon Willison, HumanLayer, plus n8n community forum threads (kept in their own section). Every page cited was fetched and read unless it is listed under "Could not verify". Anthropic and n8n official material and WhatsApp/Instagram channel rules are covered by other research slices. Several of the best-known sources are 2024-2025; I found few 2026 primary sources, and flag dates throughout. Dates shown for community posts are the dates the pages state.

## Key takeaways

1. Default to the least agentic design that works. OpenAI says to build an agent only where judgment, brittle rules or unstructured language defeat deterministic logic, and otherwise "a deterministic solution may suffice". Applied LLMs and the n8n community say the same: fixed steps in code, the model only where a step is ambiguous.
2. Own the control flow. Routing, retries, approvals, budgets and "is this action allowed" live in code (n8n: Switch/IF nodes, Stop and Error), not in the prompt. HumanLayer's factor list, Applied LLMs and the n8n threads converge here.
3. Start with one agent with few, distinct tools. OpenAI and Cognition both advise exhausting single-agent designs first; splitting is a fix for measured failures (wrong tool choice, instructions not followed), not a starting architecture.
4. Tool quality beats tool count. OpenAI reports that overlap between tools, not raw count, causes misrouting (15+ distinct tools worked; under 10 overlapping ones failed). Huyen advises ablating tools and tracking call counts.
5. A prompt is not a security boundary. No source claims prompt injection is solved: OWASP says full prevention is unclear; an Oct 2025 paper reports >90% bypass of 12 published defenses under adaptive attack. Design so that a successful injection cannot do much damage.
6. Never let one agent session combine (a) untrusted input, (b) private data access, (c) ability to change state or send externally without a human gate. This is Willison's "lethal trifecta" extended by Meta's "Rule of Two". A customer-facing agent with database write access has all three by default.
7. Enforce permissions outside the model: dedicated low-privilege credentials, fixed parameterised tools instead of free SQL, and customer identity taken from the authenticated channel rather than from model-supplied arguments (OWASP LLM06, AWS Builder Center write-up).
8. Evaluate by reading real traces first. Hamel Husain and Shreya Shankar: review 20-50 outputs, annotate at least 30 yourself, build a failure taxonomy, then automate. Binary pass/fail criteria, one judge per failure mode, validated against human labels.
9. Test-set size: about 100 diverse traces to start; 200+ samples with 50-100 failures for a stable defect-rate estimate (Eugene Yan); 100-200 labelled examples per failure mode for an LLM judge (Hamel). Expect to keep growing it from production failures.
10. Measure reliability across repeated runs, not one lucky run. tau-bench's pass^k showed a strong model succeeding on ~61% of retail tasks once but ~25% when all 8 tries must succeed.
11. Silent failures are the worst class: the agent says "done" while the tool failed or was never called. Fix with tool outputs in a fixed shape (ok / data / reason), routing on `ok=false` before the model sees it, read-back from the system of record, and daily reconciliation (n8n community, medium confidence).
12. Hand off to a human on two triggers: repeated failure (retry or step limits) and high-risk/irreversible actions (OpenAI). Make the escalation explicit, with defined conditions, not emergent behaviour (Microsoft Learn, updated 2026-07).
13. Roll out with human review before send, then expand automation per request category as measured reliability earns it (Microsoft Learn; OpenAI).
14. Cost control is mostly design: cheapest model that passes evals (prototype with the strongest model, then step down), cache vetted outputs, retrieve chunks rather than whole documents, cap iterations and tool calls with a guard that lives outside the prompt.
15. Discovery: write the business outcome as a before/after number, the in/out-of-scope list, the handoff conditions and a baseline (time per task, error rate, cost per interaction) before choosing any tool. If nobody can write down what "good" looks like, the design is not ready.

## Practices

### 1. When an agent is the wrong tool; what stays deterministic

- **Rule:** Use an agent only when the task needs judgment on exceptions, has rules too tangled to maintain, or depends on unstructured language; otherwise use a fixed workflow.
  **Why:** OpenAI lists these three conditions and says to validate them before building, since otherwise deterministic logic may suffice. Its examples are refund approval, vendor security reviews and insurance claims.
  **Source:** [OpenAI - A practical guide to building agents](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf) - file dated 2025-04-07.
  **Confidence:** high

- **Rule:** Break complex tasks into small, fixed steps and keep agentic chains short.
  **Why:** The Applied LLMs authors favour deterministic workflows "for now", with the model generating a plan that is then executed predictably; agent reliability falls as step count rises.
  **Source:** [Yan, Bischof, Frye, Husain, Liu, Shankar - What We Learned from a Year of Building with LLMs (Applied LLMs)](https://applied-llms.org/) - 2024-06-08.
  **Confidence:** medium (2024; the field has moved, but no source I read contradicts it)

- **Rule:** Put anything a rule can decide (routing on known intents, thresholds, permission checks, required lookups) in IF/Switch logic, and give the agent only the ambiguous cases.
  **Why:** n8n community advisers say prompt tuning hits a ceiling and that "answered from memory" happens when retrieval is optional; make retrieval a mandatory step before the agent. (Community-sourced; see n8n section.)
  **Source:** [n8n community - Need advice on improving an n8n AI agent workflow](https://community.n8n.io/t/need-advice-on-improving-an-n8n-ai-agent-workflow/302976) - replies 2026-07-13 to 2026-11-13.
  **Confidence:** medium

- **Rule:** Own the control flow: the program decides the next step, loops, retries and stops; the model decides only the content of a step.
  **Why:** HumanLayer's factor 8 and the page's own critique of the naive "LLM picks every next step" loop. The page gives titles only for most factors, so the detail is my reading of the titles.
  **Source:** [HumanLayer (Dex Horthy) - 12-factor agents](https://github.com/humanlayer/12-factor-agents) - undated page.
  **Confidence:** medium

### 2. Structure: single vs routing vs multi-agent, tools, state, memory

- **Rule:** Start with one agent plus tools, and split only when instructions stop being followed or the wrong tool keeps being chosen.
  **Why:** OpenAI says more agents add complexity and overhead, and that a single agent with tools is often enough. Splitting signals: prompts full of nested conditionals, and tool confusion that clearer names and descriptions do not fix.
  **Source:** [OpenAI - A practical guide to building agents](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf) - 2025-04-07.
  **Confidence:** high

- **Rule:** Where you must have several agents, prefer a manager that calls specialists as tools (one agent keeps the conversation) over free handoffs, unless the specialist should fully take over the user.
  **Why:** OpenAI describes the manager pattern for "one agent controls execution and talks to the user" and decentralised handoffs for triage where the specialist takes over. The n8n router-plus-specialists posts follow the manager shape.
  **Source:** [OpenAI - A practical guide to building agents](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf) - 2025-04-07.
  **Confidence:** medium

- **Rule:** Never let sub-agents work from a thin slice of the task; if you split, pass the full relevant context and decisions.
  **Why:** Cognition's two principles: share full traces, and remember every action embeds assumptions that parallel agents cannot see in each other. Its default is a single-threaded linear agent, with a dedicated summariser for very long tasks.
  **Source:** [Walden Yan (Cognition) - Don't Build Multi-Agents](https://cognition.com/blog/dont-build-multi-agents) - 2025-06-12.
  **Confidence:** medium (coding-agent context; see disagreements)

- **Rule:** Keep the tool set small, distinct and well described; ablate and measure.
  **Why:** OpenAI: overlap, not count, drives failure. Huyen: bigger inventories are harder to use and cost context; remove a tool and see whether results drop; count calls per tool to find unused or overused ones; if a tool is misused, improve its description or replace it.
  **Source:** [Chip Huyen - Agents](https://huyenchip.com/2025/01/07/agents.html) - 2025-01-07.
  **Confidence:** high

- **Rule:** Manage the context window deliberately: write state outside it, select only what is relevant, compress, and isolate.
  **Why:** LangChain names these four strategies and four failure modes (poisoning, distraction, confusion, clash; credited to Drew Breunig).
  **Source:** [LangChain team - Context Engineering](https://www.langchain.com/blog/context-engineering-for-agents) - 2025-07-02.
  **Confidence:** medium (a framework, not measured evidence)

- **Rule:** Keep run state and business state in one place and make runs pausable and resumable.
  **Why:** HumanLayer factors 5 and 6 (titles only on the page); needed for approvals that take hours.
  **Source:** [HumanLayer - 12-factor agents](https://github.com/humanlayer/12-factor-agents) - undated.
  **Confidence:** low (titles read, body not available on the page)

### 3. Evaluation in practice

- **Rule:** Begin with error analysis of real transcripts, not with tooling or a rubric.
  **Why:** Hamel and Shankar: review 20-50 outputs, one domain expert as final judge, annotate at least 30 traces yourself, note the first failure in each trace, group notes into a failure taxonomy and count them (their "most important step"), iterate until new traces stop showing new failure types. Writing the rubric first leads to criteria drift. They report spending 60-80% of development time on this.
  **Source:** [Husain and Shankar - AI Evals: Everything You Need to Know](https://hamel.dev/blog/posts/evals-faq/) - 2026-09-18 (updated 2026-09-21).
  **Confidence:** high (strong authors, but the 60-80% figure is self-reported)

- **Rule:** Start with about 100 diverse traces; if you have no traffic, generate synthetic ones from hand-written dimension combinations.
  **Why:** Their synthetic-data recipe: define dimensions, hand-write about 20 combinations, then convert to natural-language messages in a second step. Synthetic data cannot tell you how common a failure is in production and is weak for high-stakes or specialised domains. For sensitive data prefer real traces with permission, then redaction, with synthetic as a last resort.
  **Source:** [Husain and Shankar - AI Evals: Everything You Need to Know](https://hamel.dev/blog/posts/evals-faq/) - 2026-09-18.
  **Confidence:** high

- **Rule:** Use binary pass/fail criteria; get granularity from several binary sub-checks.
  **Why:** Likert scores are inconsistent across annotators and drift to the middle. Report a "pass all" rate and drill down.
  **Source:** [Husain and Shankar - AI Evals](https://hamel.dev/blog/posts/evals-faq/) - 2026-09-18; [Eugene Yan - Product Evals in Three Simple Steps](https://eugeneyan.com/writing/product-evals/) - 2025-11-23.
  **Confidence:** high

- **Rule:** Use code assertions first (valid JSON, correct tool and arguments, required or forbidden phrases, record actually changed); use an LLM judge only for subjective failures, one judge per failure mode.
  **Why:** Cheaper, deterministic, and runnable on every change. Applied LLMs suggests starting with a few assertions built from real production inputs and outputs.
  **Source:** [Husain and Shankar](https://hamel.dev/blog/posts/evals-faq/) - 2026-09-18; [Applied LLMs](https://applied-llms.org/) - 2024-06-08.
  **Confidence:** high

- **Rule:** Calibrate every LLM judge against human labels on held-out data before trusting it, and report true positive rate and true negative rate, not plain accuracy.
  **Why:** Hamel and Shankar: label 100-200 examples per failure mode, split roughly 10-20% train, 40-45% dev and 40-45% test, with 30-50 passes and 30-50 fails in dev and test; a large dev-to-test drop suggests overfitting. Yan: split about 75/25, prioritise recall on the failure class, track Cohen's kappa (0.4-0.6 substantial, above 0.7 excellent) and compare to human-human agreement, which is often only 0.2-0.3; for pairwise judging, swap order to catch position bias.
  **Source:** [Husain and Shankar](https://hamel.dev/blog/posts/evals-faq/) - 2026-09-18; [Eugene Yan](https://eugeneyan.com/writing/product-evals/) - 2025-11-23.
  **Confidence:** high

- **Rule:** Size the set for the question: at least 50-100 failures within 200+ samples to estimate a defect rate; expect the set to grow beyond 100 and refresh with 100 new production traces every 2-4 weeks.
  **Why:** Yan's example: 200 samples at a 3% defect rate gives roughly plus or minus 2.4 points; 400 gives about 1.7. Hamel: review 10-20 outliers weekly between cycles.
  **Source:** [Eugene Yan](https://eugeneyan.com/writing/product-evals/) - 2025-11-23; [Husain and Shankar](https://hamel.dev/blog/posts/evals-faq/) - 2026-09-18.
  **Confidence:** high

- **Rule:** Do not aim for a 100% pass rate on the eval set; a suite that never fails is not testing hard enough.
  **Why:** Stated by Hamel and Shankar.
  **Source:** [Husain and Shankar](https://hamel.dev/blog/posts/evals-faq/) - 2026-09-18.
  **Confidence:** medium

- **Rule:** Re-run each case several times and score consistency, and evaluate agent steps (valid tool, valid arguments, correct values, goal met, honest success claim), not only the final text.
  **Why:** tau-bench's pass^k exposes inconsistency that pass@1 hides. Huyen lists five planning failure classes and suggests tracking valid-plan rate, attempts to a valid plan and per-class error rates, plus steps, cost and time per task. A 2026 single-author preprint reports pass@1 overstating reliability by 20-40% (treat cautiously).
  **Source:** [Yao et al. - tau-bench](https://arxiv.org/abs/2406.12045) - 2024; [Chip Huyen - Agents](https://huyenchip.com/2025/01/07/agents.html) - 2025-01-07.
  **Confidence:** medium-high

- **Rule:** Regression-test on records, not transcripts: define the expected end state per case and diff the system of record after every prompt or model change.
  **Why:** An n8n thread participant points out that read-backs catch "nothing happened" but miss "the wrong thing happened"; (community-sourced).
  **Source:** [n8n community - Has your agent ever claimed it did something that didn't actually happen?](https://community.n8n.io/t/has-your-agent-ever-claimed-it-did-something-that-didnt-actually-happen/316129) - 2026-09-24 to 2026-10-27.
  **Confidence:** medium

### 4. Reliability: failure modes and mitigations

- **Rule:** Loops and repeated tool calls: set a low iteration cap, give the model an explicit stop rule, and enforce budgets outside the prompt.
  **Why:** n8n users report agents re-calling the same tool 10-20 times until the cap, sometimes when memory is enabled; one fix was a prompt rule that an empty result is a valid final result; another was a shared guard sub-workflow that checks a counter in Postgres/Redis before expensive tools. The iteration cap is a safety net, not a budget (community-sourced).
  **Source:** [n8n community - AI Agent keeps calling same tool with same parameters](https://community.n8n.io/t/ai-agent-keeps-calling-same-tool-with-same-parameters/196961) - 2025-09-30 to 2025-12-26; [Max Tool Interactions request](https://community.n8n.io/t/feat-ai-tools-add-max-tool-interactions-to-ai-agent-nodes-to-prevent-infinite-loops/295587) - 2026-05-13.
  **Confidence:** medium

- **Rule:** Tool misuse and hallucinated identifiers: validate the plan and each tool call against the real tool list and argument schema before executing, and take identifiers from lookups, not from the model's memory.
  **Why:** Huyen's failure classes: nonexistent tool, valid tool with bad parameters, valid tool with wrong values. She recommends rule-based or AI validation of plans before execution. Validating at sub-workflow boundaries is the n8n equivalent (community-sourced).
  **Source:** [Chip Huyen - Agents](https://huyenchip.com/2025/01/07/agents.html) - 2025-01-07.
  **Confidence:** medium-high

- **Rule:** Silent failure and false "done": return tool results in a fixed envelope (ok, data, reason), route on `ok=false` with an IF node before the model sees the result, separate "no rows" from "timeout" from "no permission", and read the system of record back after important actions.
  **Why:** Community threads describe agents reporting "email sent" or "refund processed" with a clean trace and no real effect, caused by sub-workflows swallowing errors, HTTP 200 with a failure body, or the agent never calling the tool. Mitigations were stop-and-error on failed read-back, a daily reconciliation workflow, and hard 401/403 errors so permission-filtered empty results are not mistaken for "nothing found". Two posters are promoting products; one "real case" was admitted to be simulated. The envelope and read-back ideas are generic engineering and consistent across independent repliers.
  **Source:** [n8n community - Your AI agent said "done" but the tool quietly failed](https://community.n8n.io/t/your-ai-agent-said-done-but-the-tool-under-it-quietly-failed-and-it-answered-anyway/301674) - 2026-07-01 to 2026-09-04; [thread 316129](https://community.n8n.io/t/has-your-agent-ever-claimed-it-did-something-that-didnt-actually-happen/316129) - 2026-09-24 to 2026-10-27.
  **Confidence:** medium

- **Rule:** Context overflow and poisoning: keep tool output short, compact errors into a brief note, and drop what is no longer needed rather than appending everything.
  **Why:** LangChain's failure modes (poisoning, distraction, confusion, clash) and HumanLayer's factors 3 and 9 (titles only).
  **Source:** [LangChain - Context Engineering](https://www.langchain.com/blog/context-engineering-for-agents) - 2025-07-02.
  **Confidence:** medium

- **Rule:** Add a fallback for "I don't know" and withhold outputs that fail a groundedness check.
  **Why:** Applied LLMs: hallucination persists; pair reasoning prompts with a factual-consistency check, define a fallback when retrieval finds nothing, and log blocked outputs.
  **Source:** [Applied LLMs](https://applied-llms.org/) - 2024-06-08.
  **Confidence:** medium

- **Rule:** Scope conversation memory per user.
  **Why:** One agency write-up warns that default or shared session IDs can leak memory between users; derive the ID from a user identifier. Author sells n8n builds and reports no methodology; the practice itself is standard.
  **Source:** [Ankit Dhiman - Building Production Multi-Agent Workflows in n8n](https://dev.to/ankitdhiman/building-production-multi-agent-workflows-in-n8n-what-50-deployments-taught-us-foi) - May (year not stated; likely 2026).
  **Confidence:** low-medium

### 5. Security

- **Rule:** Treat prompt injection as unsolved; design so a successful injection cannot cause a consequential action.
  **Why:** OWASP says it is unclear whether prevention is fully possible and lists mitigations that reduce impact. Willison: vendor claims of catching 95% of attacks are a failing grade in security. The "Attacker Moves Second" paper (14 authors, 2025-10-10) bypassed 12 published defenses at over 90% with adaptive attacks and 100% with human red-teaming.
  **Source:** [OWASP - LLM01 Prompt Injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/) - 2025 edition; [Simon Willison - The lethal trifecta](https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/) - 2025-06-16; [Willison - New prompt injection papers](https://simonwillison.net/2025/Nov/2/new-prompt-injection-papers/) - 2025-11-02.
  **Confidence:** high

- **Rule:** Break the trifecta: in any one session do not combine untrusted input, private data and state-changing or outbound ability; if a task needs all three, split it into separate sessions or require human approval.
  **Why:** Willison's trifecta covers exfiltration; Meta's Rule of Two adds state change and says an agent should hold at most two of the three properties per session. Willison calls it the best practical advice available, but notes untrusted input plus state change can still harm.
  **Source:** [Meta - Agents Rule of Two](https://ai.meta.com/blog/practical-ai-agent-security/) - 2025-10-31; [Willison](https://simonwillison.net/2025/Nov/2/new-prompt-injection-papers/) - 2025-11-02.
  **Confidence:** high

- **Rule:** Prefer structural patterns over filters: action-selector, plan-then-execute, map-reduce over untrusted content, dual-LLM, code-then-execute, and context minimisation.
  **Why:** Willison summarises six design patterns from a paper; the shared idea is that untrusted content cannot influence which actions run. Most are heavy for a no-code build; plan-then-execute and action-selector are the practical ones (my judgment).
  **Source:** [Simon Willison - Design patterns for securing LLM agents](https://simonwillison.net/2025/Jun/13/prompt-injection-design-patterns/) - 2025-06-13.
  **Confidence:** medium-high

- **Rule:** Minimise functionality, permissions and autonomy of every tool; avoid open-ended tools (arbitrary SQL, shell, URL fetch); act as the end user with the narrowest scope; make the downstream system check every request.
  **Why:** OWASP LLM06 Excessive Agency lists these as the fixes for hallucination- or injection-triggered misuse, plus rate limits and logging as partial damage control.
  **Source:** [OWASP - LLM06:2025 Excessive Agency](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/) - 2025.
  **Confidence:** high

- **Rule:** Minimum controls for a customer-facing agent with database write access: (1) a dedicated low-privilege DB role, no DDL, no superuser, read and write separated; (2) a fixed allowlist of parameterised tools (e.g. "create booking", "get my orders") instead of model-written SQL; (3) customer identity from the channel or session, never a model argument; (4) row and result limits in the query; (5) human approval, tied to exact target and values, for destructive or high-value writes; (6) audit log of user, tool, target, result, timestamp; (7) input and output filters as a supplement only; (8) adversarial tests (injection in messages, attempts to read other customers) in the eval set.
  **Why:** Combines OWASP LLM01 and LLM06 with the AWS Builder Center write-up. Item 8 follows OWASP's advice to test adversarially and treat the model as an untrusted user.
  **Source:** [Aryan Kumar - Your AI Agent Has Access to Your Database (AWS Builder Center)](https://builder.aws.com/content/3La2mz9lWjycjg4NpIw6SgDy1uh/your-ai-agent-has-access-to-your-database-what-could-go-wrong) - 2025-11-03 (page states 2026-11-03 in my read; treat date as unclear); [OWASP LLM01](https://genai.owasp.org/llmrisk/llm01-prompt-injection/); [OWASP LLM06](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/).
  **Confidence:** high for the principles; medium for the specific list, which is my synthesis.

- **Rule:** Use layered guardrails (relevance, safety/jailbreak, PII, moderation, rules-based filters, output validation, tool risk ratings) and add them from observed failures, but never as the only defence.
  **Why:** OpenAI calls guardrails layered and says they must be paired with authentication, authorisation and access controls. It also suggests rating each tool low/medium/high by read/write, reversibility, permissions and financial impact, and using the rating to trigger checks or human review.
  **Source:** [OpenAI - A practical guide to building agents](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf) - 2025-04-07.
  **Confidence:** high

- **Rule:** Know the framework names for audit conversations: OWASP Top 10 for LLM Applications 2025 (LLM01 Prompt Injection through LLM10 Unbounded Consumption, including LLM06 Excessive Agency) and OWASP Top 10 for Agentic Applications (ASI01-ASI10, published 2025-12-09).
  **Why:** Useful vocabulary for client security questionnaires. I could confirm only some ASI names (ASI02 Tool Misuse & Exploitation, ASI03 Identity & Privilege Abuse, ASI04 Agentic Supply Chain, ASI06 Memory & Context Injection) from a secondary source.
  **Source:** [OWASP GenAI - LLM Top 10](https://genai.owasp.org/llm-top-10/); [Palo Alto Networks (Patel, Koren) - OWASP Agentic AI Security](https://paloaltonetworks.com/blog/cloud-security/owasp-agentic-ai-security/) - 2025-12-10.
  **Confidence:** medium

### 6. Human in the loop and escalation

- **Rule:** Define handoff triggers up front: exceeding retry or failure limits, and high-risk actions (cancelling orders, large refunds, payments) until trust is earned.
  **Why:** OpenAI's two triggers; human intervention also gives early failure discovery and builds the eval set.
  **Source:** [OpenAI - A practical guide to building agents](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf) - 2025-04-07.
  **Confidence:** high

- **Rule:** Write the escalation conditions and the boundary map (needs approval / fully automated / off-limits) into the design; add content triggers such as low confidence, legal or safety mentions, and sentiment below a threshold.
  **Why:** Microsoft says escalation must be explicit, not emergent; start with human review before send, then widen automation per request type as reliability is shown. Its example metrics include escalation correctness.
  **Source:** [Microsoft Learn - Plan outcomes and success metrics](https://learn.microsoft.com/en-us/training/modules/plan-design-ai-agent-solution/2-plan-outcomes-success-metrics) - updated 2026-07-17.
  **Confidence:** medium-high (vendor training material, but consistent with others)

- **Rule:** Ask humans through a tool call and make the run pausable; for approvals, store a pending proposal and bind the approval to exact target and values.
  **Why:** HumanLayer factor 7 (title only); AWS write-up on pending proposals; an n8n agency write-up uses a review sheet with Pending status plus a Wait node and an alert for items that sit too long.
  **Source:** [HumanLayer](https://github.com/humanlayer/12-factor-agents) - undated; [AWS Builder Center](https://builder.aws.com/content/3La2mz9lWjycjg4NpIw6SgDy1uh/your-ai-agent-has-access-to-your-database-what-could-go-wrong) - see above.
  **Confidence:** medium

- **Rule:** Design the interface so people can review, correct or accept suggestions, and capture those signals as feedback.
  **Why:** Applied LLMs: keeps humans central and generates data for evals.
  **Source:** [Applied LLMs](https://applied-llms.org/) - 2024-06-08.
  **Confidence:** medium

### 7. Cost and latency

- **Rule:** Prototype with the strongest model, set an eval baseline, then swap in smaller models task by task and keep what still passes.
  **Why:** OpenAI: simple retrieval or classification can use small, fast models; use a stronger one for decisions such as refund approval.
  **Source:** [OpenAI - A practical guide to building agents](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf) - 2025-04-07.
  **Confidence:** high

- **Rule:** Cache outputs that already passed guardrails, keyed by stable IDs, and normalise open-ended inputs to raise hit rate.
  **Why:** Applied LLMs.
  **Source:** [Applied LLMs](https://applied-llms.org/) - 2024-06-08.
  **Confidence:** medium

- **Rule:** Track steps, cost and time per task, and validate plans before running them so doomed runs are not paid for; accept that reflection loops add latency and tokens.
  **Why:** Huyen.
  **Source:** [Chip Huyen - Agents](https://huyenchip.com/2025/01/07/agents.html) - 2025-01-07.
  **Confidence:** medium

- **Rule:** Retrieve a few chunks instead of passing whole documents; cap concurrency and use backoff on AI-heavy webhooks.
  **Why:** An agency article claims about $0.08 vs $0.004 per query for a 50-page policy; the figures are unsourced, but direction is standard. OWASP lists unbounded consumption as LLM10.
  **Source:** [Dhiman](https://dev.to/ankitdhiman/building-production-multi-agent-workflows-in-n8n-what-50-deployments-taught-us-foi) - May, year not stated.
  **Confidence:** low (numbers) / medium (direction)

### 8. Discovery and requirements (feeds the client interview)

- **Rule:** Start from the business outcome stated as a before/after number, then scope, handoffs, requirements and metrics; only then choose tools.
  **Why:** Microsoft's sequence: outcome (for example first response in under two hours with policy-aligned accuracy), scope with an explicit out-of-scope list, handoff conditions, functional requirements (grounded answers, citations, latency) and safety requirements (no unauthorised commitments, no legal or medical advice) written as acceptance criteria. "If the team can't write down what good looks like", design is not done.
  **Source:** [Microsoft Learn - Plan outcomes and success metrics](https://learn.microsoft.com/en-us/training/modules/plan-design-ai-agent-solution/2-plan-outcomes-success-metrics) - updated 2026-07-17.
  **Confidence:** medium-high

- **Rule:** Capture a baseline before building: time per task, error rate, cost per interaction; estimate if nothing is measured.
  **Why:** Without a baseline you cannot show improvement; track adoption rate from day one.
  **Source:** [Microsoft Learn](https://learn.microsoft.com/en-us/training/modules/plan-design-ai-agent-solution/2-plan-outcomes-success-metrics) - 2026-07-17.
  **Confidence:** medium-high

- **Rule:** Interview for: the current process step by step, what it costs, who is affected, what was tried before; tools and platforms with API access and plan tier, who controls access, where data lives, compliance; what "done" looks like, timeline, budget, final approver, post-launch support. Collect a written workflow, a tool inventory (tool, plan, API yes/no/unknown, owner, data size, compliance), a done definition and a named approver; resolve every "unknown" before quoting.
  **Why:** This is one consultant's 15-question structure; the gating thresholds are unvalidated and the post promotes paid products. The list is still a useful checklist.
  **Source:** [Dheeraj Sharma - Stop Asking Clients What They Want In AI Automations (GenAI Unplugged)](https://genaiunplugged.substack.com/p/ai-automation-client-discovery-questions) - 2026-09-17.
  **Confidence:** low-medium

- **Rule:** Turn existing operating procedures, support scripts and policy documents into the agent's instructions, with one action per step and branches for missing information; collect real past conversations as the first eval set.
  **Why:** OpenAI recommends this and gives a prompt for converting a help-center article into numbered routines. Hamel recommends real traces over synthetic ones. The transcript-collection step is my synthesis.
  **Source:** [OpenAI - A practical guide to building agents](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf) - 2025-04-07; [Husain and Shankar](https://hamel.dev/blog/posts/evals-faq/) - 2026-09-18.
  **Confidence:** medium-high

- **Rule:** Start narrow, prove value, then widen scope; re-approve scope changes.
  **Why:** Microsoft's rule of thumb; PMI makes a similar argument that success and measurement come before tool choice (the PMI page returned 403 and I only saw a search snippet, so that part is unverified).
  **Source:** [Microsoft Learn](https://learn.microsoft.com/en-us/training/modules/plan-design-ai-agent-solution/2-plan-outcomes-success-metrics) - 2026-07-17.
  **Confidence:** medium

## Where sources disagree

- **Single agent vs multi-agent.** OpenAI recommends maximising one agent first but documents manager and handoff patterns for when tools or logic grow. Cognition (2025-06-12) argues against multi-agent designs at present because context is split. n8n community builders commonly recommend a thin router with small specialists. Working reconciliation: single agent by default; split on measured tool confusion; if you split, use a manager with specialists that return results and pass full context. Cognition's evidence comes from coding agents, which differ from business chat agents.
- **Guardrails vs architecture for security.** OpenAI treats layered guardrails (classifiers, moderation, regex) as a core defence. Willison and the Oct 2025 adaptive-attack paper say filter-style defenses are bypassed and should not be relied on; they favour removing capability combinations. The OpenAI guide (April 2025) predates the paper. Treat filters as hygiene, not as the boundary.
- **Is the Rule of Two safe enough?** Meta presents it as practical guidance; Willison endorses it but says untrusted input plus state change is not safe. Use it as a minimum, not a certificate.
- **Prompt-level fixes vs structural fixes.** Some n8n replies fixed loops with system-prompt rules; others report prompt rules stop working after updates or under long context, and recommend enforcement in the workflow. Evidence is anecdotal on both sides; structural enforcement is more robust.
- **Judge model choice.** Hamel and Shankar say using the same model as the application can be fine if it validates well; Yan stresses comparing to human agreement and swapping order for pairwise tests. Not contradictory, but the factory must pick one protocol; validation against humans is the common core.
- **How strict to be on pass rates.** Hamel and Shankar warn against chasing 100%; OpenAI and Microsoft frame accuracy targets (e.g. 90% policy alignment). Reconcile by setting per-failure-mode thresholds, with severity-based blockers.
- **Sub-workflow vs inline tools (n8n).** Community members split: inline is fastest and shares context; sub-workflows give reuse and isolated testing; MCP is suggested to declutter. No measured comparison exists.

## n8n community patterns (community-sourced)

Everything here comes from forum threads or individual write-ups, not controlled evidence. Verify against current n8n docs before use.

- **Message buffering for chat channels (debounce).** Each incoming message starts its own execution, so rapid bursts produce several replies. Two reproducible designs: (a) Redis: push each message to a per-chat buffer key, write a "last timestamp" key, wait about 10 seconds, re-read the timestamp, stop if a newer message arrived, otherwise send the joined buffer to the agent, then clear keys (post by Amoya_studio, 2025-11-23; no lock or per-chat key detail given); (b) native Data Table: store message with chat ID and timestamp, Wait 5-8 seconds, check whether this is the newest row, join and delete rows, then call the agent (thread started 2026-08-22). Pitfalls named there: waits under 65 seconds are held in memory (check current docs), concurrent-write behaviour is not documented so stress-test with fast double-sends, key everything by chat ID. A community node for Redis debounce exists; its author disclosed their involvement and another thread reports it still ran multiple times (unverified).
  Sources: [Amoya_studio post](https://community.n8n.io/t/whatsapp-debounce-flow-combine-multiple-rapid-messages-into-one-ai-response-using-redis-n8n/225494) - 2025-11-23; [The easiest way to handle chatbot messages](https://community.n8n.io/t/the-easiest-way-to-handle-chatbot-messages/308898) - 2026-08-22/27.
  Confidence: medium.
- **Router plus specialists via sub-workflows.** A main agent only picks a specialist and passes a clear goal; each specialist is a sub-workflow with its own agent and tools; sub-agents act only on explicit input. Advisers add: a tight 3-tool agent beats a big one, use Switch nodes where rules suffice, give each branch a suitable model, check item counts at each handoff, log which tools were called, and note that the classify-then-route step itself can stay fragile (measure by branch and request type).
  Sources: [King_Samuel_David - multi-agent system with sub-workflows](https://community.n8n.io/t/how-i-built-a-multi-agent-ai-system-in-n8n-using-sub-workflows-example/120176) - 2025-05-24 (author says it is incomplete); [Need advice on improving an n8n AI agent workflow](https://community.n8n.io/t/need-advice-on-improving-an-n8n-ai-agent-workflow/302976) - 2026-07 to 2026-11.
  Confidence: medium-low.
- **Tools as sub-workflows.** Build each tool as a small reusable workflow; start inline for speed, extract when reused or heavy; MCP can expose them. Validate inputs at each boundary because model-generated arguments can be malformed.
  Source: [Best practice for building AI agent tools](https://community.n8n.io/t/best-practice-for-building-ai-agent-tools-built-in-nodes-or-call-workflow/114224) - 2025-05-12.
  Confidence: medium-low.
- **Loop and cost guards.** Max Iterations is only a ceiling. A feature request for a per-tool cap (2026-05-13) was still open as of the thread; workarounds are a counter checked before paid calls, a shared guard sub-workflow querying Postgres/Redis, a sub-agent with max iterations of 1, a planner pattern, or human approval before costly tools. Sample guard workflows were not confirmed tested.
  Source: [Max Tool Interactions request](https://community.n8n.io/t/feat-ai-tools-add-max-tool-interactions-to-ai-agent-nodes-to-prevent-infinite-loops/295587).
  Confidence: medium-low.
- **Memory pitfalls.** Reports that enabled memory triggers repeated or skipped tool calls (agent copies earlier successful calls instead of calling again). Mitigation proposed: separate decision from execution, so the agent decides and a fixed node executes. Also scope session ID per user.
  Sources: [thread 196961](https://community.n8n.io/t/ai-agent-keeps-calling-same-tool-with-same-parameters/196961); [thread 316129](https://community.n8n.io/t/has-your-agent-ever-claimed-it-did-something-that-didnt-actually-happen/316129).
  Confidence: medium-low.
- **Error handling and review gates.** Wire error outputs on HTTP and AI nodes into a dead-letter table plus alert (node-level routing catches partial batch failures a global error workflow misses), human review gate with Pending status for customer-facing, regulated or financial output, 10x volume test before launch. Source is an agency article with unsupported numbers; the checklist is the useful part.
  Source: [Dhiman](https://dev.to/ankitdhiman/building-production-multi-agent-workflows-in-n8n-what-50-deployments-taught-us-foi).
  Confidence: low-medium.
- **Natural-language-to-SQL in n8n.** Forum advice is guardrails, read-only access, query validation and limited schema visibility; n8n-specific write-ups on a customer-facing write-access design were thin. Use the fixed-tool pattern from the security section instead.
  Confidence: low.

## Could not verify

- **Google agent white papers.** I did not read Google's "Agents Companion" or other white papers directly (the one secondary page returned 403). Only search-result snippets and a vendor summary were seen, so no Google claim is used above. Not found: a primary Google production-agents source read in full.
- **OWASP Top 10 for Agentic Applications.** Official page lists only a download; I could confirm the publication date (2025-12-09) and four ASI names from a secondary blog, not the full list or any "least agency" wording.
- **HumanLayer 12-factor agents.** The landing page gives titles only for most factors; descriptions of factors 5, 6, 7, 9, 10 are inferred from titles. The detail pages were not read. Page date not found.
- **Lilian Weng and Eugene Yan's other posts; Applied LLMs part on operations/strategy.** Not read; Applied LLMs read up to the last ~6,000 characters of the page.
- **Hamel and Shankar's multi-turn, RAG and agentic-workflow eval sections** were cut off in what I received (about 57,000 characters unread). Their agent-specific eval advice is therefore not captured.
- **Willison 2026 updates.** I found a tag index implying June 2026 posts on the trifecta but did not read them; no 2026 revision of the trifecta or Rule of Two was confirmed.
- **PMI "before you build an AI agent" (2026-12-01).** 403; only a search snippet.
- **AWS Builder Center date.** My fetch summary said 2026-11-03; I could not independently confirm the year from the page.
- **Latency specifics.** No practitioner source I read gave concrete, tested latency targets or streaming/parallel-call techniques for agents. Not found.
- **n8n platform facts** (65-second Wait threshold, Data Table concurrency, Max Iterations default) are as stated by forum posters and need checking against n8n documentation.
- **Quantitative production claims** from agency posts (reply-rate gains, failed-call counts, per-query costs) are unsupported and excluded from the rules.
- **tau-bench 2026 follow-up (ReliabilityBench):** single-author preprint, numbers not checked.

## Sources

| Author | Title | URL | Date |
|---|---|---|---|
| OpenAI | A practical guide to building agents | https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf | 2025-04-07 (PDF metadata) |
| OpenAI | Agents SDK guardrails docs | https://openai.github.io/openai-agents-python/guardrails/ | undated |
| Meta | Agents Rule of Two | https://ai.meta.com/blog/practical-ai-agent-security/ | 2025-10-31 |
| Simon Willison | The lethal trifecta | https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/ | 2025-06-16 |
| Simon Willison | Design patterns for securing LLM agents | https://simonwillison.net/2025/Jun/13/prompt-injection-design-patterns/ | 2025-06-13 |
| Simon Willison | New prompt injection papers | https://simonwillison.net/2025/Nov/2/new-prompt-injection-papers/ | 2025-11-02 |
| OWASP GenAI | LLM Top 10 (2025) | https://genai.owasp.org/llm-top-10/ | 2025 |
| OWASP GenAI | LLM01 Prompt Injection | https://genai.owasp.org/llmrisk/llm01-prompt-injection/ | 2025 |
| OWASP GenAI | LLM06 Excessive Agency | https://genai.owasp.org/llmrisk/llm062025-excessive-agency/ | 2025 |
| Jaimin Patel, Elad Koren (Palo Alto Networks) | OWASP Top 10 for Agentic Applications 2026 | https://paloaltonetworks.com/blog/cloud-security/owasp-agentic-ai-security/ | 2025-12-10 |
| Hamel Husain, Shreya Shankar | AI Evals: Everything You Need to Know | https://hamel.dev/blog/posts/evals-faq/ | 2026-09-18 |
| Eugene Yan | Product Evals in Three Simple Steps | https://eugeneyan.com/writing/product-evals/ | 2025-11-23 |
| Yan, Bischof, Frye, Husain, Liu, Shankar | What We Learned from a Year of Building with LLMs | https://applied-llms.org/ | 2024-06-08 |
| Chip Huyen | Agents | https://huyenchip.com/2025/01/07/agents.html | 2025-01-07 |
| LangChain team | Context Engineering | https://www.langchain.com/blog/context-engineering-for-agents | 2025-07-02 |
| Walden Yan (Cognition) | Don't Build Multi-Agents | https://cognition.com/blog/dont-build-multi-agents | 2025-06-12 |
| Dex Horthy (HumanLayer) | 12-factor agents | https://github.com/humanlayer/12-factor-agents | undated |
| Yao et al. | tau-bench | https://arxiv.org/abs/2406.12045 | 2024 (via search result) |
| Microsoft Learn | Plan outcomes and success metrics | https://learn.microsoft.com/en-us/training/modules/plan-design-ai-agent-solution/2-plan-outcomes-success-metrics | updated 2026-07-17 |
| Dheeraj Sharma | Stop Asking Clients What They Want In AI Automations | https://genaiunplugged.substack.com/p/ai-automation-client-discovery-questions | 2026-09-17 |
| Aryan Kumar (AWS Builder Center) | Your AI Agent Has Access to Your Database. What Could Go Wrong? | https://builder.aws.com/content/3La2mz9lWjycjg4NpIw6SgDy1uh/your-ai-agent-has-access-to-your-database-what-could-go-wrong | 2026-11-03 (unconfirmed) |
| Ankit Dhiman | Building Production Multi-Agent Workflows in n8n | https://dev.to/ankitdhiman/building-production-multi-agent-workflows-in-n8n-what-50-deployments-taught-us-foi | May, year not stated |
| Amoya_studio (n8n community) | WhatsApp Debounce Flow with Redis | https://community.n8n.io/t/whatsapp-debounce-flow-combine-multiple-rapid-messages-into-one-ai-response-using-redis-n8n/225494 | 2025-11-23 |
| Asha_Naon and repliers (n8n community) | The easiest way to handle chatbot messages | https://community.n8n.io/t/the-easiest-way-to-handle-chatbot-messages/308898 | 2026-08-22 |
| Mikkel_Bo_Hansen and repliers (n8n community) | AI Agent keeps calling same tool with same parameters | https://community.n8n.io/t/ai-agent-keeps-calling-same-tool-with-same-parameters/196961 | 2025-09-30 |
| Leonardo Turque (n8n community) | Max Tool Interactions feature request | https://community.n8n.io/t/feat-ai-tools-add-max-tool-interactions-to-ai-agent-nodes-to-prevent-infinite-loops/295587 | 2026-05-13 |
| Aditya_24 and repliers (n8n community) | Has your agent ever claimed it did something that didn't happen? | https://community.n8n.io/t/has-your-agent-ever-claimed-it-did-something-that-didnt-actually-happen/316129 | 2026-09-24 |
| dima_automation and repliers (n8n community) | Your AI agent said "done" but the tool quietly failed | https://community.n8n.io/t/your-ai-agent-said-done-but-the-tool-under-it-quietly-failed-and-it-answered-anyway/301674 | 2026-07-01 |
| Fabi-SPL, Michael_Frostbutter, Anuj_Gusain and others (n8n community) | Need advice on improving an n8n AI agent workflow | https://community.n8n.io/t/need-advice-on-improving-an-n8n-ai-agent-workflow/302976 | 2026-07-13 to 2026-11-13 |
| King_Samuel_David (n8n community) | How I built a multi-agent AI system in n8n using sub-workflows | https://community.n8n.io/t/how-i-built-a-multi-agent-ai-system-in-n8n-using-sub-workflows-example/120176 | 2025-05-24 |
| Kuzry and repliers (n8n community) | Best practice for building AI agent tools | https://community.n8n.io/t/best-practice-for-building-ai-agent-tools-built-in-nodes-or-call-workflow/114224 | 2025-05-12 |
