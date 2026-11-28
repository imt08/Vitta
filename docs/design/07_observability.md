# 07 — Observability

*Last updated: 2026-05-24*

Structured agent decision logs and the developer-facing inspector. This is **Flow 5** from [product.md](../product.md) — the demo that talks to engineers reviewing your work, not to end users.

## Purpose

- Make every agent decision (tool call, memory read/write, LLM call, intent classification) inspectable per turn.
- Provide structured logs that a developer can read without re-running the conversation.
- Be the foundation for evals later (v0.5+). Per [product.md](../product.md): *"Observability + structured agent decision logs from day one. Foundation for evals later."*
- Make debugging tractable when the agent does something unexpected.

## Interface

- **Writers:** every node in the agent graph emits one or more `AgentDecisionLog` rows. See [03_agent.md](03_agent.md).
- **Readers:**
  - Developer inspector UI (Flow 5) — reads logs for a given conversation/turn.
  - Future evals harness — reads logs in bulk for analysis.
- **Storage:** Postgres `AgentDecisionLog` table for v0. Moving to a real observability stack (Langfuse, LangSmith, OTel) is a v0.5+ decision.

---

## What gets logged

For each turn, one log group identified by `AgentTurn.id` (`turn_id`). This works for regular turns and cold starts, which have no triggering user message. Within a group, rows capture each significant event; `conversation_id` and optional `message_id` remain denormalized for scoped queries.

| `event_kind` | When emitted | Key `payload` fields |
|---|---|---|
| `turn_start` | `classify_turn` entry | `cold_start: bool`, `user_message_preview: str` |
| `intent_classified` | `parse_intent` output | `intent: str`, `confidence: float`, `llm_input_tokens`, `llm_output_tokens` |
| `context_retrieved` | `retrieve_context` output | `message_count`, `goal_count`, `memory_count`, `memory_ids: list[UUID]`, `commitments_due_ids: list[UUID]` (due within ±7 days) |
| `tool_limit_reached` | `plan_tools` cut planned calls at the per-turn limit | `round`, `max_tool_calls`, `not_run: list[str]` |
| `tool_plan_decided` | `plan_tools` output | `planned_tools: list[{name, args_summary}]`, `llm_input_tokens`, `llm_output_tokens` |
| `tool_call` | each tool invoked | `tool_name`, `args: dict (truncated)`, `result_summary: dict`, `duration_ms`, `error: str?` |
| `memory_read` | each memory retrieval | `memory_id`, `kind`, `similarity_score`, `content_preview` |
| `memory_extracted` | `maybe_extract_memory` produced candidates | `candidates: list[{kind, content_preview, confidence}]`, `llm_input_tokens`, `llm_output_tokens` |
| `memory_write` | each memory written | `memory_id`, `kind`, `content_preview`, `relation_to_existing: str` (new / duplicate / supersede), `superseded_memory_id` |
| `memory_archived` | a commitment the user says is done | `memory_id`, `reason: "completed"`, `archived: bool` (false if the id wasn't this user's active commitment), `content_preview` |
| `goal_extracted` | a goal was identified in user message | `goal_id`, `description_preview`, `action: created \| updated \| superseded` |
| `response_synthesized` | `synthesize_response` output | `response_length`, `llm_input_tokens`, `llm_output_tokens`, `tool_results_used: list[str]` |
| `turn_end` | exit | `total_duration_ms`, `total_llm_tokens`, `error: str?` |

All rows in a group share `conversation_id` and `message_id`. Per-row `created_at` allows reconstruction of the timeline.

---

## Payload shape conventions

A few rules to keep `payload` readable and bounded:

1. **No verbatim LLM prompts or full LLM outputs.** Store **previews** (first 200 chars) and token counts. The full conversation is reconstructable from `Message` rows; the system prompt is versioned in the repo.
2. **Tool args are summarized.** `{"date_from": "2026-02-24", "category": "food_delivery", "limit": 50}` is fine — but `args.transactions = [<500 rows>]` is not. Tools don't pass blobs through args anyway, so this is rarely an issue.
3. **Tool results are summarized.** Common shape: `{"count": N, "shape": "list[TransactionView]", "first_id": ..., "totals": {...}}`. The point is "what did the agent learn from this call," not "every byte returned."
4. **PII inside payloads:** since this is the user's own financial data, "PII" is the user's transactions. The log is per-user-scoped and only inspectable by that user (or by an admin role for the builder). Don't worry about masking inside the log; do worry about access control on the inspector.
5. **Errors are first-class.** If a node failed, emit a row with the relevant `event_kind` and an `error` field. Don't swallow.

---

## The developer inspector (Flow 5)

The user-facing view of the logs. Lives in the frontend per [09_frontend.md](09_frontend.md), but the contract lives here.

### Access control

- **Available to the builder's own account** in v0 (via a feature flag / role).
- **Optionally exposed to other users** as "see how this answer was made" — interesting for a portfolio demo and for transparency. Decision deferred; default to "builder only" for v0.

### View shape

Per turn (selected from a list of recent turns):

1. **Header:** user message preview, response preview, total duration, total LLM cost.
2. **Timeline:** event rows in chronological order, each expandable to show full payload.
3. **Highlighted spans:**
   - LLM calls (with token counts and timing)
   - Tool calls (with name, args, result summary)
   - Memory reads (which memories, with similarity scores)
   - Memory writes (what was newly learned)
4. **Final response** with markers showing which tool results / memories informed which parts (stretch goal; might just be a flat list of "used these inputs").

### Filters

- Filter by `event_kind` (e.g., show only `tool_call`s)
- Filter by tool name
- Filter by error / non-error
- Filter by date range

For v0: keep it simple — a per-turn detail view is the minimum bar. List view with filters can land in v0 polish or v0.5.

---

## Logging discipline

A few principles to keep the logs useful:

1. **Inline, not async, in v0.** [03_agent.md](03_agent.md) calls this out — logging runs synchronously with the turn. If logging fails, the turn fails loudly. We want to know about gaps.
2. **One log row per logical event, not per code-path step.** Don't log every line; log every *decision*. Three tool calls = three rows, not nine.
3. **Stable schema.** `event_kind` is a bounded string rather than a database enum, so adding a new kind doesn't require a migration. Renaming or repurposing an existing value is still a contract change because future eval code will rely on semantic stability.
4. **Backfillable.** New event types should be addable without rewriting old logs. (Old logs simply lack the new event_kind; that's fine.)

---

## Costs / volumes (rough sketch)

A single turn typically produces 5–15 log rows. At v0 scale (builder + 5 users, maybe 50–200 turns total in early testing), that's a few thousand rows total. Postgres handles this trivially.

If volume grows past ~1M rows, we'd consider:
- Moving older logs to a cheaper store (S3-compatible) or pruning.
- Switching to a dedicated observability backend.

Not v0 concerns.

---

## What this enables (not in v0, but worth designing toward)

- **Evals.** A test fixture is just a conversation + expected behavior. Logs let you assert *"on this conversation, the agent called these tools and retrieved these memories."* Foundation for prompt-iteration without regression.
- **Tracing per user.** If a user reports *"the agent forgot my goal"*, you can find their last 10 turns and inspect `memory_read` events.
- **Cost monitoring.** Aggregating `llm_input_tokens` + `llm_output_tokens` per user / per day gives a real cost picture before scaling.
- **Prompt-version A/B.** When the system prompt changes, you tag turns with prompt version (added to `payload` of `turn_start`). Compare aggregate behavior across versions.

These are not v0 features. The logs are the foundation; the analysis tools come later.

---

## Open questions

- **Should we use a third-party observability tool from the start?** Langfuse / LangSmith / OpenTelemetry. The argument *for*: they have UI and querying for free. The argument *against*: vendor lock, more setup, extra deploy surface, and our needs are simple. Decision: **own Postgres-backed logs for v0**, evaluate third-party tools in v0.5 when evals become real work. Trigger to revisit: when writing the inspector UI feels like rebuilding Langfuse poorly.

- **Per-row vs per-turn JSON blob?** Option A: many small rows (current design). Option B: one row per turn with a JSON blob of events. Row-per-event is more queryable, JSON blob is simpler. Choosing **row-per-event** because the queryability matters for evals later.

- **Sampling at scale.** When volume grows, do we log every turn or sample? V0: log everything. V1+: probably keep logging everything but only render the recent N in the inspector.

- **Decision-log redaction for shared portfolio demos.** If we show the inspector publicly (portfolio reviewers, MS apps), do we redact the seeded user's data? Probably yes — but seeded data is fake by definition, so this is a non-issue for v0. Real-data redaction is a v0.5+ concern.

---

## Non-goals

- **No real-time streaming of logs to the UI.** Logs are written during the turn; the inspector reads them after.
- **No log-driven alerting in v0.** No "ping me if a turn fails." Failures appear in the inspector and in stdout.
- **No long-term log retention policy.** Keep everything for v0; revisit if storage becomes a concern (it won't, at this scale).
- **No log search across all users.** Per-user / per-conversation views only. Cross-user analytics is a v1+ concern with appropriate access controls.
