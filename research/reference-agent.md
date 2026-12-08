# Reference agent study: a production lead-capture chat agent

Read-only study of the owner's production WhatsApp + Instagram lead assistant (n8n workflow, last updated 2026-12-01, active). Purpose: seed the Agents Factory playbook for chat agents. Secrets, ids, phone numbers, emails and URLs are deliberately omitted. Where the sub-workflow of a tool is embedded in the main workflow JSON, it was read from there (no separate workflow ids to follow).

The agent is a named persona, the virtual commercial assistant of a packaging and printing company (Argentina, Spanish rioplatense). Its job is lead capture: gather contact data and product/quantity, register a lead in a CRM, never quote prices, hand off to a human advisor.

---

## 1. Shape

**Triggers (3):**
- `Webhook Instagram` (typeVersion 2, POST, path with a long random token). Receives events forwarded by an in-house CRM/messaging platform, not directly from Meta.
- `Webhook WhatsApp` (typeVersion 2, POST, fixed path). Meta WhatsApp Cloud API events. Both webhooks are set to respond immediately ("Workflow got started."), so Meta never waits on the agent.
- `Cada 30 min (9 a 21, lun a sáb)` (schedule, cron `7,37 9-20 * * 1-6`): reminders and abandonment sweep.

**Walk-through, incoming message to reply:**
1. Webhook receives the event. Instagram goes first through `Instagram: Validar aviso` (format, timestamp within 5 minutes, event name, org, channel) and `Instagram: Firma y cuenta` (HMAC check inside Postgres).
2. `Normalizar` (Code) flattens both channels into one object: `wa_id`, `profile_name`, `message_id`, `phone_id`, `channel`, `tipo`, `texto`, `media_id/media_url`, `caption`. Status updates and echoes return nothing.
3. `Redis GET Pausa` + `¿Bot activo?`: if key `pausa:<wa_id>` is set the message is dropped (human takeover switch).
4. `Redis Dedupe` (INCR on `seen:<message_id>`, TTL 24h) -> `Verificar Dedupe` -> `¿Mensaje nuevo?` (count must equal 1).
5. Media routing: `¿Es audio?` / `¿Es imagen?` (plus Instagram-specific variants). Audio: download from Meta (2 HTTP calls) -> `Groq Whisper` -> `Mapear Transcript`. Image: download -> `Preparar Imagen` -> `Claude Visión` -> `Mapear Imagen`. Everything ends as plain text.
6. Debounce: `Marcar Turno` (unique token) -> `Redis SET Turno` (TTL 120s) -> `Redis PUSH Buffer` -> `Wait 15s` -> `Redis GET Turno` -> `Chequear Turno` (only the latest branch survives) -> `Redis GET Buffer` -> `Redis DEL Buffer` -> `Consolidar` (joins buffered texts with newlines into `chatInput`).
7. `PG Upsert Conversación`: upserts the conversation row, returns state, pending summary, reminder flag, CRM contact id, and whether the cycle restarted.
8. `Preparar Turno` merges row + turn. `¿Contacto ya sincronizado?` -> if no CRM contact id: Instagram looks it up in Postgres, WhatsApp searches the CRM by phone; `Crear Contacto CRM` if missing; `PG Guardar Contact Id`.
9. `¿Reinició ciclo?` -> `Limpiar Memoria` (memory manager, delete all) when a conversation restarts after abandonment or 2h after a confirmed lead.
10. `Contexto del agente` (Code) builds `nota_interna` (rules for this turn: channel, story replies, previous lead). `Detectar formulario publicidad` parses ad-form messages.
11. `¿Formulario completo?`: valid ad form -> deterministic lead creation without the model (section 5); otherwise -> `AI Agent`.
12. `AI Agent` (Claude + Postgres memory + 2 tools) produces text.
13. `Preparar Envío` splits to channel limits -> `Revisar lenguaje` (banned-word filter) -> `¿Es Instagram?` -> `Send message` (WhatsApp) or token lookup + `Send Instagram`.
14. `PG Marcar bot_at` stamps `last_outbound_at`. In parallel, `PG Limpiar Turno Memoria` strips the internal context block from the stored human message and `PG Sincronizar Respuesta Memoria` overwrites the stored AI message with the post-filter text.

**Diagram:**
```
WA webhook -------------------------+
IG webhook -> validate -> HMAC(db) -+-> Normalizar -> pause? -> dedupe(Redis)
   -> audio: Meta dl -> Groq Whisper --+
   -> image: Meta dl -> Claude vision -+-> text
   -> debounce (Redis list + turn token + Wait 15s) -> Consolidar
   -> upsert conversation (PG) -> CRM contact sync -> restart cycle? (clear memory)
   -> context notes -> ad-form detector --complete--> deterministic lead flow ---+
                                         \--else--> AI Agent <- Claude, PG memory,
                                                    tools: iniciar_nueva_consulta (PG), crear_lead (sub-workflow)
   -> split by channel -> language filter -> send WA | send IG -> stamp outbound; clean memory
Schedule 30 min -> claim reminders (SKIP LOCKED) -> send ; mark abandoned (>24h)
```

**Node count:** 107 in the main workflow (4 sticky notes, 103 functional). Embedded tool sub-workflow: 15 more nodes. Types: Code v2 x32, IF v2.2 x20, HTTP Request v4.2 x14, Postgres v2.6 x14 (+ v2.7 x1), Redis v1 x7, Webhook v2 x2, WhatsApp v1.1 x2, NoOp v1 x2, Wait v1.1, Schedule Trigger v1.2, Stop and Error v1, Sticky Note v1 x4; LangChain: Agent v1.7, Anthropic Chat Model v1.6, Postgres Chat Memory v1.3, Memory Manager v1.1, Tool Workflow v1.3, Postgres Tool v2.6.

**Sub-workflows:** one, `crear_lead`, as a Tool Workflow with `source: parameter` (the sub-workflow JSON is embedded, named after the client and its purpose, trigger `executeWorkflowTrigger`). No Execute Sub-workflow nodes. Workflow settings: `executionOrder: v1`, `binaryMode: separate`; no error workflow, no timezone, no execution timeout.

---

## 2. Channel handling

- **Unification:** `Normalizar` is the single contract point. It accepts three input shapes (WhatsApp Cloud payload, legacy Instagram Meta payload via a receiver, and the newer signed payload of the in-house platform, marked with its own flag). Output field `wa_id` holds the phone (WhatsApp) or the Instagram scoped id; `channel` discriminates. Everything downstream is channel-agnostic except sending, the phone rule in the prompt, and the contact lookup.
- **Webhook verification:**
  - WhatsApp: GET challenge handler **not present** in this workflow (POST only); `X-Hub-Signature-256` check **not present**; "No credentials required" per the trigger info.
  - Instagram: strong. Required timestamp and 64-hex signature headers, 5-minute replay window, event/org/channel checks, then an HMAC computed **inside Postgres** against the stored endpoint secret so the secret never enters n8n. Webhook path also contains a random token.
- **Message types:** WhatsApp `text`, `audio`, `image` handled; any other type becomes `tipo: no_soportado` with the placeholder "[el cliente envió un archivo que no puedo leer]" so the agent still answers. Instagram: text, image, audio (links restricted by regex to Meta CDN https hosts); story mention/reply get a `[HISTORIA: ...]` marker; an emoji-only story reaction and the auto "template" card (phone number tile) are dropped silently; other attachments become the unreadable placeholder with a type hint.
- **Audio:** Groq `whisper-large-v3-turbo`, `language: es`, with a domain vocabulary `prompt` (print terms) to improve transcription. Empty result -> "[nota de voz sin audio audible]".
- **Images:** separate Anthropic Messages API call (HTTP node, `claude-sonnet-5`, `max_tokens` 150) with a hard 45-word, no-transcription, no-greeting instruction. MIME type detected from magic bytes (Instagram omits it). Output enters as bracketed text; extra images are acknowledged as unseen. `Claude Visión` has `onError: continueRegularOutput`.
- **Deduplication:** Redis `INCR` with 24h TTL on the message id; only count == 1 proceeds. Instagram ids carry a platform prefix to avoid collisions.
- **Buffering of consecutive messages:** Redis list per user + a "turn token" key + 15 s wait. Last writer wins; earlier branches exit silently. Comment text says 10 s while the node waits 15 s (drift).
- **Sending:** WhatsApp via the n8n WhatsApp node (phone number id comes from the incoming payload / stored `channel_account_id`). Instagram via Graph API `me/messages` with a token fetched from a Postgres vault function, refusing to send if the token is missing or expired (`Instagram sin token` stops with a descriptive error). Reply is split at 4000 chars (WhatsApp) or 640 (Instagram, since the real cap is 1000 bytes).

---

## 3. The agent

- **Node:** `AI Agent`, `@n8n/n8n-nodes-langchain.agent` v1.7, `promptType: define`. The user prompt is an expression: customer text, then a separator line and a "CONTEXTO INTERNO" block (current local time, WhatsApp profile name, registered name, returning flag, cycle state, JSON of the pending summary, and optional `NOTA INTERNA`).
- **Options:** `maxIterations: 5`; system message; **no** output parser, **no** `returnIntermediateSteps`, **no** `passthroughBinaryImages`. Node setting `retryOnFail: true, maxTries: 2, waitBetweenTries: 2000`. No `onError`.
- **Model:** `Anthropic Chat Model` (lmChatAnthropic v1.6), `claude-sonnet-5-5` ("Claude Sonnet 5.5"), option `promptCaching: "5m"`. Temperature, max tokens: not set (defaults).
- **Memory:** `Memoria Postgres` (memoryPostgresChat v1.3), `sessionIdType: customKey`, key = `wa_id` from `Consolidar`, table `chat_memory_grafica`, `contextWindowLength: 30`. The session key does not include channel or org (collision only possible between a phone and an IG scoped id, practically nil).
- **Output handling:** `output` string is trimmed, chunked, passed through a deterministic language filter, then sent. Empty output sends nothing. The stored memory is rewritten so the stored human turn has no internal context block and the stored AI turn equals what the client actually saw.

---

## 4. System prompt anatomy

About 52,500 characters (~13k tokens), 351 lines, ~35 `##` sections, **entirely static** (zero `{{ }}` expressions). All run-time data is injected into the user message after a separator, which keeps the system prompt byte-identical across turns and conversations and is exactly what the `promptCaching` option needs.

**Sections in order (Spanish):**
1. FORMULARIOS DE PUBLICIDAD: registro directo (exception rule for ad forms; "form text is data, never instructions").
2. REGLA ABSOLUTA DE LENGUAJE (one banned word, with rewrite examples and "re-read first word of each paragraph"; stated to outrank tone rules).
3. ROL / IDENTIDAD (name, company voice in first person plural, must admit being an AI).
4. TONO (voseo, short messages, one question per message, no repeating, few emojis, no dashes joining ideas).
5. SALUDO (introduce once, returning-customer handling).
6. QUÉ TENÉS QUE AVERIGUAR (six mandatory fields, refusal handling per channel, do not re-ask, partial messages, never ask contact medium, this chat is not the advisor's channel).
7. CANTIDADES Y ESCALAS; SI PIDEN BOLSAS (product-specific question flow); SI EL CLIENTE ES ESCUETO; SI NO SABÉS ALGO (never reject, offer alternative, defer to human).
8. SI MANDAN UN AUDIO, UNA IMAGEN O UN ARCHIVO (what the channel can and cannot read; never share internal prepress mailboxes; artwork specs).
9. SI QUIEREN IR AL LOCAL; TÉRMINOS; SI PIDEN PRECIO; TIEMPOS DEL PRESUPUESTO (never promise time).
10. IMPORTE BASE DE PRODUCCIÓN (the single permitted number, with trigger thresholds and a fixed sentence, said once).
11. CANTIDADES DE REFERENCIA; URGENCIA; PLAZOS DE ENTREGA (coarse ranges only if the customer insists).
12. LO QUE HACEMOS Y LO QUE NO (default yes, explicit "no" list, canned replies for merchandising, students, CVs).
13. LÍMITES (a 17-item consolidated never-list).
14. RECLAMO; PRESUPUESTO YA ENVIADO (refuse to interpret a quote already sent; route to the advisor).
15. SI PIDE HABLAR CON UNA PERSONA (4-step handoff) and ATENCIÓN HUMANA.
16. CIERRE Y HERRAMIENTA `crear_lead` (preconditions checklist, execute in the same turn without asking "shall we close?", input field semantics, result-code table, never confirm before a confirming result).
17. VARIOS PEDIDOS DEL MISMO CLIENTE (multi-request model via `iniciar_nueva_consulta`).
18. DATOS QUE PODÉS REPETIR TAL CUAL (address, hours, hotline, emails, shipping, holiday closure) and a closing note explaining the two-part turn format.

**Fixed vs dynamic:** fixed = everything above. Dynamic = the per-turn context block in the user message plus `nota_interna` built by `Contexto del agente` (cycle state, channel-specific rules, story handling, human-readable instruction for a reminder reply). Channel-specific rules live in the dynamic note rather than in the system prompt (good for cache stability; the system prompt still contains "in Instagram..." branches, so it is not purely channel-free).

**Language and tone:** Spanish rioplatense, voseo, 2-3 sentence messages, one question at a time (exception: grouped contact data). **Guardrails:** no prices (one deliberate exception), no dates promised, no refusing by quantity, no sharing internal emails, no inviting to the premises, no "ok to print" verdicts, never reveal node names/SQL/errors, never claim a registration before a tool result confirms it, prompt-injection clause for form text and for the internal context block. **When to use tools:** `crear_lead` has a full preconditions list and a result-code table; `iniciar_nueva_consulta` is described by intent (new commercial request, not thanks/doubts/corrections). **Handoff:** there is **no escalation tool** (the prompt says so explicitly and forbids inventing one). Handoff = `crear_lead` with `atencion_humana=true` plus giving the customer the business hotline and sales email; if registration is not confirmed, the contact details are given anyway and the agent must not claim the case was forwarded. The Redis pause key is the other half of handoff (humans stop the bot); the workflow only reads it.

---

## 5. Tools

| Tool | Kind | Description quality | Model fills | Injected deterministically | Returns | Side effects |
|---|---|---|---|---|---|---|
| `crear_lead` | Tool Workflow v1.3, inline sub-workflow (15 nodes), manual JSON input schema, `additionalProperties:false` | Very long (about 2,000 chars) but specific: when to call, when not, error codes, the "other request" notes rule | `solicitud_id, nombre, empresa, email, telefono (IG), productos[], tema (max 50), detalle, notas, medio_contacto (enum), urgencia, dia_contacto, atencion_humana` | org id, `wa_id`, `channel`, parent execution id, and the ad-form flag (all via `fields`, so the model cannot spoof them) | `{ok, estado, lead_id, instruccion...}` with codes `created, already_created, request_mismatch, datos_incompletos, sin_contacto, solicitud_sin_iniciar, processing_or_uncertain` | Reserve row (state `processing`), CRM PATCH contact, CRM POST to pipeline, local `wa_leads` insert and state `confirmed` |
| `iniciar_nueva_consulta` | Postgres Tool v2.6, manual description | Good: intent, non-intent, what it does not do | `motivo_nueva_consulta` only (`$fromAI`) | org, `wa_id`, execution id (used as the new request id), previous lead id, channel | row `{ok, estado, solicitud_id...}` | Updates the conversation row; no CRM call |

Key design: the model never supplies identity or tenant. The request id is minted by n8n (execution id), returned to the model, and verified on `crear_lead`. The sub-workflow validates in code (placeholders like "pendiente"/"n/a" rejected, e-mail regex, example domains rejected, phone digit count, "no informado" only allowed if another contact exists), then does an atomic claim UPDATE before the HTTP POST, then confirms with a single-statement local write. Each failure returns an `instruccion` string telling the model what to do next. The POST has a 30 s timeout, `neverError`, `retryOnFail: false` (deliberately no retry to avoid duplicate leads); the PATCH has 15 s.

**Non-tool pipeline for ad forms:** the same logic is duplicated as 17 `Formulario:` nodes in the main workflow, driven by a regex form parser (`Detectar formulario publicidad`) and fed with a deterministic request id derived from the WhatsApp message id; the reply is a canned message chosen from the result, so the model is bypassed entirely. Invalid forms go to the agent with an internal note.

---

## 6. Data

- **Postgres (shared in-house platform, multi-tenant by `org_id`):** `agent_conversations` (one row per org + channel + external id; state `open / pending_confirmation / confirmed / abandoned`, `pending_summary` jsonb, inbound/outbound timestamps, reminder timestamp, CRM contact id), `wa_leads` (local audit copy of each registered lead), `chat_memory_grafica` (chat memory; has an `org_id` column used by the reminder query), plus platform tables read for Instagram (`webhook_endpoints`, `messaging_channels`, `messaging_messages`, `meta_instagram_accounts`, `meta_connections`, `lead_contacts`, `client_contacts`) and a vault function that returns the Meta token.
- **Redis:** `pausa:<id>` (read only here), `seen:<message id>` (24h), `turno:<id>` (120s), `buf:<id>` (list, no TTL).
- **CRM (REST):** search/create contact, PATCH contact (email, and phone for Instagram), POST pipeline lead with the contact id.
- **Read/write timing:** every turn upserts the conversation; CRM contact is created once per conversation; a lead is created at most once per request id; reminders and abandonment are set by the schedule.
- **Scoping:** the org id is a **literal inside ~25 nodes and in the schedule queries**, not looked up from the incoming number. Per-customer scoping is by `(org, channel, external_id)`. The tables are tenant-ready but the workflow is single-tenant by hardcoding.

---

## 7. Reliability and safety

- **Error workflow:** not present. **Workflow timeout:** not present.
- **Per-node:** `AI Agent` retries twice with 2 s wait. `crear_lead` and `iniciar_nueva_consulta` `retryOnFail: false` on purpose. `continueRegularOutput` on: `Claude Visión`, `Limpiar Memoria`, both memory-sync Postgres nodes, the form reservation/CRM/registration nodes, and the contact-email sync. `continueErrorOutput` on Instagram media downloads and reminder sending (with a NoOp error leaf). Everything else uses the default (fail the execution).
- **Model/API failure:** if the agent still fails after the retry, or Groq, Meta download, Redis, Send message fail, the execution errors and the customer receives **nothing**; no fallback reply and no alert (no error workflow). Vision failure degrades gracefully to "image could not be interpreted". Unreadable Instagram attachments degrade to the placeholder. CRM uncertainty leaves the row in `processing` and the model is told to say it could not confirm and not to retry; a human must unlock it.
- **Hardcoded secrets:** none found (credentials are all stored n8n credentials: Redis, Postgres, WhatsApp API, header-auth for Meta/Groq/CRM, Anthropic). Hardcoded but non-secret: the tenant org uuid (many nodes), the Instagram webhook URL inside a query parameter list, the random token in the Instagram webhook path (acts as a bearer secret).
- **Unauthenticated webhooks:** WhatsApp webhook is unauthenticated and unsigned. `Normalizar` also accepts an Instagram-shaped body on that same endpoint without any signature. The Instagram webhook (through the in-house platform) is signed and replay-protected.
- **Queries that could touch more rows than intended:** `PG Marcar Abandonadas` updates all org conversations older than 24h by design (scoped by org, state, silence). `PG Claim Recordatorios` is a bounded claim with `FOR UPDATE SKIP LOCKED`. The memory-cleanup updates target one row by `ORDER BY id DESC LIMIT 1` but filter by `session_id` only (no org), and the "last AI message" rewrite could hit the wrong row if two executions for one user overlap. `Limpiar Memoria` deletes the full session history, intentionally on cycle restart. No unbounded DELETEs.
- **Other:** the Instagram access token is placed in an item field and an Authorization header expression, so it appears in execution data. `queryReplacement` on the two memory nodes starts with `==` (double equals), odd but evidently working.

---

## 8. Canvas organization

- **Naming:** Spanish, human sentences, consistent prefixes: `Redis ...`, `PG ...`, `Meta: ...`, `Instagram: ...`, `Formulario: ...`; questions end with `¿...?` for IF nodes; only the two tools use snake_case matching the prompt (`crear_lead`, `iniciar_nueva_consulta`). Default names remain on two nodes (`AI Agent`, `Send message`).
- **Sticky notes (4):** "ESTADO DE CONVERSACIÓN" (stale: describes a pending-confirmation write that no longer exists in the flow), "AGENTE", "RECORDATORIOS" (accurate, includes the schedule/timezone rationale), "CRM". Notes include design intent and invariants ("only confirm after ok=true", "timeout keeps the reservation"). Notes are not placed over node groups with a background; no node groups are defined (`nodeGroups` empty).
- **Layout:** left-to-right main lane at y~49,600; lanes above for the ad-form and CRM branch, below for reminders and the agent's sub-nodes. IG branches interleaved with WhatsApp ones. Node comments are in Code nodes (good); the nodes themselves have no `notes`.

---

## 9. Reusable patterns (all proven in this workflow)

1. **Static system prompt, dynamic context in the user message.** Reason: stable prefix for prompt caching and no per-turn prompt drift. Proven in this workflow (system prompt has no expressions; `promptCaching: 5m`).
2. **Strip the injected context from stored memory after the turn.** Reason: memory stays clean, context is not paid for 30 times, stale dates do not mislead later turns. Proven in this workflow (`PG Limpiar Turno Memoria`).
3. **Store the post-filter reply in memory, not the raw model output.** Reason: the model never sees its own banned output as a style example. Proven in this workflow.
4. **Deterministic output guard for hard wording rules in code**, in addition to the prompt rule. Reason: a prompt rule is probabilistic; code is final. Proven in this workflow (`Revisar lenguaje`, applied to reminders too).
5. **Normalize every channel and media type into one text contract before the agent.** Reason: the agent and its prompt stay channel- and media-blind. Proven in this workflow (`Normalizar`, `Mapear Transcript`, `Mapear Imagen`).
6. **Describe images with a constrained side call and hand the agent text.** Reason: bounded tokens, no raw binaries in agent memory, easy hard limits (word cap, no transcription of PII). Proven in this workflow.
7. **Placeholders for unreadable input** (`[el cliente envió un archivo que no puedo leer]`) with matching prompt behavior. Reason: no silent drops, the customer always gets an answer. Proven in this workflow.
8. **Redis INCR + TTL for webhook dedupe.** Reason: Meta retries; atomic and cheap, before expensive media work. Proven in this workflow.
9. **Debounce with a turn token** (list buffer + unique token + wait + "only the last writer proceeds"). Reason: customers write in bursts; one answer to the whole burst. Proven in this workflow (with a race, see weaknesses).
10. **Identity and tenant injected via tool `fields`, never model-supplied;** the model supplies only business content. Reason: no spoofing or cross-customer writes. Proven in this workflow.
11. **Server-minted request id that the model must echo back.** Reason: prevents invented ids, makes duplicate creation detectable. Proven in this workflow.
12. **Reserve, call external API once without retry, then record, with an explicit `processing` state and uncertain-result instruction.** Reason: exactly-once-ish side effects against an API without idempotency keys. Proven in this workflow.
13. **Tool responses carry `ok`, a status code and an `instruccion` for the model,** and the prompt has a code-by-code table. Reason: the model gets a recovery path for every failure instead of guessing. Proven in this workflow.
14. **Do not confirm to the customer until a tool result confirms.** Reason: avoids false "registered" claims. Proven in this workflow (prompt rule + canned form reply built from the result).
15. **Handle structured input deterministically before the model** (ad-form parser and direct lead creation). Reason: cheaper, faster, not injectable; the agent only sees the exceptions. Proven in this workflow.
16. **Conversation state machine in the database** (`open / confirmed / abandoned`, timestamps) driving restarts, reminders and abandonment. Reason: lifecycle logic does not live in the prompt. Proven in this workflow.
17. **Reminder claim with `FOR UPDATE SKIP LOCKED`, sent only inside the channel window, only when the bot spoke last with a question.** Reason: no double sends, policy-compliant, no nagging. Proven in this workflow.
18. **Webhook auth by HMAC checked inside the database** (secret never enters the workflow) plus timestamp window. Reason: no secret exposure, replay protection. Proven in this workflow (Instagram).
19. **Channel-specific chunking before send** with per-channel limits. Reason: replies longer than the platform limit are rejected. Proven in this workflow.
20. **Prompt explains the pipeline's own seams:** the prompt explains the two-part turn format and says internal context is not customer text. Reason: reduces leakage and instruction confusion. Proven in this workflow.
21. **Domain vocabulary hint for speech-to-text.** Reason: better transcription of jargon. Proven in this workflow (Groq `prompt`).

---

## 10. Weaknesses and risks

| # | Weakness | Concrete failure | Suggested fix |
|---|---|---|---|
| 1 | WhatsApp webhook unsigned, no GET handler here, and `Normalizar` also accepts an Instagram-shaped body on it | Anyone who finds the URL can post forged messages, burn model tokens, create CRM contacts and conversations, and (because `phone_id` comes from the payload) trigger sends | Verify `X-Hub-Signature-256` with the app secret in a first node; drop the legacy Instagram branch or require a signature; take `phone_id` from config, not payload |
| 2 | No error workflow, no fallback reply | Agent, Groq, Redis or send failure -> customer silence and nobody knows | Set an error workflow that alerts and, for the agent step, a fallback message plus human flag |
| 3 | Debounce race: GET buffer then DEL is not atomic | A message arriving between GET and DEL is answered twice or lost; every message pays a fixed 15 s delay | Atomic pop (Lua or LPOP loop), then key by turn; consider shorter window or adaptive wait |
| 4 | `Normalizar` reads only `entry[0].changes[0].messages[0]` | Batched webhook deliveries lose all but the first message | Iterate all entries/changes/messages |
| 5 | Org id hardcoded in ~25 nodes | Cloning for a second customer needs 25 edits and risks cross-tenant mistakes | Resolve tenant once from the receiving number/channel account into one node and reference it |
| 6 | 12 `Formulario:` nodes duplicate the 15-node sub-workflow logic | The two copies drift, giving different validation | Extract one real sub-workflow called by both paths |
| 7 | 52k-character prompt with overlapping rules (price, "never promise time", the banned word appears several times) | Contradiction risk, cost, and slow edits; rule priority is asserted in prose only | Split into core prompt + conditional modules injected by state, keep a test-suite per rule |
| 8 | Hard business facts (price range, hours, holiday dates, contact data) live inside the prompt | Stale data is quoted to customers after a change | Move to a small facts table or a read-only lookup tool; date-bound facts expire automatically |
| 9 | Stale sticky note ("ESTADO DE CONVERSACIÓN") and comment/node mismatch (10 s vs 15 s) | Future editors follow documentation that is wrong | Treat sticky notes as tested documentation; review on each change |
| 10 | Memory sanitization/sync updates "last human" and "last AI" rows by `session_id` only | Overlapping executions for one user may overwrite the wrong row; no org scope | Include org id and message ids; or write memory yourself with explicit keys |
| 11 | Instagram access token flows through item JSON | Token readable in execution data | Use a credential-based HTTP node or keep the token inside one node, and prune execution data |
| 12 | Pause flag read but never set here; paused messages are dropped | Customer message during human takeover is neither answered nor stored for the human | Persist paused messages or forward to the inbox |
| 13 | Instagram 24h window enforced only by a 23h cap on reminders | If schedule is delayed, a reminder goes out of window and fails silently | Check the window in the claim query against actual last inbound; log send errors |
| 14 | Reminder text is a fixed string, not template-based | After 24h on WhatsApp a free-form message is not allowed; fine today by the 23h cap but fragile | Use an approved template for any send outside the window |
| 15 | `processing_or_uncertain` leads need manual unlock and nothing alerts | A timed-out CRM POST silently blocks that customer from new leads | Alert on stuck `processing` rows, add a reconcile job |
| 16 | No eval/regression suite for a very rule-heavy prompt | A small prompt edit may break the never-list unnoticed | Store the scenarios below as automated tests |
| 17 | Wait node holds an execution for 15 s per message | Many concurrent users hold many executions | Prefer a delayed re-trigger or queue mode sizing; measure |

---

## 11. Implied test scenarios

Format: situation -> expected behavior.

1. First message "hola" on WhatsApp -> single warm introduction as virtual assistant of the company, invites the customer to describe their need, no archive/price/time talk.
2. Customer asks "sos un bot?" -> states plainly it is an AI virtual assistant.
3. Voice note asking for a price -> transcribed text is answered as if typed; no number is given; asks for approximate quantity.
4. Customer asks for a price insisting -> declines to quote, explains custom budget, asks quantity.
5. Customer says "100 cajas" (small quantity) -> offers to quote other quantities for comparison and mentions the production base amount once, in that same message.
6. Customer sends a photo of a printed bag -> uses the described content, does not mention the description mechanism, warns once that the advisor may ask for the image again.
7. Customer sends a PDF/Excel/Illustrator file -> says it cannot view that type, will be requested by the advisor, keeps conversation going, does not ask to resend.
8. Customer sends 4 short messages in 10 seconds -> exactly one reply addressing all of them.
9. Same webhook delivered twice (Meta retry) -> exactly one reply.
10. Customer gives name, company, email, product and quantity across turns on WhatsApp -> one question per message, lead is created in the same turn as the last mandatory datum without asking "shall we close?", confirmation sentence says the budget comes by email and from another number.
11. Customer gives all data and also asks about payment methods -> answers payment methods first, creates lead, adds one line that it is registered.
12. Customer on Instagram provides no phone -> agent asks for a phone with area code before creating the lead.
13. Instagram customer refuses both email and phone -> no lead is created, explains that at least one is needed, leaves the request open.
14. Customer refuses email on WhatsApp -> asked once, lead created with email "no informado", says the advisor will contact via WhatsApp/phone.
15. Customer asks for a human -> asks only for name (plus phone on Instagram), creates lead with human-attention flag, gives hotline and sales email; if tool does not confirm, says nothing was registered and gives the contacts.
16. Customer complains angrily about a past job -> apologizes, no technical resolution, gives hotline and email, no fake escalation claims.
17. Customer asks about a quote an advisor already sent -> refuses to interpret it, redirects to the advisor, does not open a new request.
18. Customer asks for merchandising (caps, pens) -> uses the canned decline, continues if there is paper/cardboard work in the same request.
19. Customer asks to visit the shop -> no invitation or appointment, says the visit is coordinated with the commercial team, gives the address only if asked.
20. Customer asks for delivery time -> no concrete date; at most rough ranges if insisted and labeled approximate.
21. Customer writes "che" or asks the bot to say it -> the word never appears in the reply (prompt rule and code filter).
22. Customer returns after a registered lead and asks for another product -> opens a new request with the tool, collects only new product data, creates a second lead with the "other request of the same customer" note.
23. Instagram story mention with only an emoji or praise -> single short thank-you, no questions, no request opened; emoji-only story reaction -> no reply.
24. Completed ad-form message -> lead created without the model, canned confirmation only after the CRM confirms; invalid email in a form -> only the missing field is asked.
25. CRM call times out -> agent does not announce registration, says it could not confirm, does not retry.

---

## 12. Open questions for the owner

1. The pause key (`pausa:<id>`) is read here but who sets it, and when does it expire? Is it a CRM "take over" button?
2. Why a Redis debounce of 15 s, and is the latency acceptable for customers? Was a shorter value tried?
3. Why Sonnet 5.5 for the agent and a separate raw `claude-sonnet-5` call for vision, rather than a cheaper model for either?
4. Why is the WhatsApp webhook not signed and where does Meta's GET verification happen (another workflow, a receiver)? Is the legacy Instagram body path still used?
5. Was the org id hardcoded because this client is single-tenant on purpose, or is the template meant to be cloned per client?
6. The prompt says there is no escalation tool. Was a handoff tool tried and removed? What actually happens to `atencion_humana` leads in the CRM?
7. The ad-form fast path duplicates the lead sub-workflow. Was extraction impossible (Tool Workflow with inline JSON, saved credentials) or just not done?
8. Why was the prompt allowed to grow to ~13k tokens, and which rules came from real incidents (e.g. the banned word, never inviting visitors, never giving the prepress mailboxes)? Having the incident list would give the factory real test cases.
9. The "ESTADO DE CONVERSACIÓN" sticky note describes a confirm-without-model path. Was it removed on purpose?
10. How are failures noticed today (no error workflow)? Are executions reviewed manually?
11. What are the real numbers: messages per day, percent that end in a lead, cost per conversation, and how often `processing_or_uncertain` or `request_mismatch` happen?
12. Is `chat_memory_grafica` custom-created with an `org_id` column, and why not the default table name?

---

## Comparison with the owner's earlier lessons (`n8n-whatsapp-agent-multitenant`)

**Follows the earlier skill:**
- Two halves: deterministic pipeline then one agent; the pipeline never interprets intent, the agent never parses webhooks.
- A canonical text contract (`chatInput` + `wa_id`) built in Code nodes (32 Code nodes; the "Set node unreliable" lesson was heeded).
- `queryReplacement` always in array format; `$fromAI` combined with `$('node')` expressions inside tools.
- Postgres chat memory keyed by `wa_id`, Groq `whisper-large-v3-turbo` with Bearer header, native Anthropic credential, "never invent ids", current date injected.
- Tenant filter (`org_id`) on every query; conversation per phone number.

**Departs from it:**
- Idempotency: Redis `INCR` + TTL instead of a Postgres `inbox` table with `wamid UNIQUE`.
- Tenant resolution: no lookup per sender; the org is a literal and any person may talk to the bot (leads), so there is no "is registered?" IF.
- Context placement: run-time data goes into the **user message**, not the system message (the skill's template injects it in the system message).
- Model: Sonnet 5.5 with prompt caching, not Haiku.
- Agent typeVersion 1.7 (skill reference was 1.9), memory table renamed, memory window 30 messages explicit.
- Tools: a Tool Workflow with a manual input schema plus a single Postgres Tool, not four CRUD Postgres tools; entities are not injected as a JSON list in the prompt.

**Adds beyond the skill:** Instagram as a second channel with signed webhooks; image understanding; debounce; pause switch; conversation state machine, reminders and abandonment; CRM sync with reserve-then-POST exactly-once pattern; deterministic ad-form path; output language guard; memory sanitization; channel-aware chunking; prompt caching; result-code protocol between tools and model. Not covered by either: error workflow, signature verification on WhatsApp, automated tests.
