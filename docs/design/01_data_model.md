# 01 — Data model

*Last updated: 2026-05-24*

The schema layer. Every other component reads/writes through this. Designed as a real product would design it, not invented for the demo — per [product.md](../product.md): *"User, account, transaction, memory, conversation are designed as a real product would design them."*

## Purpose

- Hold per-user financial state (accounts, transactions, bills, goals) in a way the agent can query through tools.
- Hold conversation state (conversations, messages) so chat persists.
- Hold memory state (durable facts the agent learned) separately from raw chat turns.
- Multi-tenant from day one: every row is scoped to a user. No globals.

## Interface (what other components rely on)

- **Agent** queries: transactions by user, goals by user, memories by user (semantic + structured).
- **Tools** read most entities directly through repository functions, never raw SQL from agent code.
- **API** writes: new messages, new memories, updated goals.
- **Observability** writes decision logs that reference users and conversations.

---

## Entities

Ten user-scoped entities plus one global categorization cache for v0. Ordered roughly by foundational → derived.

### User

The tenant root. Every other row's `user_id` chains back here.

| Field | Type | Notes |
|---|---|---|
| `id` | UUID | Primary key |
| `auth0_id` | string, unique, not null | Subject claim from Auth0 JWT — the external identity |
| `email` | string, unique, not null | Synced from Auth0 |
| `name` | string, nullable | Synced from Auth0 |
| `created_at` | timestamp | |
| `seeded_at` | timestamp, nullable | When mock data was seeded; null = not yet seeded |
| `is_dev` | bool, default false | *(Step 8)* May see the decision-log inspector in production; set at each sync from `DEV_EMAILS` |

**Why `auth0_id` separate from `id`:** internal foreign keys use UUID `id`. External identity is `auth0_id`. Keeps the data model independent of the auth provider — if we ever swap Auth0 out, only the User row's `auth0_id` column moves.

### Account

A financial account the user "owns" (mock for v0). Most v0 users will have 1–2 accounts.

| Field | Type | Notes |
|---|---|---|
| `id` | UUID | |
| `user_id` | UUID, FK → User | |
| `name` | string | e.g., "HDFC Savings", "ICICI Credit Card" |
| `kind` | enum | `savings` / `current` / `credit_card` / `wallet` |
| `current_balance_paise` | bigint | Stored in paise (integer), never floats |
| `currency` | string | `INR` for v0; designed for future expansion |
| `created_at` | timestamp | |

**Money is stored as `bigint` in paise.** Never floats. ₹1,234.56 is `123456`. This is non-negotiable — float arithmetic silently corrupts money. The agent and tools deal in paise; the UI formats for display.

### Transaction

The core entity. Most agent reasoning flows through this.

| Field | Type | Notes |
|---|---|---|
| `id` | UUID | |
| `user_id` | UUID, FK → User | Denormalized for query speed and RLS-like scoping |
| `account_id` | UUID, FK → Account | |
| `amount_paise` | bigint | Signed: negative = debit, positive = credit |
| `currency` | string | `INR` |
| `occurred_at` | timestamp | When the transaction happened |
| `description_raw` | text | Raw merchant string, e.g., `UPI/SWIGGY/swiggy@hdfc/Food Order` |
| `description_clean` | text, nullable | LLM-cleaned merchant name, e.g., `Swiggy` — see [05_tools.md](05_tools.md) categorization |
| `category` | string, nullable | LLM-assigned category, e.g., `food_delivery` |
| `category_confidence` | float, nullable | 0.0–1.0; low confidence surfaces for review |
| `merchant` | string, nullable | Normalized merchant identifier, e.g., `swiggy` |
| `is_recurring` | boolean | True if this looks like a recurring charge (rent, SIP, subscription) |
| `metadata` | jsonb | Free-form; e.g., `{ "upi_id": "swiggy@hdfc" }` for future use |
| `created_at` | timestamp | |

**Why `description_raw` is preserved verbatim:** debugging categorization issues requires the original string. Never overwrite it.

**Why `category` is nullable:** transactions exist before categorization runs. Categorization is an async-ish process (LLM call, possibly batched); transactions shouldn't block on it.

**Indexes:**
- `(user_id, occurred_at)` — primary access pattern, "give me this user's recent transactions" (Postgres can scan this B-tree backward for descending results)
- `(user_id, category, occurred_at)` — for category-scoped queries
- `(user_id, merchant)` — for merchant-scoped queries ("how much have I spent on Swiggy")

### Bill / Recurring

Upcoming or expected payments. For Flow 2 ("can I afford this?") the agent needs to know what's already committed.

| Field | Type | Notes |
|---|---|---|
| `id` | UUID | |
| `user_id` | UUID, FK → User | |
| `account_id` | UUID, FK → Account, nullable | Sometimes unknown (e.g., a recurring SIP across accounts) |
| `name` | string | e.g., "Rent", "Netflix", "Term Insurance Premium" |
| `amount_paise` | bigint | Expected amount; can be estimated |
| `frequency` | enum | `monthly` / `quarterly` / `yearly` / `weekly` |
| `next_expected_at` | timestamp | When we expect the next charge |
| `source` | enum | `inferred` (detected from transactions) / `user_stated` (user told us) |
| `created_at` | timestamp | |

**For v0:** seeded mock bills only. Auto-inference of recurring payments from transactions is a v0.5+ problem.

### Goal

What the user is saving toward / working on. Goals are the *grounded* in "grounded in goals" — the third leg of the substance trio in [product.md](../product.md).

| Field | Type | Notes |
|---|---|---|
| `id` | UUID | |
| `user_id` | UUID, FK → User | |
| `description` | text | Natural language, e.g., "Save for Europe trip in October" |
| `target_amount_paise` | bigint, nullable | If quantifiable |
| `target_date` | date, nullable | If time-bound |
| `progress_amount_paise` | bigint, nullable | Optional, for goals where we track progress |
| `status` | enum | `active` / `completed` / `abandoned` |
| `source` | enum | `user_stated` (in chat) / `system_inferred` (rare in v0) |
| `created_at` | timestamp | |
| `updated_at` | timestamp | |

**Goals are typed and structured, not free-text memory.** Even though they come from chat, they get extracted into this table so the agent can reliably reason against them (Flow 2's affordability check). This is the structured side of "memory" — see [04_memory.md](04_memory.md) for the unstructured/semantic side.

### Conversation

A continuous thread of messages with the agent. Each user has many.

| Field | Type | Notes |
|---|---|---|
| `id` | UUID | |
| `user_id` | UUID, FK → User | |
| `started_at` | timestamp | |
| `last_message_at` | timestamp | For sorting in the UI |
| `title` | string, nullable | LLM-generated summary, e.g., "AirPods affordability check" |

### Message

One message in a conversation. User or assistant.

| Field | Type | Notes |
|---|---|---|
| `id` | UUID | |
| `conversation_id` | UUID, FK → Conversation | |
| `user_id` | UUID, FK → User | Denormalized for scoping |
| `role` | enum | `user` / `assistant` / `system` (rare; mostly for the cold-start Flow 0 opener) |
| `content` | text | The message body |
| `created_at` | timestamp | |
| `metadata` | jsonb | e.g., references to tool calls made, decision-log ID — see [07_observability.md](07_observability.md) |

### Memory

Durable facts the agent has learned about the user. Distinct from Message (raw chat turns are not memories) and distinct from Goal (Goal is structured; Memory is semi-structured + semantic).

| Field | Type | Notes |
|---|---|---|
| `id` | UUID | |
| `user_id` | UUID, FK → User | |
| `kind` | enum | `commitment` / `preference` / `pattern` / `context` |
| `content` | text | The memory itself in natural language |
| `source_message_id` | UUID, FK → Message, nullable | Where it came from |
| `created_at` | timestamp | |
| `last_referenced_at` | timestamp, nullable | For decay/staleness |
| `confidence` | float | 0.0–1.0 |
| `status` | enum | `active` / `superseded` / `archived` |
| `superseded_by_id` | UUID, self-FK, nullable | Newer memory that replaced this one |
| `embedding_status` | enum | `pending` / `ready` / `failed` |
| `qdrant_point_id` | string, unique, nullable | Reference to the embedding stored in Qdrant |
| `due_on` | date, nullable | Commitments only: the India date the user said they'd do it, parsed in code. Indexed with `user_id, status` |

**This is the most likely entity to change in v0.5+.** [04_memory.md](04_memory.md) is the dedicated design doc — expect iteration.

**Why both Postgres and Qdrant for memory:** Postgres holds the canonical row (audit trail, foreign keys, status). Qdrant holds the embedding for semantic retrieval. The Postgres row references the Qdrant point by ID. This is the standard pattern and survives changes to either side.

### AgentTurn

The durable unit for one agent run. It provides the decision-log group ID, request idempotency, and the one-in-flight-turn constraint without holding a database transaction open while the LLM runs.

| Field | Type | Notes |
|---|---|---|
| `id` | UUID | Returned by the API as `turn_id` |
| `user_id` | UUID, FK → User | |
| `conversation_id` | UUID, FK → Conversation | |
| `idempotency_key` | UUID, nullable | Null for a system cold start; unique per conversation otherwise |
| `trigger_message_id` | UUID, FK → Message, nullable | User message; null for cold start |
| `response_message_id` | UUID, FK → Message, nullable | Filled when synthesis succeeds |
| `cold_start` | boolean | |
| `status` | enum | `pending` / `running` / `completed` / `failed` |
| `started_at` | timestamp | |
| `completed_at` | timestamp, nullable | |
| `error_code` | string, nullable | Stable machine-readable failure code |
| `error_message` | text, nullable | Bounded diagnostic summary |

A partial unique index on `conversation_id` for `pending` / `running` rows enforces one in-flight turn per conversation. `(conversation_id, idempotency_key)` is also unique, and a second partial unique index permits only one cold-start turn per conversation.

### AgentDecisionLog

Structured log of every agent decision per turn. Powers Flow 5 (the dev inspector). Lives in Postgres for v0 — moving to a real observability stack is a v0.5+ decision.

| Field | Type | Notes |
|---|---|---|
| `id` | UUID | |
| `turn_id` | UUID, FK → AgentTurn | The stable group ID for all events in one run |
| `user_id` | UUID, FK → User | |
| `conversation_id` | UUID, FK → Conversation | |
| `message_id` | UUID, FK → Message, nullable | The user message that triggered this turn |
| `node` | string | Which LangGraph node ran |
| `event_kind` | bounded string | Stable structured name such as `turn_start`, `tool_call`, or `memory_write`; extensible without a DB migration |
| `payload` | jsonb | Event-specific (tool args, memory IDs, LLM input/output summary) |
| `created_at` | timestamp | |
| `duration_ms` | integer | |
| `sequence` | integer, unique with `turn_id` | Order of events within a turn. Readers sort by this, not `created_at`, which ties on coarse clocks |

See [07_observability.md](07_observability.md) for shape details.

---

## Relationships (in words, not a diagram)

- User has many Accounts, Transactions, Bills, Goals, Conversations, Memories, AgentTurns, DecisionLogs.
- Account has many Transactions.
- Conversation has many Messages.
- Message can be the source of zero or more Memories.
- Every DecisionLog references its AgentTurn, User, and Conversation.

No many-to-many tables in v0. Couples / shared accounts (which would need them) are explicitly out of scope.

---

## Multi-tenancy approach

**Every user-data row that isn't User has `user_id` as a non-null FK to User.** The sole exception is `TransactionCategoryCache`, a global derived lookup for catalog/merchant categorization rather than a user-data entity. Before real statement ingestion, cache keys must be normalized so person-to-person or otherwise identifying descriptions are never shared globally.

Even denormalized fields like `Transaction.user_id` (which could technically be derived through `Account.user_id`) are kept explicit because:
1. Every query is scoped by `user_id` — the index is essential.
2. Application-level isolation: it's much harder to leak data across users when every table physically requires `user_id` in the WHERE clause.

**No row-level security (RLS) in v0.** Application code enforces scoping. RLS is a v1+ consideration once we know the access patterns. Adding it later is straightforward; designing for it now would be premature.

**No tenant tables, no organizations.** This is consumer software, one user = one tenant. Multi-user accounts (couples) are out of scope.

---

## Money handling

- **Always paise, always bigint.** No floats anywhere in storage.
- **Conversion at the edges only:**
  - Inbound: when the user (or future Excel parser) gives us "₹1,234.56", multiply by 100 → 123456.
  - Outbound: when formatting for display, divide by 100 → "₹1,234.56".
- **Signed amounts:** negative = debit (money out), positive = credit (money in). Sign at storage time; never at display time.

---

## Migrations

Postgres migrations from the start. Tool: Alembic (since FastAPI + SQLAlchemy is the natural Python stack). Every schema change is a migration; nothing is ever altered ad-hoc.

The migrations directory lives next to the backend code, runs in CI before tests, and runs at container start in deployed environments.

---

## v0 implementation notes

- **ORM:** SQLAlchemy 2.x (async). The repository pattern wraps it — agent code never touches sessions directly.
- **UUIDs:** generated app-side (`uuid7` for sortable IDs, or `uuid4` if `uuid7` adds complexity). Postgres `gen_random_uuid()` is fine if app-side is annoying.
- **Timestamps:** all `timestamptz`, all stored UTC. UI converts to user-local for display.
- **`jsonb` columns** (`Transaction.metadata`, `AgentDecisionLog.payload`): keep them small and schema-free. Don't try to validate them — that's what proper columns are for. Use them for *optional, occasionally-set, never-indexed* extras.

---

## Open questions

- **Should `Transaction.category` be a string or an FK to a Categories table?** Likely string for v0 (simpler), promote to FK in v0.5 when we have real data and want analytics. Trigger to revisit: "we want to rename a category and need every transaction updated atomically."
- **Vector dimension for `Memory.embedding`:** depends on OpenAI embedding model choice. `text-embedding-3-small` (1536d) is the v0 default unless we hit cost reasons to use a different one. Trigger to revisit: never, probably; this is a v1 concern.
- **Soft-delete vs hard-delete:** v0 uses hard-delete (KISS). Trigger to add `deleted_at` columns: first time we need to recover something a user deleted.

---

## Non-goals

- **No event sourcing.** Transactions are mutable rows, not an event log.
- **No CQRS, no projections, no separate read models.** One Postgres, queries hit it directly.
- **No materialized views in v0.** If a category-aggregate query becomes slow, we'll deal with it then; premature optimization here is exactly the trap [product.md](../product.md) warns about.
- **No analytics warehouse, no data pipeline.** That's a v1+ problem if ever.
