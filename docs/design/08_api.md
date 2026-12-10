# 08 — API

*Last updated: 2026-05-24*

The FastAPI backend that the Next.js frontend talks to. Encapsulates auth verification, conversation orchestration, and agent invocation.

## Purpose

- Expose a small, stable HTTP API the frontend can call.
- Verify Auth0 JWTs and resolve them to internal `User` rows.
- Orchestrate per-turn agent runs (call into LangGraph, persist results).
- Expose decision logs and seeded data for the dev inspector.

## Interface (high level)

The frontend never touches Postgres / Qdrant / the LLM directly — everything goes through the API. The API never authenticates with anything but Auth0 (no API keys, no service accounts in v0).

---

## Endpoints

### Auth & user

#### `POST /auth/sync`
Idempotent. Called by the frontend right after Auth0 login. Resolves the JWT, ensures a `User` row exists, optionally triggers initial seeding.

- **Auth:** Auth0 JWT (verified)
- **Body:** none (info comes from JWT)
- **Response:** `{ user_id, email, name, seeded: bool, seeded_at: datetime? }`
- **Side effects:**
  - Creates `User` row if `auth0_id` not seen before.
  - If `seeded_at` is null, triggers seeding job (see [02_mock_data.md](02_mock_data.md)).

#### `GET /me`
Returns the current user's profile + seeding status.

- **Response:** `{ user_id, email, name, seeded: bool }`

---

### Conversations

#### `POST /conversations`
Start a new conversation. Returns the conversation; in most cases the cold-start opener is generated synchronously and returned in the same response.

- **Auth:** Auth0 JWT
- **Body:** `{}` (no fields for v0)
- **Response:** `{ conversation_id, opener_message: Message | null }`
- **Side effects:**
  - `Conversation` row created.
  - Agent invoked with `cold_start: true`; resulting assistant `Message` persisted; decision logs written.

If the opener generation fails, the response returns `opener_message: null` and a status field. Frontend handles gracefully (shows a "give me a moment" state and retries on next page interaction).

#### `GET /conversations`
List the current user's conversations. Likely a single one for most v0 users.

- **Response:** `{ conversations: [{conversation_id, title, last_message_at, message_count}] }`

#### `GET /conversations/{id}`
Get conversation details + recent messages.

- **Auth:** JWT + the conversation must belong to the user (404 otherwise — not 403, so as not to leak existence)
- **Query:** `limit` (default 50), `before` (cursor for older messages)
- **Response:** `{ conversation_id, messages: [Message], has_more: bool }`

#### `POST /conversations/{id}/turn`
The big one. Sends a user message, waits for agent, returns the assistant response.

- **Auth:** JWT + conversation belongs to user
- **Headers:** `Idempotency-Key: <UUID>` (required) — see [06_conversation.md](06_conversation.md)
- **Body:** `{ content: string }`
- **Response:**
  ```
  {
    user_message: Message,
    assistant_message: Message,
    turn_id: UUID  // AgentTurn.id; decision-log group for the inspector
  }
  ```
- **Status codes:**
  - `200` on success
  - `409` if a turn is already in flight for this conversation, or the idempotency key matches an in-flight request
  - `503` `agent_unavailable` if the model provider is still unreachable after one retry (connection errors, timeouts, 429, 5xx). The message is honest and user-facing: *"I'm having trouble thinking right now. Give me a moment and try again."*
  - `504` `turn_timeout` if the whole turn passes `Tuning.turn_timeout_seconds` (60s)
  - `500` if the agent fails in an unrecoverable way (rare). A provider `400` lands here on purpose: it's a bug, not an outage
  - In every failure case the user message stays, the turn is marked `failed`, and a `turn_end` event records the error

The frontend disables the input box during the request; backend rejects double-submits via the idempotency key + conversation lock.

---

### Decision logs (dev inspector)

#### `POST /conversations/{conversation_id}/turn/stream` *(added after Step 8)*
The same turn as `POST .../turn`, with the same body and `Idempotency-Key`, sent as server-sent events.

- **Events:**
  - `status {text}`: what Vitta is doing.
  - `delta {text}`: reply text as it's written.
  - `chart {chart}`.
  - Then exactly one of `done` (the same shape as `TurnResponse`) or `error {code, message, status}`, using the same codes as the non-streaming endpoint.
- **An unknown conversation is a plain 404 before the stream starts.**
- **A disconnect doesn't stop the turn.** The turn runs in its own task and database session, so if the client goes away it still finishes and is saved. A replay by key returns `done` straight away.
- **Charts:** assistant messages may carry `metadata.chart` `{chart_id, kind: bars|flow|comparison, title, unit: inr|multiplier, series, rows: [{label, values, role, highlight}], caption}`. Amounts are paise.

#### `GET /summary` *(Phase C, Step C6)*
The end-of-day note: `{day, label: Today|Yesterday, text, source: model|template}`.

Code: [daily_summary.py](../../backend/app/services/daily_summary.py).

- **When:** after 6pm India time it covers today; before that, yesterday.
- **Facts are computed in code:**
  - day-to-day spending against a usual day (the last 90 days);
  - regular payments (rent, bills, subscriptions), listed separately;
  - top categories and the biggest single spend;
  - money saved and money received;
  - a budget warning, if any;
  - anything due in the next two days.
- **Wording:** the main reply model writes it, and gets only the facts that happened; zeros and empties are left out. On a quiet day the usual-day figure is left out too, because it got read as the amount spent.
- **Checks and fallbacks:**
  - Any amount in the wording that isn't in the facts means the plain template is used instead.
  - Quiet days always use the template.
  - A model error also falls back to the template, never an error response.
- **Storage:** kept per user per day (`daily_summaries`, migration `b4c5d6e7f8a9`) and rewritten only when the facts change.
- **Loading:** separate from `/glance`, so the home screen never waits on the model.

#### `GET /glance` *(Phase C, Step C2)*
The home screen's numbers, all computed in code from the same tools the agent uses. There is no model call ([glance.py](../../backend/app/services/glance.py)).

- **`safe_to_spend`:** today, the rest of the week, and the rest of the month.
  - Rest of the month = income this month − spending so far − bills still due − what's still to set aside. The set-aside is 20% of income (SIPs count towards it), or the goals' monthly needs if higher, until users set their own target in C4.
  - The daily figure is capped at the month's normal pace (flexible money ÷ days in the month), so a month-end surplus shows as `left_over_paise`, not as "spend it today".
  - Status: `ok`, `tight`, `over` or `no_income_yet`. When a card is charging interest, the note points left-over money at the card.
- **`month`:** spending so far in buckets (essentials, lifestyle, savings and investments, card interest), each against the average of the last three months.
- **`dues`:** bills and unpaid card statements due in the next 7 days, or overdue; card dues include the minimum.
- **`goals`.**
- **`insight`:** one, by priority: card interest last month, an unused subscription, a category up on the month before, a weekend spike (biggest category), one big spend.
- **`asks`:** the chat question behind each card.

#### `GET /protection` *(Phase D, Step D7)*
Insurance against need, person by person ([protection.py](../../backend/app/services/protection.py)). The guides are stated in `guides`.

- **`life`:** cover against need.
  - **Need:** about 10 × yearly income plus loans still owed, when anyone depends on the income.
  - **Also returned:** the cover as a multiple of income, the gap, and who depends on it.
  - **No dependents:** term cover isn't needed yet. Loans of ₹5 lakh or more are mentioned.
- **`people`:** each household member's health cover, as one of:
  - `own` (a family floater is marked `shared`);
  - `employer_only`, with its amount;
  - `none`;
  - `unknown`, when no policies are shared. This is never reported as "no cover".
- **`policies`:** each policy's yearly premium and `per_lakh_paise` (the premium for each ₹1 lakh of cover). `mixed` marks endowment, money-back and ULIP policies. Each also carries its nominee, renewal and maturity.
- **`gaps`:** most important first, with severity `high`, `medium` or `low`.
  - **Gaps it raises:** no health cover, employer-only cover, a life shortfall, a mixed policy's cost (compared with the person's own term cost per lakh), a missing nominee.
  - **A mixed policy is never "stop it".** The advice is to check its surrender value first.
  - **What the person told Vitta** ("I have no health insurance") is one gap, not two.
- **`renewals`:** policies renewing in the next 90 days.
- **`yearly_premiums_paise`:** premiums across all policies.

#### `GET /wealth` *(Phase D, Step D6)*
Investments and net worth ([wealth.py](../../backend/app/services/wealth.py)).

- **`holdings`:** each holding with:
  - its latest value, the amount put in (where the source gives it) and the gain;
  - its source (CAS, broker, EPF passbook, bank) and as-of date;
  - the goal it's for;
  - twelve month-end values.
- **`mix`:** value by bucket: equity, hybrid, debt and deposits, retirement (EPF, PPF, NPS), gold and other. `equity_share` matches the profile's.
- **`flows`:** recurring SIPs and transfers into savings, as the median a month.
- **`goal_links`:** goals backed by a holding.
- **Net worth:**
  - `net_worth_parts` are now, by part, with their basis. An unknown part is `null`.
  - `history` is the profile's twelve months, each now carrying `bank_paise`, `investments_paise`, `cards_paise` and `loans_paise`. Each month's net worth is their sum.
- **`investments_status`** is the coverage layer:
  - `told` gives `told_estimate_paise` (the person's own total, with no invented breakdown);
  - `missing` gives `investments_unlock`.

#### Plan *(Phase D, Step D5)*
The Plan page ([plan.py](../../backend/app/services/plan.py)). Every edit returns the whole plan, so knock-on effects show at once: a new target changes the budget's room and the next step.

- **`GET /plan`** returns:
  - the budget report and the savings plan;
  - active goals, plus finished ones (reached or set aside);
  - the priority ladder;
  - protection: the code's verdict, each policy with the household members it covers, and the coverage unlock when policies are missing.
- **The same functions as chat.** Edits go through the functions the chat's tools call, so "set my food budget to ₹8,000" in chat and the same edit here are one change:
  - **`PUT /plan/budget`** `{lines: [{envelope, amount_paise}]}` uses `set_budget`. The first save keeps the suggestion with these changes. An unknown envelope returns 422.
  - **`DELETE /plan/budget`** goes back to the suggestion, worked out afresh.
  - **`PUT /plan/savings-target`** `{amount_paise}` uses `set_savings_target`; `null` goes back to the suggestion (20% of usual income).
  - **`POST /plan/goals`** and **`PATCH /plan/goals/{id}`** use the goal repository.
    - **Fields:** description, target, date, `clear_target_date`, `saved_paise`, and `status`. `completed` or `abandoned` takes a goal off the plan; `active` brings it back. An unknown goal returns 404.
    - **`saved_paise` is the total saved so far.** The starting amount is set so that the transfers Vitta matched still count.
- **Goal status `no_date`:** a goal with an amount but no date can't be on track or behind. The ladder and the `goals_on_track` metric judge only goals that can be judged.

#### `GET /analysis?months=3|6|12` *(Phase D, Step D4)*
Every Analysis view, computed in code with no model call ([analysis.py](../../backend/app/services/analysis.py)). Any other `months` returns 422 `invalid_period`.

- **`months`:** month by month.
  - **Columns:** income, spending, saved and invested, savings rate, fixed against flexible, and net worth with what it covers.
  - **Source:** the financial profile's history, so the figures match Home and the chat.
  - **The month in progress** is flagged `partial` and has no savings rate.
- **`categories`:** spending per category per month, largest first. Each also has the last complete month, the month before, and the change between them.
- **`merchants`:** the top 10 by spending.
- **`recurring`:** regular payments, with the median charge and a yearly figure.
- **`calendar`** and **`weekdays`:** everyday (budgeted) spending, day by day and as weekday averages, plus `weekend_ratio`.
- **`card`:** each statement in the period: what was paid against it (full, part, minimum, unpaid, or pending before its due date), utilisation, and the interest charged in the cycle after.
- **`goals`.**
- **`net_worth_parts`:** today's parts, with `null` where a part is unknown, never 0.
- **`review`:** the last complete month against the six before it. It gives facts (income, spending, savings rate against usual, top costs, the biggest rise and fall over ₹500, card interest, net worth change) and plain sentences built from them in code.
  - **Overspending:** spending more than came in is said as an amount ("You spent ₹1,516 more than came in"), not as a negative percentage.
  - **"Usual":** a savings rate is compared with usual only when usual is above zero.
- **`bank_missing`:** true when there's no bank data, so the page can say so instead of showing zeros.

#### Transactions *(Phase D, Step D3)*
The Transactions page ([transactions.py](../../backend/app/services/transactions.py)).

- **`GET /transactions`:** one month, newest day first, with that day's money in and out.
  - **Parameters:** `month` (any day in it), `q`, `category`, `account_id`, `direction` (`in`/`out`).
  - **Search:** `q` without a month searches every month: name, bank description, merchant, counterparty and note. It returns at most 500 rows and sets `truncated` when there are more.
  - **Totals:** money in and out leave out excluded rows. They also leave out card bill payments, which move money between the person's own accounts; `moves_count` says how many.
  - **Also returned:** the months that have data, the accounts, and every category grouped for a picker ([categories.py](../../backend/app/domain/categories.py)).
- **`GET /transactions/{id}`:** the transaction, its original SMS, notification or statement lines, and the merchant's category rule if one is set.
- **`POST /transactions`:** a manual entry (`direction`, `amount_paise`, `name`, `category`, `day`, optional `account_id` and `note`).
  - **Account:** without one, it goes to a Cash account, created on first use.
  - **Effect:** a manual entry counts as spending or income but never moves a balance; balances come from the bank.
- **`PATCH /transactions/{id}`:** `name`, `category`, `note`, `excluded`.
  - **`apply_to_merchant: true`** saves a rule ("always categorise this merchant as…") and recategorises every past transaction from that merchant.
  - **Manual entries only:** `amount_paise`, `direction` and `day`. On an imported one these return 409 `not_allowed`: the bank's amount stands, and the fix is to exclude it.
- **`DELETE /transactions/{id}`:** manual entries only; an imported one returns 409 `not_allowed`.
- **Every page reflects a change on its next load:**
  - **Excluded rows:** hidden from every query by one ORM hook ([visibility.py](../../backend/app/db/visibility.py)), so the tools, metrics, dashboard and chat all agree. The Transactions page opts out with `include_excluded`, so it can show excluded rows.
  - **Balance history:** counts every imported row, excluded or not (the money did move), and never a manual one.
  - **Snapshots:** a change clears stored monthly snapshots from its month on, so they're written again.

#### `GET /decision-logs/{turn_id}`
Returns all decision-log rows for a single turn.

- **Auth:** JWT + the log belongs to a conversation belonging to the user (or the user has admin role)
- **Response:** `{ events: [DecisionLogEvent] }`
- **Each event:** see [07_observability.md](07_observability.md) for shape

#### `GET /decision-logs?conversation_id=...&limit=...`
Returns log group summaries for a conversation (turn-by-turn).

- **Response:** `{ groups: [{turn_id, message_preview, response_preview, duration_ms, total_tokens, has_errors}] }`
- *As built (Step 7):*
  - Groups come newest first. `limit` defaults to 20, maximum 100. An unknown conversation returns 404 `conversation_not_found`.
  - Each group also has `started_at`, `status`, `cold_start` and `warnings`. Warnings are `ungrounded_amounts`, `tool_limit_reached` or `markdown_removed`: worth a look, but not errors.
  - `has_errors` is true when the turn failed or any event carries an `error`, such as a tool error.
  - Previews are 120 characters with whitespace collapsed. Duration and tokens come from the `turn_end` event.
  - The response is built in three queries, whatever the limit ([inspector.py](../../backend/app/services/inspector.py)).

---

### Health / meta

#### `GET /healthz`
Standard health check. Returns 200 if the API is up and Postgres is reachable.

- **No auth required**
- **Response:** `{ status: "ok", db: "ok", qdrant: "ok" }`

#### `GET /version`
Returns build SHA + deploy timestamp. Useful for debugging which version of the agent / prompts is live.

- **Response:** `{ sha, deployed_at, prompt_version }`

---

## Auth verification

Auth0 issues a JWT after login on the frontend; frontend attaches it as `Authorization: Bearer <token>` on every request.

### Verification flow per request

1. **Extract** the Bearer token.
2. **Verify signature** against Auth0's JWKS (cached locally, refreshed every hour).
3. **Verify claims:** issuer, audience, expiry.
4. **Extract** `sub` (the Auth0 user identifier), `email`, `name`.
5. **Resolve** to `User` row by `auth0_id` lookup. If absent and request is anything other than `POST /auth/sync`, return 401.
6. **Inject** `current_user: User` into the FastAPI dependency tree.

This whole flow is a single FastAPI dependency. Endpoints declare `current_user: User = Depends(get_current_user)` and get a verified user automatically.

*As built (Step 8):* [dependencies.py](../../backend/app/api/dependencies.py) and [tokens.py](../../backend/app/auth/tokens.py).

- **Tokens are always verified when present.**
  - RS256 only.
  - Issuer, audience, `exp`, `iat` and `sub` are required, with 30s clock leeway.
  - The JWKS is fetched asynchronously and cached for an hour.
  - An unknown `kid` triggers one early refresh, at most once a minute.
  - If Auth0 is unreachable, the cached keys keep working.
- **Requests without a token** resolve to `DEV_AUTH0_ID` (or `X-Dev-Auth0-Id`) only when `ENV=development`. Production returns 401 `missing_token`.
- **Errors:**
  - 401 `invalid_token`, whose details give the reason (expired, wrong audience, wrong issuer, unknown signing key).
  - 401 `user_not_synced`.
  - 503 `auth_unavailable`.
  - 501 `auth_not_configured` when a token arrives but Auth0 isn't configured.
- **`POST /auth/sync`:**
  - Email and name come from the token if present, otherwise from Auth0 `/userinfo`. Access tokens don't carry them by default.
  - The email is lowercased.
  - A new account is seeded with a persona chosen by hashing `sub`, which looks random across users and stays stable per user.
  - The same email under a different `sub` returns 409 `email_in_use`.
  - `is_dev` is refreshed from `DEV_EMAILS` on every sync.
  - The response adds `is_dev`.
- **The decision-log endpoints require `is_dev`** in production. Otherwise they return 403 `dev_only`. Locally, everyone counts as a developer.

### Multi-tenancy enforcement

After auth resolution, **every DB query is scoped by `current_user.id`** via repository functions. Endpoints never write raw SQL or compose queries that take a `user_id` from the request body. The user_id is always the authenticated user.

If an endpoint receives a path parameter like `conversation_id`, the repository function checks that the conversation belongs to `current_user.id`. Mismatch → 404 (not 403, to avoid leaking existence).

---

## Request/response shape conventions

Pydantic models everywhere. Auto-generated OpenAPI spec at `/docs` and `/openapi.json`.

- **All request bodies are Pydantic models.** No raw dicts.
- **All response bodies are Pydantic models.** Including error responses.
- **Standard error envelope:**
  ```
  {
    "error": {
      "code": "string",       // stable enum, e.g., "conversation_not_found"
      "message": "string",    // human-readable
      "details": { ... }      // optional, additional context
    }
  }
  ```
- **Money in API payloads:** `paise` field name suffix everywhere (e.g., `amount_paise`). Never `amount`. Forces both ends to think about units.
- **Datetime:** ISO 8601 with timezone. UTC at storage; let the frontend localize.

---

## Rate limiting

Lightweight, in-memory or Redis-backed (deployment-dependent):

- **`POST /conversations/{id}/turn`:** 30 requests/minute per user, hard. Going above returns 429.
- **All other endpoints:** 120 requests/minute per user (generous; mostly UI-driven).

This is to prevent runaway costs (OpenAI tokens) more than security. The free-tier of v0 deployment will have its own limits too.

---

## CORS

The API allows requests from:
- The deployed Next.js origin (production)
- `localhost:3000` (development)

No wildcards.

---

## Streaming (not v0)

Per [03_agent.md](03_agent.md), v0 does not stream agent responses. The `/turn` endpoint blocks until the agent finishes. UI shows a thinking indicator.

**Why not yet:**
- Streaming adds frontend complexity (chunked rendering, partial message state).
- LangGraph's streaming surface is solid but requires careful node design to expose tokens.
- v0's turn latency (1–5s typical) is short enough that blocking is acceptable.

V0.5 likely adds streaming as part of the real-data milestone.

---

## OpenAPI spec

FastAPI auto-generates the spec. Useful for:
- Frontend code-gen (optional; can hand-write the TS types instead).
- Manual testing via the auto-generated `/docs` UI.
- Future portfolio: linking to the live `/docs` is a clean "look at the API" demo.

---

## Open questions

- **Should `/turn` return decision logs inline or only via `/decision-logs/{turn_id}`?** Tradeoff: inline keeps the dev inspector fast (no second roundtrip), but bloats every response. **Default: return only the `turn_id`**, fetch logs separately when the inspector panel opens. Trigger to revisit: inspector feels laggy.

- **Should we expose seeded data (transactions, bills) via API for the inspector or only via the agent?** Probably yes — a `GET /me/transactions?...` endpoint feeds the inspector a "raw data" tab. **Holding for now**; add when the inspector design firms up.

- **Background job triggers (seeding, categorization).** For v0, run inline with `/auth/sync` (seeding) and at seed time (categorization). If they become slow, push to a background queue. Trigger: a 5+ second `/auth/sync` response.

- **API versioning.** Path prefix `/v1/`? Header? Currently: no version prefix; we'll regret this exactly when we ship a v0.5 that breaks the contract. Decision: **add `/v1/` prefix from the start.** Cheap insurance.

---

## Non-goals

- **No GraphQL.** REST. The surface is small enough.
- **No public API for third parties.** This is a frontend-to-backend API. No external developers.
- **No WebSockets in v0.** Polling is enough for the dev inspector if needed; streaming is a v0.5 concern.
- **No API keys.** Auth0 JWT is the only auth method. No service-to-service in v0.
- **No bulk endpoints.** Per-turn, per-conversation. Bulk operations (admin export, etc.) are v1+.
