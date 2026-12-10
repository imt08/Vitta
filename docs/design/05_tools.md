# 05 — Tools

*Last updated: 2026-05-24*

The fixed set of functions the agent can call. Each tool has a clear contract; the agent picks from them but doesn't author them.

## Purpose

- Give the agent typed, deterministic access to user data so it never has to "guess" a balance or amount.
- Encapsulate computation (aggregations, pattern detection) outside the LLM so the same query produces the same answer every time.
- Let categorization happen once per transaction and be reused, not re-derived every turn.

## Interface

Each tool is a Python async function with:
- **Strict typed inputs** (Pydantic model)
- **Strict typed outputs** (Pydantic model)
- **No side effects on financial data** — all tools are read-only in v0. (Categorization is the one exception, and only writes derived fields.)
- **Scoped to a `user_id`** — passed explicitly, not pulled from context. No way for a tool to accidentally cross users.

The agent's `plan_tools` node receives the tool schemas (auto-generated from the Pydantic models) and emits OpenAI tool-call JSON. `execute_tools` dispatches by name.

---

## V0 toolset

Eight tools. Ordered by frequency of expected use.

### `get_balance(user_id) → BalanceReport`

Returns current balance across all the user's accounts, plus totals.

```
BalanceReport:
  accounts: list[{account_id, name, kind, current_balance_paise}]
  total_savings_paise: int
  total_credit_card_outstanding_paise: int
  net_position_paise: int  # savings − credit card outstanding
```

**Used by:** Flow 2 (affordability), Flow 0 (opener context).

### `get_transactions(user_id, filters) → list[TransactionView]`

The workhorse. Returns transactions matching filters. Used for most "where did my money go" follow-ups.

```
filters:
  date_from: date (default: 90 days ago)
  date_to: date (default: today)
  category: str | None
  merchant: str | None
  account_id: UUID | None
  min_amount_paise: int | None
  max_amount_paise: int | None
  limit: int (default 50, max 500)
  order: "asc" | "desc" (default "desc")
```

**Used by:** Flow 3 (review), Flow 2 (committed outflows check).

### `get_upcoming_bills(user_id, horizon_days=30) → list[BillView]`

Returns recurring outflows expected in the next N days.

```
BillView:
  bill_id: UUID
  name: str
  amount_paise: int
  next_expected_at: date
  frequency: str
```

**Used by:** Flow 2 (affordability — what's already committed before considering a new purchase).

### `get_goals(user_id, status="active") → list[GoalView]`

Returns user's goals. Critical for the "grounded in goals" leg of substance.

```
GoalView:
  goal_id: UUID
  description: str
  target_amount_paise: int | None
  target_date: date | None
  progress_amount_paise: int | None
  status: str
```

**Used by:** every turn that involves an affordability or planning question. Loaded by `retrieve_context` for most turns.

### `analyze_spending(user_id, window) → SpendingAnalysis`

The Flow 0 / Flow 3 workhorse. Returns structured aggregations + detected patterns.

```
window: "last_month" | "last_3_months" | "last_6_months" | "this_month_so_far"

SpendingAnalysis:
  total_spend_paise: int
  by_category: list[{category, amount_paise, share_pct, mom_change_pct}]
  by_merchant_top_10: list[{merchant, count, amount_paise, mom_change_pct}]
  recurring_charges: list[{merchant, monthly_amount_paise, last_charged_at, dormant_days}]
  patterns_detected: list[Pattern]
```

`last_month` means the previous completed calendar month. `last_3_months` and `last_6_months` include the current month-to-date plus the preceding two or five calendar months respectively; this matches the six-month seed horizon and avoids silently dropping the freshest transactions.

`Pattern` is structured — not free text — so the agent can decide which patterns to surface:

```
Pattern (one of):
  - WeekdayVsWeekendSpike { category, weekend_multiplier, sample_size }
  - DormantSubscription { merchant, amount_paise, last_used_days_ago }
  - CategoryMoMSpike { category, prev_amount, curr_amount, pct_change }
  - SmallRecurringDrainTotal { count, monthly_total_paise, examples: [...] }
  - LargeOneTimeSpend { amount_paise, occurred_at, merchant, category }
  - NewMerchantHighSpend { merchant, total_paise, first_seen_at }
```

The patterns list is *small* (typically 2–6 detected per user). The agent picks which to surface — usually 1–2 in any given response per progressive disclosure.

**Pattern detection is deterministic, not LLM-driven.** Implemented as plain Python rules over transaction aggregates. This is important: patterns must be reproducible, defensible, and cheap. LLMs are not used to *find* patterns; they're used to *talk about* them.

**Used by:** Flow 0 (opener), Flow 3 (review).

### `compare_periods(user_id, period_a, period_b) → PeriodComparison`

Compare spending between two windows. For depth-on-pull questions like *"is this month different from last month?"*.

```
PeriodComparison:
  period_a: SpendingAnalysis  # see analyze_spending
  period_b: SpendingAnalysis
  diff_by_category: list[{category, amount_diff_paise, pct_change}]
  notable_changes: list[str]  # human-readable highlights
```

**Used by:** Flow 3 follow-ups.

### `estimate_savings_room(user_id) → SavingsRoom` *(added in Step 6)*

"How much can I realistically save this month?" Everything computed in code for the current India month: income credited so far (salary, freelance), minus spending so far, bills still due between tomorrow and month end, and expected everyday (non-recurring) spending for the remaining days from the last three months' daily average. That gives `room_before_goals`; minus this month's goal contributions gives `room_after_goals`. `notes` flags no income yet, or a negative room.

**Why it exists:** without it the model either did this arithmetic itself or quoted a nearby figure (the bills total) as the savings amount.

**Also (Step 4 follow-up):** the agent-facing `get_upcoming_bills` returns `UpcomingBillsReport` (the bills plus a code-computed `total_paise`). Since prompt v0.3 the total is also split at the end of the India month into `due_this_month_paise` and `due_after_this_month_paise`, because the savings room already counts this month's bills and a 30-day total beside it read as a contradiction.

### The metrics layer and `get_financial_profile` *(Phase D, Step D1)*

Code: [app/metrics/](../../backend/app/metrics/).

- **Coverage** ([coverage.py](../../backend/app/metrics/coverage.py)) covers each data layer: told,
  bank, cards, loans, investments, insurance and household.
  - **Status:** one of
    - `present`;
    - `partial`, when something is only half-seen, like SIPs without a holdings statement or
      premiums without policies;
    - `told`, from what the user said;
    - `none`, when a full bank history shows no EMIs;
    - `missing`.
  - **Also:** sources, freshness (stale after 45 days), and the one action that would complete the
    layer.
- **Profile** ([profile.py](../../backend/app/metrics/profile.py)):
  - **Metrics:** every metric has a value or `None`, its basis (`data`, `user_stated`,
    `estimated`, `unknown`), what it covers and what's missing.
  - **Unknown is never zero.** Net worth is computed from what's known and lists what it
    leaves out.
  - **History:** twelve months of income, spending, investing, savings rate and net worth,
    with the current month marked partial.
  - **How past values are worked out:** bank balances are worked back from transactions,
    card balances likewise, loans come from their amortisation schedules, and holdings from
    their month-end values. Completed months are stored as `metric_snapshots`.
- **Assessments** ([assessments.py](../../backend/app/metrics/assessments.py)): code-computed
  verdicts on protection and investing.
  - **Protection:** own health cover beyond the employer's, term cover of about 10× yearly
    income when anyone depends on the income, and every dependent on a health policy.
  - **Where they're used:** the priority ladder and the agent's profile tool both use them, so
    a verdict is the same everywhere.
- **Agent:**
  - Every turn's context includes a compact profile: headline metrics with their basis, plus
    what each layer covers and how to complete it.
  - `get_financial_profile` returns the full profile with its assessments.
  - Prompt v0.6 says to name unknowns and what would show them, to label what the user told
    us, and to say what a total leaves out.
- **Presentation:** a metric shaped `{"unit": "paise", "value": n}` is formatted and grounded
  like any `*_paise` field.

### `get_protection()` *(Phase D, Step D7)*

Returns the `GET /protection` view for chat: life cover against need, health cover person by person, each policy's cost per lakh of cover, gaps, renewals and nominees. Insurance questions are routed to it, both in the planner hint and by local keywords. It never names an insurer or a product to buy.

### `get_investments()` and `prepay_or_invest(amount_rupees?, loan?)` *(Phase D, Step D6)*

Code: [decisions.py](../../backend/app/tools/decisions.py).

- **`get_investments`:** holdings, gain, the mix and equity share as whole percentages,
  monthly flows, linked goals, and the coverage status. For a missing layer it also says how
  to complete it.
- **`prepay_or_invest`:** weighs prepaying a loan against investing the same money.
  - **Which loan:** the one named, or the highest-rate one.
  - **How much:** the amount asked, otherwise a month of the savings target, capped at the
    balance.
  - **The prepay side** uses the loan's own schedule (same EMI, shorter loan): interest saved,
    months saved, and `worth_at_horizon` (the money back plus the interest not paid). That
    last figure is what to compare with the invest side, not interest saved alone.
  - **The invest side** is a deposit at about 7% over the same term, and broad equity at about
    8-12% only when the term is five years or more. These are stated assumptions, before tax.
  - **Checks first:** a carried card balance gives `card_first`; an unfinished starter buffer
    or emergency fund gives `emergency_first`.
  - **Verdicts otherwise:** `no_interest` for a 0% loan, `prepay` at 10% or more, `invest`
    below 7.5% over five years or more, `either` between. `no_loan` and `unknown` come from
    the coverage map.
  - **`bottom_line`:** one sentence computed in code that the answer leads with. Before it
    existed, the cheap model inverted D's "cushion first" into "prepay first".

### `get_savings_priorities() → SavingsPriorities` *(Phase C, Step C5)*

Code: [priorities.py](../../backend/app/tools/priorities.py).

**Where savings should go first: an ordered checklist, computed in code.**

1. **Starter buffer:** one month of essentials, or ₹30,000, whichever is smaller.
2. **No credit card balance carried:** interest is about 45% a year.
3. **Emergency fund:** 3 months of essentials, or 6 with freelance income.
4. **Health and term cover:** read from premiums in the data. When a premium is missing, the step is `check`, a question to ask, because employer health cover is invisible in the data.
5. **Long-term investing:** SIPs and savings at 10% of income or more.
6. **Goals:** on track.

Essentials means usual fixed costs plus groceries and transport, using the median month. The first unmet step is `now`; if nothing is unmet, the first `check` is next.

The agent names kinds of places (a savings account or liquid fund, a SIP into a broad index fund), never a specific fund, stock or policy. That would be SEBI-regulated advice; prompt v0.5 says so explicitly. The glance shows the next step as its own card.

### `get_savings_plan() → SavingsPlan` and `set_savings_target(amount_rupees)` *(Phase C, Step C4)*

Code: [savings.py](../../backend/app/tools/savings.py).

- **What counts as saving:** SIPs and transfers into savings (category `savings_transfer`, e.g. RD instalments).
- **Monthly target:** the user's own, stored as `users.savings_target_paise`. Until they set one, Vitta suggests 20% of usual income. Safe-to-spend, budgets and this tool all use the same `monthly_target()`. Saving more than the target is never treated as spendable.
- **Goal progress:**
  - What the user said they already had when the goal was set (`progress_amount_paise`), plus transfers into savings *since the goal was set* whose text names it.
  - Matching is by word: an IMPS remark "EUROPE TRIP" matches a goal called "Europe trip".
  - Words like "fund", "save" and amounts like "lakh" don't count as names.
  - This is deliberately simple; the pipeline can replace it.
- **Per goal:** saved, remaining, months left, needed per month, the recent pace (last three complete months) and a status: `on_track`, `behind`, `done` or `no_target`.
- **Affordability and savings room** now set money aside for goals using this progress, so goal transfers count.
- **Chart:** each goal's savings against its target.
- **Glance:** goals show progress and on-track status.

### `get_budget() → BudgetReport` and `set_budget(changes) → BudgetReport` *(Phase C, Step C3)*

Code: [budget.py](../../backend/app/tools/budget.py).

**What gets a budget:** only flexible spending, in six envelopes: food (delivery and eating out), groceries, shopping, transport, fun and subscriptions, and other (friends and gifts). Rent, EMIs and insurance are fixed costs, and SIPs are savings; the report shows them as context, not as budget lines.

**The proposal** (until the user saves one):
- **Starting point:** each envelope's *median* month of the last three, rounded to ₹500. The median keeps a phone or a holiday from becoming the budget.
- **Fit check:** the total is compared with income − fixed costs − a savings set-aside (20% of income, or SIPs if more, until C4).
- **Trimming:** if it doesn't fit, food, shopping, fun and other are trimmed by at most 20%, and groceries and transport by at most 5%.
- **Honesty:** if it still doesn't fit, `notes` says so instead of pretending.

**Status per line:**
- **`over`:** past the budget.
- **`watch`:** on pace to pass it by more than 10%. The pace projects only day-to-day spending; recurring charges that have already landed are counted once.

**Warnings:**
- Raised for `watch` lines.
- Raised for material overages only: at least ₹200 and more than 5%.

**`set_budget`:**
- **First call:** saves the whole proposal with the requested changes. Changed lines become `source="user"`; the rest stay `"proposed"`.
- **No changes:** accepts the proposal as it is.
- **Storage:** amounts are in rupees, stored as `budget_lines` (one per user and envelope).

**Agent and app:**
- **Intent:** a new `budget` intent.
- **Chart:** a budget-versus-spent chart.
- **Prompt:** v0.4 adds how to talk about budgets.
- **Glance:**
  - Shows the budget, or the suggestion until one is saved. Suggestions aren't coloured as over or under.
  - Once a budget is saved, its warnings become the insight, after card interest.

### `simulate_purchase(user_id, amount_paise, date=today) → AffordabilityCheck`

The Flow 2 workhorse. Combines balance, upcoming bills, and goals into a single check.

```
AffordabilityCheck:
  current_balance_paise: int
  committed_outflows_paise: int     # bills due in next 30 days
  goal_buffer_needed_paise: int     # if active savings goal exists, what's "reserved"
  headroom_after_purchase_paise: int
  verdict: "comfortable" | "tight" | "risky" | "blocked"
  reasoning_blocks: list[str]  # structured human-readable bits the agent can paraphrase
```

The `verdict` is **rule-based**, not LLM-judged. Thresholds:
- `comfortable`: headroom ≥ 30% of monthly spend after purchase
- `tight`: headroom positive but < 30%
- `risky`: headroom negative but small (< committed outflows × 0.2)
- `blocked`: purchase exceeds available balance entirely

The agent's response *paraphrases warmly*; it doesn't restate the verdict word-for-word.

**Used by:** Flow 2.

### `search_memories(user_id, query, k=5) → list[MemoryView]`

Wraps the memory retrieval interface from [04_memory.md](04_memory.md) as a tool the agent can explicitly call when it suspects something relevant might be in memory.

```
MemoryView:
  memory_id: UUID
  kind: str
  content: str
  similarity: float
  created_at: datetime
```

**Used by:** any turn where the agent suspects memory is relevant. Often called preemptively by `retrieve_context` (without going through `plan_tools` → `execute_tools`).

---

## Transaction categorization

Categorization isn't a *tool* — it's a **pipeline** that populates `Transaction.category` etc. Tools read those fields; they don't trigger categorization on each call.

### When categorization runs

1. **At seed time:** newly seeded mock transactions get categorized immediately as part of the seeding job. (For v0, with deterministic seeded data, we may pre-categorize the merchant catalog and skip LLM calls entirely for known merchants — see "cache" below.)
2. **At upload time (v0.5+):** when a user uploads a statement, the parser produces uncategorized transactions, then a background job categorizes them.
3. **On read (fallback):** if a tool encounters a transaction with `category = NULL`, it can lazily trigger categorization for that one transaction (rare; should not happen in v0).

### How categorization works

1. **Cache check:** look up `description_raw` → `(description_clean, category, merchant)` in a Postgres cache table keyed by a normalized version of the raw string. Cache hit = no LLM call.
2. **LLM call (heavy model):** if not cached, send the raw string + a list of allowed categories and ask for `(description_clean, category, merchant, confidence)`. JSON output, strict schema.
3. **Write cache + update transaction.** Cache key is `normalize(description_raw)` — same string maps to same answer every time.

### Cache table

```
TransactionCategoryCache:
  normalized_description: text, PK
  description_clean: text
  category: text
  merchant: text
  confidence: float
  source: enum (`llm`, `manual_override`, `catalog`)
  created_at: timestamp
  updated_at: timestamp
```

The cache is **global, not per-user.** "Swiggy" means "Swiggy" for everyone. This is what makes categorization cheap: after the first few seedings, most transactions hit the cache.

### Category taxonomy (v0)

A fixed list. Adding categories later is a migration but should be rare.

```
food_delivery / dining_out / groceries / transport / fuel /
rent / utilities / housing_other /
salary / freelance_income / interest_income / refund /
investment_sip / investment_other /
insurance / loan_emi / credit_card_payment /
subscription_entertainment / subscription_productivity /
shopping_essentials / shopping_discretionary / electronics /
travel_booking / leisure / wellness_fitness / healthcare /
education / gifts_charity / family_transfer / friend_transfer /
fees_charges / atm_cash / other
```

About 30 categories. Granular enough to be useful, coarse enough to be reliable.

---

## Tool authoring rules

For each tool added (v0 or later):

1. **Input is a Pydantic model.** No raw arguments.
2. **Output is a Pydantic model.** Even single-value returns are wrapped.
3. **`user_id` is always the first arg.** Always explicit.
4. **Read-only** by default. Write tools require a comment justifying the side effect.
5. **No agent state inside the tool.** Tools are stateless functions; per-turn state lives in the agent graph.
6. **Tested.** Each tool has unit tests with seeded mock data — they exercise both the typical case and the edge cases (no transactions, no goals, all-recurring spend, etc.).
7. **Logged.** Each call writes a `tool_call` event to the decision log (see [07_observability.md](07_observability.md)).

---

## What the agent does *not* get as tools

Worth being explicit. These are tempting and wrong:

- **`write_memory` directly.** Memory writes go through the dedicated `maybe_extract_memory` node, not via tool call. (Keeps the writing logic centralized and the system prompt simpler.)
- **`set_goal` / `update_goal` / `delete_goal`.** Goal extraction also goes through a dedicated path during `maybe_extract_memory`. The agent doesn't manipulate goals as a tool; it tells the goal-extraction logic about them via structured output.
- **`compute_anything_with_llm`.** No meta-tool that lets the agent ask itself to do arbitrary computation. If we need a new aggregation, we write a new tool.
- **`get_full_transaction_dump`.** Tools return bounded, structured results. The agent never gets "all 600 transactions" — it gets aggregates and selected subsets.
- **`run_sql`.** Absolutely not. Tools are the only DB access path.

---

## Open questions

- **Should categorization for known merchants happen at seed time, eliminating LLM calls entirely for v0?** Likely yes — the mock merchant catalog has ~100–200 entries, all categorizable in advance. Reduces v0 LLM cost to near-zero for categorization. Trigger to revisit: when v0.5 introduces real data with novel merchants.

- **Should `analyze_spending` always return all detected patterns, or filtered by relevance?** Currently: returns all (typically 2–6). The agent's prompt handles selection. Alternative: rank by "noticeability" inside the tool. Holding for now; if the agent picks bad patterns to surface, sharpen the prompt before adding tool complexity.

- **Caching read-tools per turn.** If `get_balance` is called twice in one turn, we currently call the DB twice. Cheap, but wasteful. Add per-turn memoization to the tool dispatcher if it shows up in logs.

- **Should tools return paise or rupees in their outputs?** Currently: paise (consistent with storage). The agent's prompt converts for display. Alternative: tools return both. Trigger to revisit: if the agent reliably mis-formats currency.

---

## Non-goals

- **No tool chaining inside a single call.** Each tool does one thing. The agent composes them via the graph.
- **No streaming tool outputs.** Tools return fully before the next node runs.
- **No tools that hit external APIs in v0.** Everything is internal — Postgres + Qdrant.
- **No "smart" tools that try to read the agent's mind.** Tool inputs are explicit; no implicit context-pulling.
