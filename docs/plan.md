# Vitta — Implementation Plan

*Last updated: 2026-11-26*

This is the working plan for building the product. Use it every day while developing. [product.md](product.md) covers *what and why*, the [design docs](design/README.md) cover *how each component works*, and this doc covers *what to build next, in what order, and when it counts as done*.

There are no dates or time estimates. Work through the steps in order, finish one before starting the next, and tick it off.

---

## 1. How to use this doc

- **Work in step order.** Each step builds on the ones before it. Don't start a step until the previous one passes its exit check.
- **Tick tasks as they finish** (`- [x]`). Update the status snapshot (§3) when a gap closes.
- **Every step links to its design doc.** Read that doc's section before you start.
- **If you depart from a design doc, record it in the decisions log (§7)** and update the design doc. Design docs describe what is built, not what was once intended.
- **After each step, add one line to the progress log (§10)** saying what was done and what's open.

---

## 2. Goal for v0

> A **deployed v0** at a live URL, behind **Auth0**, used by **5 friendly users**, where all six v0 flows ([product.md § V0 demo-able flows](product.md#v0-demo-able-flows)) work against the **real OpenAI model** and pass the eval suite.

The bar for "done": a stranger signs up and gets seeded data, then sees a specific opener (Flow 0). They ask "can I afford X?" and get an answer grounded in their goals (Flow 2) and ask where their money went (Flow 3). They come back in a new conversation and the agent remembers their commitment (Flow 4). You can open any of those turns in the inspector (Flow 5).

**Order:** agent quality first (Phase A), then real infrastructure and users (Phase B). The core demo has to be good before anyone else sees it.

Not part of v0: statement upload, charts, streaming, proactive notifications. Those come in v0.5 (§8).

---

## 3. Status snapshot (as of 2026-11-26)

### Built

| Area | What exists | Design doc |
|---|---|---|
| Data model | 9 tables, Alembic initial migration, paise everywhere, `user_id` on every row | [01](design/01_data_model.md) |
| Mock data | 5 personas A–E, merchant catalogue, deterministic generator, idempotent seeding ([seed/service.py](../backend/app/seed/service.py)) | [02](design/02_mock_data.md) |
| Agent | LangGraph runner with all 7 nodes, two model tiers, `LocalAgentModel` for running without a key ([graph.py](../backend/app/agent/graph.py), [model.py](../backend/app/agent/model.py)) | [03](design/03_agent.md) |
| Memory | Postgres as source of truth, Qdrant per-user vector search, word-overlap fallback, exact-match dedupe ([memory/service.py](../backend/app/memory/service.py)) | [04](design/04_memory.md) |
| Tools | 7 deterministic tools, including pattern detection and the `simulate_purchase` verdict ([tools/finance.py](../backend/app/tools/finance.py)) | [05](design/05_tools.md) |
| Conversation | Staged commits, idempotency keys, 409 on concurrent turns, cold-start opener ([services/conversations.py](../backend/app/services/conversations.py)) | [06](design/06_conversation.md) |
| Observability | Decision log row per event, `GET /v1/decision-logs/{turn_id}` | [07](design/07_observability.md) |
| API | `/v1` conversations, turn, decision logs, `/healthz`, `/version`, error envelope | [08](design/08_api.md) |
| Frontend | Next.js chat page, resumes last conversation, inspector drawer ([chat-shell.tsx](../frontend/components/chat-shell.tsx)) | [09](design/09_frontend.md) |
| Infra | Backend CI (ruff, format, mypy strict, pytest, alembic), Dockerfile, compose | [10](design/10_infra.md) |

### Gaps

| # | Gap | Where | Fixed in |
|---|---|---|---|
| G1 | ~~**Goals are never created from chat.**~~ The extraction prompt excludes them and nothing else writes Goal rows, so `_goal_buffer` in `simulate_purchase` always returns 0. This breaks goal-grounded answers and Flow 4. | [model.py](../backend/app/agent/model.py), [finance.py](../backend/app/tools/finance.py) | ✅ Fixed in Step 2 |
| G2 | ~~Memory extraction only sees the user's message. Dedupe is exact-match only. `MemoryRepository.supersede` and `.archive` exist but nothing calls them.~~ | [memory/service.py](../backend/app/memory/service.py), [repositories/memories.py](../backend/app/repositories/memories.py) | ✅ Fixed in Step 3 |
| G3 | ~~The graph is linear: it never loops from execute_tools back to plan_tools, and the planner never sees tool results.~~ | [graph.py](../backend/app/agent/graph.py) | ✅ Fixed in Step 4 |
| G4 | ~~The `search_memories` tool is missing.~~ | [tools/registry.py](../backend/app/tools/registry.py) | ✅ Fixed in Step 4 |
| G5 | ~~No LLM retry or honest error message. No 60s turn cap.~~ | [model.py](../backend/app/agent/model.py), [services/conversations.py](../backend/app/services/conversations.py) | ✅ Fixed in Step 5 |
| G6 | ~~Tools use `date.today()` (the server's timezone), not Asia/Kolkata.~~ | [finance.py](../backend/app/tools/finance.py) | ✅ Fixed in Step 5 |
| G7 | No Auth0. `get_current_user` only works in development. No `/auth/sync` or `/me`. | [api/dependencies.py](../backend/app/api/dependencies.py) | Steps 8–9 |
| G8 | No rate limiting, no structured JSON request logs, no list endpoint for decision logs. | [main.py](../backend/app/main.py), [api/conversations.py](../backend/app/api/conversations.py) | Steps 7, 10 |
| G9 | Not deployed. Not a git repo. No frontend CI. `qdrant:latest` unpinned. | [compose.yaml](../compose.yaml), [ci.yml](../.github/workflows/ci.yml) | ~~Step 1~~ git, Qdrant pin and frontend CI done · Step 11 |
| G10 | `TransactionCategoryCache` is defined but unused. The catalogue sets categories, which is fine for v0. | [db/models.py](../backend/app/db/models.py) | v0.5 |
| G11 | ~~**The agent shows wrong rupee amounts.** Tools return paise and the LLM converts them itself, e.g. rent ₹35,000 shown as "₹3,500" (cheap profile, first baseline). Breaks the hard rule "never produce confidently-wrong financial numbers". | [agent/tools.py](../backend/app/agent/tools.py), [model.py](../backend/app/agent/model.py) ~~ | ✅ Fixed: amounts reach the model pre-formatted in code, and every reply is checked (`ungrounded_amounts` in the log, `amounts_grounded` on every eval turn). Remaining flags are sums the model adds up itself; the fix is giving tools totals and tightening the prompt (Step 6) |
| G12 | ~~The OpenAI path never worked: `ToolPlan.arguments` (a free-form object) is rejected by strict structured outputs.~~ | [schemas.py](../backend/app/agent/schemas.py) | ✅ Fixed (arguments sent as a JSON string; offline strict-schema test added) |

---

## 4. Definition of done (every step)

A step is done only when all of these hold:

- [ ] Code has tests (unit tests for tools and repositories, a graph-level test for agent behaviour).
- [ ] `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy app` and `uv run pytest` all pass. The frontend also passes `npm run lint`, `npm run typecheck` and `npm run build`.
- [ ] Every new decision path writes a decision-log event using the event names in [07](design/07_observability.md#what-gets-logged).
- [ ] Schema changes go in a new Alembic migration with a working `downgrade()`.
- [ ] The affected design doc is updated if behaviour changed, and departures are recorded in §7.
- [ ] The exit check for the step passes.
- [ ] Changes are committed with a descriptive message.

---

## 5. Steps

### Phase A — Agent quality

The goal of this phase is to make the core demo genuinely good while it's still local and fast to iterate on.

#### Step 1 — Repo and eval harness
- [x] `git init`, first commit, push to a GitHub repo ([imt08/Vitta](https://github.com/imt08/Vitta)). CI goes green on the first push.
- [x] Fix the flaky `test_conversation_api` (decision-log events tied on `created_at`; now ordered by a per-turn `sequence`).
- [x] Pin the Qdrant image in [compose.yaml](../compose.yaml) to a specific version (`v1.20.2`).
- [x] Add a `frontend` job to [ci.yml](../.github/workflows/ci.yml): `npm ci`, lint, typecheck, build.
- [x] Confirm both CI jobs are green on GitHub.
- [x] Baseline run with `--model openai` (cheap profile). Found G11 and G12.
- [x] Create `backend/evals/` ([README](../backend/evals/README.md)):
  - `scenarios/*.yaml`: a persona, a list of sessions, each a list of user turns, plus checks per turn.
  - Scenarios to write: **Priya S1+S2** (a savings plan, then a purchase three days later), **Flow 0 opener** for each persona, **Flow 2 affordability**, **Flow 3 spending review**, **Flow 4 cross-session memory** (goal stated in conversation A, recalled in conversation B), **change of mind** (for Step 3).
  - `run.py`: seeds a user, drives `ConversationService.run_turn`, then checks the decision logs. Checks cover tools called (by name and order), `memory_read` and `memory_write` counts and kinds, `goal_extracted`, and response length. Results are printed as a table.
  - Runs in CI with `LocalAgentModel` on the structural checks. Runs by hand with `OPENAI_API_KEY` for quality.
- **Exit check:** the evals run and fail exactly where G1–G4 predict.

#### Step 2 — Goals from conversation (G1)
- [x] [schemas.py](../backend/app/agent/schemas.py): add `GoalCandidate` (`description`, `target_amount_rupees | None`, `target_date: "YYYY-MM-DD" | None`, `action: create | update`, `matches_goal_id | None`) and add `goals: list[GoalCandidate]` (max 2) to `MemoryExtraction`.
- [x] [model.py](../backend/app/agent/model.py): update the `OpenAIAgentModel.extract_memories` prompt so goals are allowed. Pass the active goals so the model can choose update instead of create. Update the rules in `LocalAgentModel` to match ("save ₹X for/by…").
- [x] New `backend/app/repositories/goals.py` (user-scoped, same pattern as [repositories/memories.py](../backend/app/repositories/memories.py)): `list_active`, `create`, `update`.
- [x] `maybe_extract_memory` in [graph.py](../backend/app/agent/graph.py) writes or updates Goal rows and logs `goal_extracted` with `{goal_id, description_preview, action}`.
- [x] The rupee-to-paise conversion is done in code, not by the LLM. Reuse [domain/money.py](../backend/app/domain/money.py).
- **Exit check:** in Priya S1, "put aside ₹30,000 for my house fund" creates or updates a goal. In S2, `simulate_purchase` reports a non-zero `goal_buffer_needed_paise`.

#### Step 3 — Memory lifecycle (G2, [04 phase 3](design/04_memory.md#implementation-phases-inside-v0))
- [x] Extraction input = the user message + the previous assistant message + a short summary of this turn's tool results. "I'll do that" only makes sense in context.
- [x] Meaning-based dedupe in `MemoryService.write`: embed the candidate and `vector_store.search` the top 3. A match with cosine ≥ **0.85** of the same kind counts as a duplicate, so touch it instead of writing a new one. Make the threshold a setting in [config.py](../backend/app/config.py).
- [x] Conflicts: the extractor marks a candidate `supersedes_memory_id` (it gets the retrieved memories as input). `MemoryRepository.supersede(old_id, new_id)` and `.archive(id)` already exist; wire them in.
- [x] The `memory_write` log uses `relation_to_existing ∈ {new, duplicate, supersede}`.
- [x] Finished commitments: the extractor returns `completed_memory_ids`; `MemoryService.complete` archives them (commitments only, this user only) and logs `memory_archived`.
- [x] Over-fetch in `MemoryService.search` so superseded or archived vectors don't crowd active memories out of the top k.
- **Exit check:** the change-of-mind eval passes. The old memory is `superseded`, and only the new one is retrieved.

#### Step 4 — Tool loop and `search_memories` (G3, G4)
- [x] [graph.py](../backend/app/agent/graph.py): add a conditional edge `execute_tools → plan_tools` while `cycles < 2` and the planner asked for more. Cap the total at 8 tool calls per turn. Add a `planning_cycles` field to `AgentState`.
- [x] `plan_tools` gets the previous tool results, including errors, so it can choose a different approach ([03 error handling](design/03_agent.md#error-handling)).
- [x] When the limit is hit: log `tool_limit_reached` (with the calls not run) and tell the reply to say plainly what it could not check. Deviation from 03_agent.md's canned "got tangled up" message, logged in §7.
- [x] Add a `search_memories` tool, built per turn in [tools/memory.py](../backend/app/tools/memory.py) because it needs the turn's MemoryService that wraps `MemoryService.search` and returns `MemoryView` ([05](design/05_tools.md#search_memoriesuser_id-query-k5--listmemoryview)).
- [x] Exact repeat calls are dropped (`repeats_dropped` in `tool_plan_decided`); each plan logs its `round`.
- **Exit check:** the Priya S2 eval ("Should I buy the ₹80K MacBook?") calls `simulate_purchase` (balance, bills, goal) and reads the S1 commitment memory. The reply links the purchase to the house-fund plan.

#### Step 5 — Reliability (G5, G6) and commitment due dates
- [x] LLM calls: retry once with backoff on timeouts, rate limits and 5xx. On a second failure, return the honest message "I'm having trouble thinking right now — give me a moment and try again" and mark the turn failed.
- [x] Wrap `runner.run` in `asyncio.wait_for(…, 60)` and return **504** with the error envelope.
- [x] Add a `today_ist()` helper in [domain/](../backend/app/domain/) and use it instead of `date.today()` in the tools.
- [x] Commitment due dates: a migration adds a nullable `due_on: date` to `memories`. The extractor fills it in code (parse "on the 25th" deterministically, not with the LLM). `retrieve_context` always includes active commitments due in the next 7 days, alongside the semantic results.
- [x] OpenAI client: 30s timeout and one SDK retry (was 10 min and two). Outages (connection, timeout, 429, 5xx) become **503** `agent_unavailable`; a 400 stays a 500 because it is a bug. The UI already shows the message and restores the draft.
- [x] Error paths read plain IDs captured before the turn runs (after a rollback, expired ORM objects crashed with `MissingGreenlet`).
- [x] Backstop: a plainly stated "I've transferred / I paid…" marks the matching commitment done when the model misses it.
- **Exit check:** tests cover retry success, retry failure, timeout and due-date parsing.

#### Step 6 — Prompt v0.2
- [x] Run the full eval suite against OpenAI and read every response.
- [x] Write `prompts/system_v0.2.md` against [product.md § Tonal stance](product.md#tonal-stance):
  - Reassure, be honest, ground the answer in goals.
  - One paragraph and one offered next step; no bullets in default replies.
  - Briefly acknowledge newly saved commitments.
  - Name the goal when an affordability verdict touches it.
  - Never quote a balance from memory; balances come from tools only.
- [x] Pass the system prompt as `instructions` on the Responses API rather than prepending it to the input. Bump `prompt_version` to `v0.2` and add it to the `turn_start` payload.
- [x] Presentation in code: markdown is stripped from replies (`markdown_removed` logged), category codes reach the model as words, amounts from ₹100 up as whole rupees ([presentation.py](../backend/app/agent/presentation.py)).
- [x] Evals check `plain_text` and `ends_with_question` on every turn; the summary line shows the prompt version.
- [x] New tool `estimate_savings_room` ("how much can I save this month"), because without it the model either did the arithmetic or quoted the wrong figure (bills as savings).
- [x] Code backstops for plainly stated commitments the extractor misses.
- [x] Goals carry a code-computed `days_until_target`; the intent classifier gets definitions; the planner gets tool-choice hints.
- **Exit check:** all 5 personas give a specific, non-obvious opener. Every eval passes against OpenAI. Record token costs per turn.

#### Step 7 — Inspector list view
- [x] `GET /v1/decision-logs?conversation_id=&limit=` returns `{groups: [{turn_id, message_preview, response_preview, duration_ms, total_tokens, has_errors}]}` ([08](design/08_api.md#decision-logs-dev-inspector)).
- [x] Add a turn list to the frontend inspector drawer. Clicking a turn shows its timeline.
- **Exit check (end of Phase A):** every eval is green locally against OpenAI, and the Priya S1→S2 demo works without a script.

### Phase D — The whole financial picture (current focus, from 2026-12-07)

*Why this phase:* the vision is now a family office for people and families starting out
([product.md, "Vision and shape (2026-12-07)"](product.md#vision-and-shape-2026-12-07)). It
covers all ten areas of personal finance, with an analytical dashboard on computer and phone,
and an AI that reasons over the whole picture.

**Ground rules:**
- **Every data source is optional.** The app is useful with what the person has and grows with
  each layer: told to us, bank, cards and loans, investments, insurance, household.
- **Unknown is never zero.** Every metric carries its basis (`data`, `user_stated`,
  `estimated` or `unknown`) and what it covers.
- **One metrics layer,** computed in code with monthly snapshots, read by every page and by the
  AI.
- **Test at each level.** Transactions only, then plus cards, then everything: each level must
  make sense on its own.
- **Carried over from Phase C:** sample data stands in for the pipeline, code computes and the
  model advises, categories never products, and the web app is responsive and installable.

#### Step D1 — Foundation: data model, coverage, metrics layer
- [x] Data model for all areas:
  - Holdings (asset class, units or value, cost, source, as-of date).
  - Loans with terms (rate, tenure, outstanding).
  - Insurance policies (type, insured members, cover, premium, renewal, nominee).
  - Households with members and dependents.
  - Facts the user told us (with a `user_stated` basis).
- [x] A coverage model per user: each layer's presence, source and freshness.
- [x] The metrics layer: named metrics with basis and coverage, plus monthly snapshots.
  Existing tools (budget, savings, priorities, glance) move onto it, and the "unknown is never
  zero" fixes go in. For example, "Nothing goes into SIPs" becomes "can't see investments"
  when that layer is missing.
- [x] 12 months of sample data across the areas, with the five people given *different
  coverage* (some with no investment data, some with no insurance documents) so every level
  gets exercised.
- [x] The agent gets the financial profile and the coverage map in context.

#### Step D2 — App shell and Home dashboard
- [x] Responsive shell: a sidebar on a computer, a bottom tab bar on a phone, and chat
  available on every page (side panel or tab).
- [x] Home as an analytical dashboard:
  - today, this week and this month against budget, with a pace chart;
  - money (balances, card owed, available limit);
  - budget by category;
  - what's coming up;
  - big expenses made and planned;
  - recent transactions;
  - savings and goals;
  - protection status;
  - one insight or next step.

  Every widget has an empty state for a missing layer.

#### Step D3 — Transactions page
- [x] List grouped by day, with search, filters and a running total.
- [x] Each transaction expands to show its original source.
- [x] Add (manual entries), edit (category, merchant, note, with "always categorise this
  merchant as…"), and exclude imported transactions; real delete only for manual ones.
- [x] Every page reflects edits immediately.

#### Step D4 — Analysis page
- [x] A period selector, and these views:
  - income against spending against savings, with savings rate;
  - categories over time, and month-on-month changes;
  - fixed against flexible;
  - merchants and recurring payments;
  - a calendar heatmap and weekday patterns;
  - credit card;
  - goals;
  - net worth.
- [x] A month-end review.

#### Step D5 — Plan page
- [x] Budget, savings target, goals, protection, and where savings go next, all editable
  directly (chat stays an alternative way to make the same changes).

#### Step D6 — Investments and net worth
- [x] Holdings, asset mix, net worth over time, and investments linked to goals.
- [x] The AI can answer questions like "prepay the loan or raise the SIP?" from the whole
  picture.

#### Step D7 — Protection
- [x] Life cover against need, health cover per person (own, employer, parents), gaps, cost
  per policy (where mixed policies show up as expensive), renewals and nominees.

#### Step D8 — Debt details
- [ ] Loan terms, the real cost of each loan, debt ratios, payoff plans, and prepay-or-invest.

#### Step D9 — Family
- [ ] Household members, joint and personal accounts, dependents, shared costs, and the family
  view.

#### Step D10 — Tax and FIRE
- [ ] General-rule tax guidance (deductions, regime).
- [ ] Financial-independence number, savings rate and years to independence.

### Phase C — Product features (done 2026-12-06)

*Why this phase:* the product was reframed ([product.md, "Product shape"](product.md#product-shape-decided-2026-11-29)). Vitta guides and suggests across a person's whole financial life, with recent earners as the wedge. The first screen is a **daily glance**, with the AI chat one tap away. Phase B (Auth0 frontend, hardening, deploy, users) is parked until these features exist.

**Ground rules for this phase:**
- **Sample data stands in for the data pipeline.** It's the *structured form we would store after processing* bank statements, credit card statements, transaction SMS and UPI notifications. It carries only fields those sources can really give, plus what processing derives (category, clean merchant, channel). Parsers, duplicate merging, filtering non-transactions, confidence and review, learned corrections and auto-created accounts all wait for the pipeline work in §8.
- **Web demo now, mobile later.** The backend stays API-first and the frontend is responsive and installable as a PWA, so the same product can later become an Android or iOS app (a wrapper like Capacitor, or a native client on the same API). Nothing in the UI may assume a desktop.
- **Code computes, the model guides.** Budgets, safe-to-spend, savings targets and priority checks are computed in code. The agent explains and suggests.

#### Step C1 — Processed data model and sample data
- [x] Extend the schema to the processed shape:
  - Accounts: institution and account mask (last 4).
  - Credit cards: credit limit, plus card statements (period, total due, minimum due, due date).
  - Transactions: channel (UPI, card, NEFT, IMPS, ATM, auto-debit, cash), counterparty (merchant or UPI ID), reference, and provenance (source kind, plus the original text as a statement line, SMS or notification).
- [x] Rebuild the sample personas, with at least one recent earner (first salary a few months ago). Their raw descriptions look like real narrations and SMS. Each persona tells a story the features can find.
- [x] Existing tools, evals and tests still pass on the new data.

#### Step C2 — Daily glance (home screen)
- [x] `GET /v1/glance`, computed in code: safe to spend today and for the rest of the week, this month's budget progress, bills and card dues in the next 7 days, goal progress, and one insight.
- [x] A home page that reads at a glance and works on a phone. Tapping any card opens the chat with that topic.

#### Step C3 — Budget planning and tracking
- [x] A budget proposed in code from income and the last few months' spending, in a few buckets, adapted to Indian costs (rent, EMIs, SIPs).
- [x] The user adjusts it by talking ("make food ₹8,000"), through an agent tool that writes the budget. No forms.
- [x] Progress per bucket, with early warnings ("80% of food with 12 days left") on the glance and in chat.

#### Step C4 — Savings planning
- [x] A monthly savings target, and goals with dates. Progress comes from transfers recognised in the data.
- [x] Goals created in chat (already built) show up on the glance.

#### Step C5 — Where to direct savings
- [x] A priority check computed in code: emergency fund (months of essentials covered), high-interest debt (a revolving card balance), insurance (asked, not inferred), then long-term investing by category. Categories only, never specific funds or stocks (SEBI).
- [x] The agent explains the next step in plain words.

#### Step C6 — Daily summary
- [x] A short end-of-day summary, computed from the day's data and worded by the model. It appears on the glance in the evening. Delivering it as a notification waits for the mobile app.

#### Step C7 — Mobile-ready web app
- [x] PWA manifest, icons, installable, and a phone-first layout check of every screen.

*Later:* FIRE (financial-independence number, savings rate, years to independence).

### Phase B — Real infrastructure and users (parked 2026-11-29)

#### Step 8 — Auth0 on the backend (G7)
- [ ] Create an Auth0 tenant with an API (audience) and a regular web app. *(You do this; needed for Step 9.)*
- [x] `get_current_user`: verify the Bearer JWT against JWKS (cached, refreshed hourly), check issuer, audience and expiry, then resolve by `auth0_id`. Add a dependency (e.g. `pyjwt[crypto]`). Keep the development path as is behind `ENV=development`.
- [x] `POST /v1/auth/sync`: create the user if new. If `seeded_at` is null, seed a random persona with `seed_user` from [seed/service.py](../backend/app/seed/service.py). Returns `{user_id, email, name, seeded, seeded_at}`.
- [x] `GET /v1/me`.
- [x] Add `is_dev` to the user (migration) so the inspector can be hidden from everyone else.
- **Exit check:** tests with locally signed RS256 tokens cover valid, expired, wrong audience and unknown-user cases.

#### Step 9 — Auth0 on the frontend
- [ ] Add the Auth0 SDK for Next.js, using the version that supports Next 16 and the App Router. Add login, callback and logout.
- [ ] [lib/api.ts](../frontend/lib/api.ts) attaches the access token. First load calls `/auth/sync` and shows "setting up your data…" until `seeded` is true.
- [ ] Show the inspector only when `/me` reports `is_dev`.
- [ ] Error states from [09](design/09_frontend.md#error-states): expired session goes to login, failed turns are retryable.
- **Exit check:** locally, a new Auth0 user signs up, gets seeded and sees the opener.

#### Step 10 — Production hardening (G8)
- [ ] Rate limiting in memory, per user: **30/min** on `/turn`, **120/min** elsewhere, returning 429 with the error envelope. One process is fine for v0.
- [ ] Structured JSON logs on stdout with a `request_id` middleware, plus `user_id` and `duration_ms` per request.
- [ ] CORS origins from environment variables, with no wildcards.
- [ ] Add `.env.example` to `backend/` and `frontend/` with placeholder values only.
- **Exit check:** a test confirms the 429. Logs parse as JSON.

#### Step 11 — Deploy (G9)
- [ ] **Railway:** backend service from the Dockerfile plus managed Postgres. Migrations run at start via [docker-entrypoint.sh](../backend/docker-entrypoint.sh). Pick a region close to India if one is offered.
- [ ] **Qdrant Cloud** free cluster, with `QDRANT_URL` and `QDRANT_API_KEY` set in Railway.
- [ ] **Vercel:** frontend from `frontend/`, with `NEXT_PUBLIC_API_URL` and the Auth0 variables set.
- [ ] `.github/workflows/deploy-backend.yml`: on push to `main` after CI passes, deploy, then smoke-test `GET /v1/healthz`.
- [ ] Set up an UptimeRobot check on `/v1/healthz`.
- **Exit check:** sign up on the live URL, see the opener, and complete an affordability turn. The inspector shows the turn.

#### Step 12 — Friendly users
- [ ] Onboard 5 users. Watch at least 2 sessions live and take notes using the [user_research_v0.md](user_research_v0.md) guide.
- [ ] Look through the inspector for failed turns, empty memory reads and wrong tool choices. Log each as a short issue.

#### Step 13 — Fixes and demo
- [ ] Fix the issues from Step 12, highest severity first. Wrong numbers come before tone problems.
- [ ] Update the root README with what the product is, the live URL, the architecture diagram and how to run it locally.
- [ ] Write a demo script covering Flow 0 → 2 → 3 → 4 (new conversation) → 5 (inspector), under 90 seconds each.

#### Step 14 — Release v0
- [ ] Run the full evals against production and post the results to the README or release notes.
- [ ] Tag `v0.1.0` and write release notes.

---

## 6. Optional for v0

These are in the steps above but aren't essential to the v0 goal. If one turns into a long detour, move it to v0.5 and record that in §7. **Always essential:** evals (Step 1), goal creation (Step 2), the tool loop (Step 4), Auth0 and deployment (Steps 8–11).

1. The inspector turn list (Step 7). The per-turn drawer is enough.
2. Commitment due dates (Step 5). Semantic retrieval of commitments still works.
3. The `search_memories` tool (Step 4). `retrieve_context` already runs a memory search.
4. Fancy frontend states: the "taking longer" hint and toast retries.
5. Structured JSON logs (Step 10). Railway's plain stdout is acceptable for 5 users.

---

## 7. Decisions and deviations log

Append new entries at the top. Format: date, decision, why, and which design doc was affected.

- **2026-12-07** — Vision revised: a family office for people and families starting out. It covers all ten areas of personal finance (insurance as a full area), with an analytical dashboard as the home on computer and phone, five pages (Home, Analysis, Transactions, Plan, Chat), and an AI that reasons over a metrics layer. Data is layered and every source is optional, so unknown is never treated as zero. This supersedes "chat-native, never a dashboard". New Phase D. *Why:* the user's direction after Phase C and a review of what users would check daily, weekly and monthly. *Docs:* [product.md](product.md).
- **2026-11-29** — New Phase C (product features) ahead of Phase B. Sample data is the *processed* form of bank, card, SMS and UPI-notification data, and the pipeline work waits. The web demo comes first, built to become an Android or iOS app later. The daily glance is the first screen, with chat on top. *Why:* reframed product (product.md, "Product shape"); a review of two open-source SMS trackers showed tracking alone is becoming a commodity, so the value is in the guidance. *Docs:* [product.md](product.md).
- **2026-11-28** — Auth0 parked after Step 8's backend work; main features first, starting with charts and streaming (pulled forward from v0.5). Charts are built in code from tool results and only chosen by the fast model, mostly "none", never on the opener. *Why:* agent-judged visuals without any chance of a chart disagreeing with the reply. *Docs:* [03](design/03_agent.md), [08](design/08_api.md).
- **2026-11-28** — Configuration split in two ([config.py](../backend/app/config.py)): `Tuning` (prompt version, embedding and memory settings, timeouts, model profiles) lives in code only; `Settings` (secrets, URLs, `ENV`, `MODEL_PROFILE`) comes from env and is validated strictly: unknown env-file keys stop startup, secrets are `SecretStr`, errors never echo values, production needs real services set. `AGENT_MODEL`/`AGENT_FAST_MODEL` removed in favour of profiles. Evals get `--prompt`. *Why:* a stale `PROMPT_VERSION` in `.env.local` silently ran the old prompt. *Docs:* [10](design/10_infra.md), [models.md](models.md).
- **2026-11-28** — Presentation is code's job: markdown is stripped from replies, category codes become words, amounts are rounded to whole rupees before the model sees them. *Why:* even told "no markdown", the cheap model bolded nearly every number, and the app renders plain text. *Docs:* [03](design/03_agent.md).
- **2026-11-28** — Deterministic backstops around the extractor: when the user plainly states an amount, a date, a commitment ("I'm going to…", "remind me to…") or a completion ("I've transferred…") and the model misses it, code fills it in. Strong phrasings only; "I'll" is deliberately excluded. *Why:* small models dropped these intermittently, and each miss flipped an affordability answer or lost a commitment. *Docs:* [04](design/04_memory.md).
- **2026-11-28** — New tool `estimate_savings_room`. *Why:* "how much can I save this month" needs arithmetic, and without a tool the model either computed it (flagged) or quoted the bills total as savings (unflagged, and wrong). *Docs:* [05](design/05_tools.md).
n- **2026-11-28** — When the per-turn tool limit is hit, the reply is told to say plainly what it could not check, instead of 03_agent.md's canned "I got tangled up" message. *Why:* a canned message throws away the checks that did run; an honest partial answer is more useful and still honest. Exact repeat calls are dropped in code. *Docs:* [03](design/03_agent.md).

- **2026-11-27** — Two OpenAI model profiles, both using only models on the data-sharing free list: `cheap` (gpt-5.4-nano + gpt-5-nano, the default for development and tests) and `quality` (gpt-5.4 + gpt-5.4-mini, for evaluating the product). gpt-5.5 dropped as a default because it isn't free. *Why:* keep building cost near zero and spend the better models only on judging the product. Details, free list and prices: [models.md](models.md).
- **2026-11-26** — Goal extraction: the LLM proposes whole rupees and an ISO date resolved against a supplied "today"; code validates both (amount ₹1–₹10 crore, date not past and under 50 years out), converts to paise, and dedupes by description, so a repeated "create" updates the existing goal. Rejected fields are logged as `dropped_fields` on `goal_extracted`. *Why:* turning "by October" into a date is language understanding; checking it is code's job. *Docs:* [04](design/04_memory.md), [05](design/05_tools.md).
- **2026-11-26** — Decision-log events get a per-turn `sequence` (unique with `turn_id`) and are ordered by it, not by `created_at`. *Why:* timestamps tie on coarse clocks, which made event order random. *Docs:* [01](design/01_data_model.md), [07](design/07_observability.md).
- **2026-11-26** — Evals mark known gaps per check (`known_gaps: {G1: [check]}`), not per turn, and split `expect` (both models) from `expect_openai` (real model only). *Why:* a whole-turn marker would hide unrelated real failures, and the local model can't exercise judgment.
- **2026-11-26** — Product named **Vitta**. Internal `finance_ai` identifiers (DB, Qdrant collection, package names) kept so local data keeps working.

- **2026-11-26** — No time-boxing: the plan is an ordered list of steps with no dates or estimates. Agent quality (Phase A) comes before infrastructure (Phase B). *Why:* the core demo (Flows 2 and 4) has to be good before friends see it. *Docs:* [product.md](product.md).
- **2026-11-26** — Single conversation per user; the inspector is a drawer, not a separate page. *Why:* simpler, and better for a demo. *Docs:* [06](design/06_conversation.md), [09](design/09_frontend.md).
- **2026-11-26** — Goals are extracted inside `maybe_extract_memory`, per [05](design/05_tools.md#what-the-agent-does-not-get-as-tools). The original extraction prompt excluded goals, which was a bug, fixed in Step 2.
- **2026-11-26** — `LocalAgentModel` is kept as a deterministic stand-in for the model in development and CI. *Why:* evals and tests run without a key or any cost. Not in the design docs; add a note to [03](design/03_agent.md).

---

## 8. After v0 — v0.5

The real-data milestone, in order ([product.md § What v0.5 ships](product.md#what-v05-ships)).

0. **Before any real data: turn off OpenAI data sharing** for the Vitta project (Settings → Data controls → Sharing), or move real-data traffic to a separate project with sharing off. *Why:* v0 uses the free daily tokens offered for sharing data, and OpenAI uses shared traffic for training. That is fine for mock data, never for real bank statements.
1. **HDFC Excel spike → Phase A.** Parse one real statement locally, then map it to the canonical `Transaction` schema, add an upload endpoint, store it, and have the agent query it. The hard rule: never show a confidently wrong number.
2. **Categorization pipeline.** Turn on `TransactionCategoryCache`: normalize the description, look it up in the cache, fall back to the LLM, then write the result to the cache ([05](design/05_tools.md#transaction-categorization)). Normalize cache keys so personal UPI descriptions are never shared globally.
3. **Phase B.** Parsers for ICICI, SBI, Axis and Kotak, all mapping to the same schema. Agent code stays unchanged.
4. **Phase C.** PDF fallback for banks and cards that don't export Excel.
5. **Inline charts**, chosen by the agent rather than requested, plus **streaming** responses.
6. **Memory management for users.** "What do you remember about me?", plus deleting memories; consider right-to-be-forgotten.
7. **Conversation summaries** for long threads.
8. **A real eval suite.** Grow the Step 1 harness into a regression gate on every prompt change, and decide whether to move to Langfuse.

---

## 9. Open decisions (settle while building)

| Decision | Default | Decide at |
|---|---|---|
| Duplicate-similarity threshold | 0.85 cosine, configurable | Step 3, tune with evals |
| JWT library | `pyjwt[crypto]` | Step 8 |
| Auth0 Next.js SDK version | Whichever supports Next 16 and the App Router | Step 9 |
| Qdrant hosting | Qdrant Cloud free tier | Step 11 (self-host on Railway if Cloud is a problem) |
| Railway region | Closest to India that's available | Step 11 |
| How a persona is picked for new users | Random; the builder's account can be overridden | Step 8 |

---

## 10. Progress log

One line per finished step: what was done, and what's open.

- **2026-11-26** — Wrote the plan. Status snapshot taken. Next: Step 1.
- **2026-11-26** — Step 1 (local part) done: repo on GitHub, flaky test fixed, Qdrant pinned, frontend CI, eval harness with 6 scenarios. Local run: 22 PASS · 9 XFAIL (all G1/G2) · 0 FAIL, which matches the prediction. Open: confirm CI green, OpenAI baseline run. Next: Step 2.
- **2026-11-26** — CI confirmed green. Step 2 done: goals are created and updated from chat (validated and converted in code, never duplicated), `goal_extracted` is logged, and the same turn's reply sees the new goal. Local evals: 29 PASS · 2 XFAIL (G2) · 0 FAIL; 55 tests pass. Open: OpenAI baseline (blocked on an API key). Next: Step 3.
- **2026-11-27** — First OpenAI baseline (cheap profile, ~153K tokens, free pool). It first failed 30/31: the OpenAI path had never worked (G12, fixed). After the fix: 21 PASS · 8 FAIL · 2 XFAIL. Cross-session memory works for real (Thursday recalls the ₹30,000 house fund and reserves it). Failures: openers too long and missing a question, markdown bold everywhere, asks for salary it could see, misses the Europe goal, one tool choice and one intent wrong (mostly Step 6 prompt work). Worst finding: **G11, wrong rupee amounts**. Next: fix G11, then Step 3.
- **2026-11-28** — G11 fixed. Tool data is shown to the model with code-formatted rupees (`app/agent/grounding.py`), a money rule is in every reply prompt, and code checks each reply's amounts against the data (`ungrounded_amounts` in `response_synthesized`). Evals apply `amounts_grounded` to every turn by default. Cheap profile: 23 PASS · 6 FAIL · 2 XFAIL. No conversion errors left; the 2 amount flags are bill sums the model added itself (correct, but unverifiable). Other fails are opener length and the missing question (Step 6). Next: Step 3.
- **2026-11-28** — Step 3 done: memories are superseded when the user changes their mind, finished commitments are archived, and duplicates are caught by meaning, but never across different amounts. Local evals: 36/36 PASS; 90 tests pass. Tracing flow 4 on the real cheap model found two honesty bugs: (1) the model sometimes dropped the goal's amount or date, so an ₹80,000 purchase came out "comfortable" instead of "tight"; code now fills a plainly stated amount or date the model left out; (2) the planner sometimes invented a `purchase_date` (copying the goal's date), which also flipped the verdict; the tool argument and planner prompt now forbid unstated optional values. After both fixes: 3/3 traces "tight", with ₹30,000 reserved. Also seen: one OpenAI call hung for minutes (default client timeout is 10 min with 2 retries), which is real-world evidence for Step 5's timeouts. Next: Step 4.
- **2026-11-28** — Step 4 done: the planner sees the results of its first round and can plan a second (max 2 rounds, 8 calls; exact repeats dropped; limit logged and passed to the reply), and `search_memories` is a tool. 96 tests pass; local evals 36/36. Cheap profile: 28 PASS · 8 FAIL; Priya Thursday passes (purchase checked, Monday commitment recalled). Costs: a full run went from ~159K to ~297K tokens (the second planning round). Fine on cheap (2.5M/day free), but a full **quality** run may slightly exceed the 250K/day free big-model allowance. New flake: an identical repeated plan was marked "supersede" instead of "duplicate". Next: fix that, then give tools totals (the recurring ₹53,149 bill sum), then Step 5.
- **2026-11-28** — Follow-ups to Step 4: a reworded repeat of the same plan (same meaning, amounts and dates) is now a duplicate, not a supersede, and a different date still supersedes. The agent-facing `get_upcoming_bills` returns the bills plus a code-computed `total_paise`. Cheap profile on Priya + affordability + openers: no amount flags left (was ₹53,149, ₹26,900, ₹82,000). Still open for Step 6: opener length and ending with a question, naming a relevant goal (Europe trip). Cheap-model gaps: sometimes malformed tool arguments (caught and logged), sometimes no memory extracted at all. Next: Step 5.
- **2026-11-28** — Step 5 done. OpenAI calls time out after 30s with one retry; outages return an honest 503, a turn over 60s returns 504, and both mark the turn failed. Every "today" is the India date (fixed UTC+05:30). Commitments get `due_on` (parsed in code: "tomorrow", "in 3 days", "on the 25th"…), and commitments due within ±7 days are always in context with `days_until_due` computed in code. Found and fixed on the way: failed turns crashed the eval harness (`MissingGreenlet` after rollback; the service had the same latent pattern), and the cheap model sometimes missed "I've transferred…" (code backstop added). 121 tests pass; local evals 36/36. Cheap profile: 26 PASS · 10 FAIL, no turn timeouts, every remaining fail is prompt or cheap-model quality (Step 6). Next: Step 6.
- **2026-11-28** — Step 6 done (prompt v0.2). Two traps found on the way: the cheap model ignores most presentation rules (fixed in code), and `PROMPT_VERSION=v0.1` in `backend/.env.local` silently overrode the new default, so the first two "v0.2" quality runs actually ran v0.1 (eval output now names the prompt version). With v0.2 really loaded: quality profile 34/36 on the full suite, both failures then fixed and re-verified (Priya 7/7: savings room computed by the new tool, Thursday recalls the house fund unprompted, MacBook "doable, but tight… ₹4,051 left"). All 5 openers: two specific observations, at least one pattern, an open question. Cheap profile 32/36 (was 7/36), remaining fails are small-model memory flakes. Tokens: ~6–10K per turn on quality, ~190–200K per full quality run, so more than one full quality run a day exceeds the 250K free big-model tokens. 142 tests pass. **To do (user): delete `PROMPT_VERSION=` from `backend/.env.local`.** (Done.) Next: Step 7.
- **2026-11-28** — Config split into code `Tuning` and env `Settings` (see decisions). The new strict check found `EMBEDDING_MODEL`, `EMBEDDING_DIMENSIONS`, `MEMORY_COLLECTION` and `MEMORY_TOP_K` still in `.env.local`; tests no longer read that file. 152 tests, local evals 36/36. Next: Step 7.
- **2026-11-28** — Step 7 done: `GET /v1/decision-logs?conversation_id=` (newest first, plus status, cold start and warnings per turn) and an inspector turn list. Clicking a turn shows its timeline, and a new message jumps to its own turn. Next: the Phase A exit check (a full quality eval run once the free tokens reset, and a hand-run Priya demo), then Step 8.
- **2026-11-28** — Phase A exit check, evals: full quality run **36/36** (gpt-5.4 + gpt-5.4-mini, prompt v0.2, 207K tokens). Not caught by checks, worth a prompt pass later: (1) asked for a reminder, the reply says "I can't set a reminder from here" although the commitment is stored and resurfaces near its due date; it should say so; (2) a reply put "₹53,232 of room this month" next to "₹53,149 of bills over the next 30 days" without saying the room already accounts for this month's bills. Remaining for the exit check: the hand-run Priya demo in the app.
- **2026-11-28** — Prompt v0.3 fixes both: reminders get "noted, I'll bring it up when you're back around then" (no promise of notifications), and bills are split into this month vs later in code so the figures agree. ISO dates in replies are now rewritten in code ("25 Dec"). New eval checks guard both. Priya on quality: 7/7 (48K tokens); on cheap 6/7 (nano still sometimes subtracts amounts itself). 153 tests. Next: the hand-run demo, then Step 8.
- **2026-11-28** — Step 8 done in code: Auth0 RS256 verification with an async JWKS cache, `POST /v1/auth/sync` (creates the account, seeds a persona chosen by hashing `sub`, email from `/userinfo`), `GET /v1/me`, `users.is_dev` (migration `d4e8f1a2b3c5`) from `DEV_EMAILS`, and the inspector endpoints gated to developers in production. 16 new tests with locally signed tokens: valid, expired, wrong audience or issuer, unknown or forged key, HS256, unsynced user, missing token, dev gate, email conflict. 168 tests. Still open: create the Auth0 tenant (user). Next: Step 9.
- **2026-11-28** — Auth0 parked (tenant and Step 9 later). Built **inline charts** and **streaming replies**. On cheap evals the charts are right on every turn: a chart for "where did my money go", the savings question and the MacBook; none for one-figure questions, reminders or the opener. Over real HTTP, status updates arrive every few seconds, text starts at ~12–16s, and the chart arrives with `done`, ~2s after the text starts. 180 tests.
- **2026-11-29** — Step C1 done. Processed data model: account institution, mask and limit; transaction channel, counterparty and reference; `transaction_sources` (notification, SMS and statement text in real bank formats); `card_statements` with real cycles, payments and interest (migration `e1f2a3b4c5d6`). Card bill payments are excluded from spending. The five people were rebuilt around their stories (B carries a card balance; D is a recent earner). Cheap-profile openers 5/5, and B's opener now leads with the card-interest leak. 200 tests. Noted: the cheap model sometimes says field names ("weekend multiplier 3.4"). Next: C2, the daily glance.
- **2026-11-29** — Step C2 done. `GET /v1/glance` (no model call) and a phone-first home screen: safe to spend (20% default savings set-aside, capped at the normal daily pace so a month-end surplus reads as "left over"), one insight by priority, dues in the next 7 days including card minimums, the month by bucket against a typical month, and goals. Tapping a card opens the chat and sends its question. Fixed a dev-mode bug that created two conversations on load. Checked in headless Chrome at phone and desktop widths, and the tap-to-chat flow against the real (cheap) model. Next: C3, budgets.
- **2026-11-30** — Step C3 done.
  - **Budgets:** flexible spending only, in six envelopes (migration `f2a3b4c5d6e7`).
  - **Proposal:** built in code from each envelope's median month, checked against income − fixed costs − a 20% savings set-aside. Trims are capped at 20% and are explained in the budget's notes.
  - **Changes:** made by talking (`set_budget`); the first change saves the whole budget.
  - **Status and warnings:** watch and over, computed on pace, which projects only day-to-day spending.
  - **Agent and app:** a `budget` intent, a budget chart and prompt v0.4. The glance's budget card shows the suggestion, uncoloured, until a budget is saved; after that, warnings become the insight.
  - **Fixes along the way:**
    - Rounding down produced warnings everywhere; it now rounds to the nearest ₹500.
    - One-off purchases set the budget; the mean was replaced by the median.
    - Subscriptions were projected as overspending.
  - **Budget scenario (D):** cheap profile 3/3, quality profile 3/3 (*"Done — food is now ₹8,000 a month, and your total flexible budget is ₹21,000…"*).
  - **Totals:** 229 tests, local evals 39/39.
  - **Next:** C4, savings planning.
- **2026-11-30** — Step C4 done.
  - **Savings target:** a monthly amount the user sets by talking (`set_savings_target`; `users.savings_target_paise`, migration `a3b4c5d6e7f8`). Until then, a suggested 20% of usual income. Safe-to-spend, budgets and the plan share one source.
  - **Goal progress from transfers:** progress counts transfers into savings, made since the goal was set, whose text names the goal. Each goal gets a needed-per-month figure, a recent pace and an on-track or behind status.
  - **Sample data:** E now has a seeded Europe trip goal with ₹25,000 a month going into an RD.
  - **Agent and app:** `get_savings_plan`, a goals chart, and goal progress on the glance.
  - **Fixes along the way:**
    - Saving above the target was being counted as spendable; it isn't any more.
    - The recent pace included this month's transfer.
    - "lakh" was being matched as a goal name.
    - Status codes ("on_track") reached replies; they're now words.
  - **Results:** cheap profile 4/4 and quality profile 1/1 on the savings scenarios. 236 tests, local evals 43/43.
  - **Next:** C5, where to direct savings.
- **2026-12-06** — Step C5 done.
  - **Priority ladder in code** (`get_savings_priorities`): starter buffer, card debt, emergency fund (6 months with freelance income), health and term cover (a `check` when it can't be seen), investing, then goals.
  - **Agent and app:** a next-step card on the glance, and prompt v0.5, which uses categories only and never product names.
  - **Next steps by person:**
    - A: check health cover;
    - B: clear the card (₹1.2 lakh carried);
    - C: a 6-month emergency fund;
    - D: a 3-month emergency fund (about ₹49K to go);
    - E: nothing to do.
  - **Fixes along the way:**
    - Freelance income was being looked for in spending data.
    - A strict one-month starter buffer put B's card behind a ₹5,000 gap; the buffer is now capped at ₹30,000.
  - **Results:** quality profile 2/2 (*"First, build your emergency fund… keep it somewhere easy to reach like a savings account or liquid fund"*). 243 tests, local evals 45/45.
  - **Next:** C6, the daily summary.
- **2026-12-06** — Step C6 done.
  - **What it is:** an end-of-day note at the top of the glance: today's after 6pm, yesterday's in the morning.
  - **How it's made:** facts computed in code, worded by the main reply model and grounding-checked. If the check fails, a template is used.
  - **Storage:** stored per day and rewritten only when the facts change.
  - **Fixes from real runs:**
    - The small model wrote in the first person and in filler ("here's to…"), and echoed the prompt; switched to the main model, rewrote the instructions and added an example.
    - Bills mixed into the comparison made it read as contradictory; regular payments are now listed separately.
    - On quiet days the usual-day figure was read as the amount spent, which grounding can't catch; quiet days now use the template.
  - **Totals:** 247 tests, local evals 45/45.
  - **Next:** C7, the phone-ready web app.
- **2026-12-06** — Step C7 done, and with it **Phase C**.
  - **Installable web app:** a manifest, icons including a maskable one, theme colour, a safe-area aware viewport, and 44px tap targets.
  - **No offline mode,** so stale money figures are never shown.
  - **Checked at phone width** in headless Chrome: the glance, and a chat turn with its chart.
  - **Chart labels** are now capitalised.
  - **Phase C delivered:**
    - the processed data model and sample people;
    - the daily glance;
    - budgets;
    - savings planning with goal progress;
    - where to direct savings;
    - the daily summary;
    - the installable web app.
  - **Totals:** 247 tests, local evals 45/45.
  - **Next:** to be decided with the user; options are Phase B (sign-in, deploy, friendly users), the data pipeline (§8), or FIRE.
- **2026-12-07** — Direction set with the user: Phase D, the whole financial picture, with
  layered data. Product doc and plan updated. Next: D1, the foundation.
- **2026-12-07** — Step D1 done.
  - **Data model:** households and members, holdings with monthly values, loans with terms,
    insurance policies, facts the user told us, and metric snapshots.
  - **Sample data:** twelve months, with different coverage per person.
  - **Consistent sample data:** every rupee goes somewhere, and no account dips below ₹5,000.
    The generator enforces this and a test checks it.
  - **Metrics layer:** the coverage map, a profile with a basis on every metric, history,
    assessments, `GET /v1/profile`, and the profile in the agent's context.
  - **Prompt v0.6:** honesty about gaps.
  - **What changed in the advice:**
    - A's health cover is employer-only.
    - E's term cover is about 6.7× income with three dependents, and E's mother is on no
      health policy.
    - B's and C's unknowns are said plainly.
  - **Evals:** four honesty scenarios pass on the cheap model (6/6); quality model: *"A more
    comfortable level is usually around 10 years or more when others rely on your income…"*
  - **Fixes along the way:**
    - The sample people's money didn't add up, so their pasts had negative balances.
    - Metric amounts reached the model as raw paise.
    - The current month's savings rate was misleading.
    - A test flake from in-memory SQLite connections.
  - **Totals:** 268 tests, local evals 51/51.
  - **Next:** D2, the app shell and Home dashboard.
- **2026-12-07** — Step D2 done.
  - **Backend:** `GET /v1/dashboard` gives every widget's data. It's computed from the glance,
    the profile and the savings plan, so the dashboard and the chat agree.
  - **Shell:**
    - A sidebar on a computer and a tab bar on a phone.
    - Ask Vitta from any widget: a chat drawer on a computer, the chat page on a phone.
    - Placeholder pages for Analysis, Transactions and Plan.
  - **Home:**
    - Safe to spend, this week's bars, the month's pace line and budget by category.
    - Money tiles, coming up, biggest spends and recent transactions.
    - Savings and goals, protection, and what Vitta can see.
    - Each widget has an empty state from the coverage map.
  - **Fixes along the way:**
    - A card paid at least the minimum showed as "overdue" after its due date. It is now
      treated as a carried balance.
    - "Spent today" counted EMIs that safe-to-spend already sets aside.
    - The old glance home, landing page and their styles are removed.
  - **Checked:** at computer and phone width for B (thin data, card debt) and E (whole
    picture). 276 tests.
  - **Next:** D3, the Transactions page.
- **2026-12-07** — Step D3 done.
  - **API:** list by month or search across months, the original sources, add (cash by default),
    edit, a merchant category rule, exclude, and delete for manual entries.
  - **One rule for excluded transactions:** an ORM hook hides them from every query, so no
    figure anywhere can forget the filter. Balance history still counts them, because the
    money did move.
  - **Manual entries** change spending, never balances. Balances come from the bank.
  - **Card bill payments** are listed but not counted as money in or out. Counting them would
    count the same money twice: out of the bank and into the card.
  - **Edits** clear stored monthly snapshots from their month on.
  - **Page:** a month stepper, search, filters and totals. A row opens to show the bank's
    original text, with edit, exclude or delete, and "Ask Vitta about this".
  - **Checked:** in a real browser over the DevTools protocol, at computer and phone width.
    Opened and edited a row, searched, used the add form, and confirmed the D2 chat drawer
    sends its question. Excluding an ₹801 Zomato order lowered the dashboard's month spending
    by exactly ₹801.39.
  - **Fixes along the way:**
    - The turn-failure API test was flaky. Since the profile joined each turn's context, its
      0.3s limit could fire mid-query, which loses the in-memory test database.
    - `create_with_opener` now returns the conversation id read before the opener runs.
  - **Open for the parsing phase:** if an ATM withdrawal counts as spending and the cash
    spends are also logged, the same money counts twice. When real statements arrive,
    withdrawals should become a move into Cash.
  - **Totals:** 290 tests, local evals 51/51.
  - **Next:** D4, the Analysis page.
- **2026-12-10** — Step D4 done.
  - **`GET /analysis`:** every view for 3, 6 or 12 months, computed in code.
    - Totals, savings rate and net worth come from the profile's history, so they match Home
      and chat.
    - Everything else comes from one read of the period's transactions.
  - **The page opens on the month-end review:** the last complete month against the six
    before it, in facts and plain sentences built from them in code, with no model.
  - **Then the trends:** money in and out, share kept, categories by month, merchants, what
    changed, weekdays, fixed and everyday, net worth, a spending calendar, regular payments,
    card statements and goals.
  - **Honesty rules on this page:**
    - The month in progress is hatched and says "so far".
    - Unknown breaks a line instead of reading as zero.
    - Overspending is said as an amount, not as "−2% kept".
    - "Usual" is only a yardstick once there is a habit to compare with.
  - **Fixes along the way:** labels lost their acronyms ("Loan emi"). One shared title helper
    fixes them here, on the Transactions page and in the glance.
  - **Checked:** in a real browser, at computer and phone width, for E (the whole picture). I
    also read the numbers for all five sample people: A steady, B overspending with part-paid
    cards, C saving more than usual, D early in their career, E's holiday month.
  - **Totals:** 301 tests.
  - **Next:** D5, the Plan page.
- **2026-12-10** — Step D5 done.
  - **`/v1/plan`:** reads the budget, savings target, goals, priority ladder and protection.
  - **Edits use chat's own functions** (`set_budget`, `set_savings_target`, the goal
    repository), so the page and chat change the same things the same way. Each save returns
    the whole plan.
  - **Page:** the ladder; the target with progress; the budget table with the room for
    everyday spending; goals (add, edit, reached, set aside, bring back); policies and who
    they cover.
  - **Checked in a real browser:** set A's food budget to ₹8,000, a ₹60,000 target and a
    "New bike" goal. Home then showed all three.
  - **Fixed along the way:** a goal with an amount but no date was marked "behind", and the
    ladder repeated it. It now says "no date set" and isn't judged either way.
  - **Totals:** 313 tests, local evals 51/51.
  - **Next:** D6, investments and net worth.
- **2026-12-10** — Step D6 done.
  - **Where it lives:** a new **Wealth** page, the sixth in the navigation, chosen by the user
    over adding sections to Analysis or Plan. Protection, debt and family join it next.
  - **`GET /v1/wealth`:** holdings with cost, gain, a year of values and their goal; the mix in
    plain buckets; monthly SIPs; net worth by part.
  - **Net-worth history now carries its parts each month,** so the page can show what's owned
    and owed over the year.
  - **Two chat tools:**
    - `get_investments`.
    - `prepay_or_invest`, which costs the loan on its own schedule and compares like for
      like. It checks the card and the emergency fund first and leads with a bottom line
      computed in code.
  - **Real-model check (cheap profile):** before the bottom line, the model inverted D's
    verdict ("prepay first" when the data said "cushion first") and showed the mix as raw
    ratios. After it, all four answers were right: B card first, D cushion first, E's mix in
    percent, B's unknown investments said plainly.
  - **Checked in a real browser:** E (everything) and B (investments unknown, card and loan
    debt), at computer and phone width.
  - **Totals:** 329 tests, local evals 55/55.
  - **Watch:** the test suite now takes about 4 minutes. Many tests each seed a year of data;
    sharing seeded data across tests would cut that.
  - **Next:** D7, protection.
- **2026-12-11** — Step D7 done.
  - **`GET /v1/protection`** and the `get_protection` chat tool:
    - life cover against need (about 10× income plus loans, when anyone depends on the income);
    - health cover per person (own, shared floater, employer-only, none, or unknown);
    - each policy's cost per lakh of cover, with mixed policies flagged against the person's
      own term cost;
    - gaps most important first, renewals and nominees.
  - **Page:** a protection section on the Wealth page, linked from the Plan page.
  - **What it says for each sample person:**
    - **E:** Lata (64) has no health cover; life cover is ₹1 crore short of the guide; the
      endowment costs ₹9,600 per lakh of cover against ₹300 for her term policy; the
      endowment has no nominee.
    - **A and D:** health cover is employer-only.
    - **C:** said they have no health insurance.
    - **B:** policies are not known.
  - **Fixed along the way:** B was first reported as "no health cover" when the truth is
    "not known"; C's gap appeared twice.
  - **Real-model check (cheap profile):** right on all three questions. The life-cover eval
    now also accepts the answer's new wording, which compares cover with a rupee guide
    rather than "10 times income".
  - **Phone layout:** every page measured at 400px wide.
  - **Disk:** the temp drive was full. The browser-check script had left 37 temporary
    Chrome profiles (611 MB); they're deleted and the script now cleans up after itself.
  - **Totals:** 335 tests, local evals 57/57.
  - **Next:** D8, debt details.
