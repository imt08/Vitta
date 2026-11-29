# 02 — Mock data

*Last updated: 2026-05-24*

The seeded data each new user gets on signup. **Mock data quality is upstream of every v0 demo** — generic ₹500 transactions won't produce *"your weekend food delivery is 3x your weekday"*, which is exactly the insight Flow 0 depends on.

## As built: the processed data model (Phase C, Step C1, 2026-11-29)

The sample data is now the **processed form** a future pipeline would store after reading a person's bank statements, card statements, transaction SMS and UPI app notifications. It includes only fields those sources really give, plus what processing derives (category, clean merchant).

**Accounts** carry `institution`, `account_mask` (the last digits statements and SMS use) and, for cards, `credit_limit_paise` and `statement_day`.

**Transactions** carry:
- `channel`: upi, card, neft, imps, nach, bbps, standing_instruction, card_charges or internal (`TransactionChannel`);
- `counterparty`: the UPI ID, payee name or card merchant string;
- `reference`: UPI ref, UTR or NACH ref;
- `description_raw`: the statement narration, in that bank's layout, e.g. HDFC `UPI-SWIGGY-swiggy@icici-ICIC0000…`, ICICI `UPI/<ref>/Payment From Phone/…`, SBI `TO TRANSFER-UPI/DR/…`.

**`transaction_sources`** keeps every original record a transaction was merged from, verbatim: the UPI app notification (Google Pay, PhonePe, Paytm), the bank's SMS with its real sender ID (`AD-HDFCBK`, `VK-ICICIT`, …), and the statement line. A typical UPI payment has all three. The current month's bank transactions have only an SMS and a notification, because statements are uploaded monthly. Unbilled card purchases have only the SMS. Code: [formats.py](../../backend/app/seed/formats.py).

**`card_statements`** records period, total due, minimum due (5% plus charges, at least ₹200) and due date (20 days after the statement). Cards run real cycles:
- purchases;
- the statement;
- a bill payment from savings, in full, the minimum or a fixed amount;
- finance charges (3.75% a month) plus 18% GST on any balance carried over.

Each bill payment appears twice, as a savings debit and a card credit, both with category `credit_card_payment`. **It is never spending**: `_spending_rows` excludes it, because the spending was counted when the card was used. The `get_upcoming_bills` tool now also returns `card_dues` (latest statement, paid since, still due).

**The people** (full stories in [profiles.py](../../backend/app/seed/profiles.py)):
- **A:** a few years in; house fund, weekend food delivery, a dormant ₹299 app.
- **B:** carries about ₹1 lakh on a card and pays ₹15,000 a cycle, of which about a quarter is interest and GST.
- **C:** a freelancer with uneven NEFT and UPI client payments.
- **D:** a recent earner. Stipend and family money until four months ago, then a first salary and rent. A first card two months ago, with food delivery growing about 18% a month. No emergency fund.
- **E:** stable, with two cards paid in full; Vitta shouldn't invent problems.

The profile sections below are the original v0 descriptions. Where they differ, profiles.py is authoritative.

## Purpose

- Give every new v0 user a realistic Indian financial picture to chat against.
- Provide enough texture for the agent to find non-obvious observations (Flow 0).
- Stress-test the agent / memory / tools spine end-to-end without needing real data.
- **Be ready to be replaced.** V0.5's Excel parser produces the same `Transaction` rows; mock data is the v0 stand-in, not a permanent fixture.

## Interface

- **Triggered by:** new User row created (signup). Seeding writes Accounts, Transactions, Bills, optionally Goals.
- **Produces:** rows in tables defined in [01_data_model.md](01_data_model.md). Nothing special — the agent doesn't know mock from real.
- **Idempotent:** running seed twice for the same user is a no-op (gated by `User.seeded_at`).

---

## Design principles

1. **One agent, many users, varied profiles.** Different users get different "personas" so testing across them surfaces different agent behaviors.
2. **Real merchant strings, not placeholders.** `UPI/SWIGGY/swiggy@hdfc/Food Order` not `Transaction 1: ₹500`. The agent's categorization is part of what we're validating; it needs real-looking inputs.
3. **Realistic recurring patterns.** Salary on the 1st, rent on the 5th, SIPs on the 10th, credit card bill on the 15th. The avoidant user's life is mostly recurring; the demo has to reflect that.
4. **At least one "interesting wrinkle" per profile.** A forgotten subscription, a goal mid-progress, a spike month, an upcoming big expense. Flow 0 needs *something to notice*.
5. **Deterministic but parameterized.** Same profile + seed = same data. Different seeds per user mean variety. (Not random per request — we want reproducible behavior for testing.)

---

## Profiles

Five profiles for v0. Each new user gets one assigned (probably round-robin or random for variety; the builder + first 5 users will likely all want to try different ones).

### Profile A — "Salaried 28, single, mild avoidance"

The canonical persona. Closest to the builder.

- **Income:** ₹1.4L/month salary, credited 1st of each month
- **Accounts:** HDFC Savings (main), HDFC Credit Card
- **Recurring outflows:** Rent ₹35K (5th), SIP ₹15K (10th), Term Insurance ₹2.5K (15th), Health Insurance ₹3K (yearly), gym ₹2K, OTT subscriptions (Netflix ₹649, Spotify ₹119, Amazon Prime ₹125)
- **Variable spend:** Swiggy/Zomato (~₹8K/month, weekend-heavy), Amazon (~₹6K/month, sporadic), Uber/Ola (~₹3K/month), groceries (~₹6K/month BigBasket/Blinkit)
- **Wrinkles:**
  - One subscription (e.g., a meditation app at ₹299) used once 4 months ago, still charging
  - Food delivery spend is 3x on weekends vs weekdays — Flow 0's classic finding
  - Credit card balance hovers ₹15-20K, paid in full each month
- **Implied goals (not pre-seeded; user might mention in chat):** vacation, emergency fund

### Profile B — "Salaried 31, married, EMI-heavy"

- **Income:** ₹1.8L/month salary
- **Accounts:** ICICI Savings, ICICI Credit Card, optional second savings
- **Recurring outflows:** Home loan EMI ₹40K, car loan EMI ₹12K, rent (if also renting in another city) ₹20K, SIPs ₹10K, school fees quarterly, multiple insurance premiums, family OTT subscriptions
- **Variable spend:** larger grocery bills, Amazon family stuff, occasional travel (BookMyShow, IRCTC, MakeMyTrip)
- **Wrinkles:**
  - High recurring outflow leaves only ~₹30K discretionary — affordability questions feel different here
  - One large unexpected expense (medical, car repair) in recent months

### Profile C — "Freelancer 26, variable income"

- **Income:** lumpy, ₹60K–₹2L/month, irregular dates, multiple sources (UPI from clients)
- **Accounts:** SBI Savings (main), Slice/UPI credit, optional Razorpay payouts
- **Recurring outflows:** Smaller — rent ₹18K, no EMI, software subscriptions (Notion, Figma, Adobe — ₹4-5K/month), OTT
- **Variable spend:** food delivery heavy, Amazon for work setup, lots of UPI to friends/splitting
- **Wrinkles:**
  - Income variance means "can I afford this?" needs the agent to think about trailing average, not just current balance
  - GST/tax considerations the agent should be aware of (though we won't push v0 to do tax advice)

### Profile D — "Recent grad 24, first job, learning"

- **Income:** ₹70K/month salary
- **Accounts:** HDFC Savings only
- **Recurring outflows:** Rent ₹15K (PG/shared), Netflix shared, small SIP ₹3K
- **Variable spend:** Swiggy/Zomato dominates (~₹10K — heavy delivery), Uber, Amazon, BookMyShow, occasional weekend trips
- **Wrinkles:**
  - Food delivery is the single biggest variable spend — easy first-contact observation
  - Almost no savings buffer; affordability questions feel tight
  - Recently bought something expensive on EMI (e.g., laptop ₹80K → 9 months EMI)

### Profile E — "Stable 33, comfortable, dashboard-avoidant"

- **Income:** ₹2.5L/month
- **Accounts:** Multiple — HDFC Savings, Kotak Savings, two credit cards (HDFC + Amex)
- **Recurring outflows:** Higher rent ₹50K or home loan ₹50K, SIPs ₹30K, multiple insurance, multiple subscriptions
- **Variable spend:** dining out, travel bookings, premium subscriptions, gym/wellness
- **Wrinkles:**
  - Money is fine, but they don't know *where* it goes — the *"where did my money go?"* wedge is most resonant here
  - Several small subscriptions accumulated (totaling ₹2-3K/month — death by a thousand cuts, classic Flow 0 observation)
  - One large irregular spend in recent months (international trip, gadget purchase)

---

## What the seeded data covers

For each new user (over the last **6 months**, ending today):

- 1–3 Accounts (per profile)
- ~300–600 Transactions (10–20/week typical)
- 4–8 Bills (recurring outflows the agent can reference for affordability questions)
- 0 Goals initially (goals come from chat, not seeding — see [04_memory.md](04_memory.md))

**Six months** because: enough to surface trends (month-over-month food delivery, salary consistency, occasional spikes), short enough to keep seeding fast.

---

## Implementation approach

The seed module lives in the backend. Two layers:

### Layer 1 — Profile definitions

Python dataclasses or YAML, one per profile. Captures:
- Account configuration (names, kinds, opening balances)
- Recurring rules (e.g., `salary: amount=140000, day_of_month=1, kind=credit, source="ACME CORP SALARY"`)
- Variable spend rules (e.g., `food_delivery: weekly_target=2000, weekend_multiplier=3, merchants=[Swiggy, Zomato]`)
- Wrinkles (specific transactions to inject)

### Layer 2 — Generator

A deterministic function that takes `(profile, seed)` and produces lists of `Transaction` rows. Uses the seed for any randomness (timing jitter, merchant choice within a category, amount variation).

```
seed_user(user, profile="A", seed=user.id)
  → generates 6 months of transactions
  → writes Accounts, Transactions, Bills
  → sets user.seeded_at
```

**Determinism matters.** During development, you'll want to re-seed the same profile and see if the agent's observations change because of *prompt changes* or *data changes*. Stable seeds let you isolate that.

---

## Merchant string catalog

A real reference list of Indian merchant strings, used by the generator to make transactions look real. Examples by category:

- **Food delivery:** `UPI/SWIGGY/swiggy@hdfc/...`, `UPI/ZOMATOLTD/zomato@icici/...`
- **Cabs:** `UPI/UBERINDIA/...`, `UPI/OLA/olamoney@...`
- **Groceries:** `UPI/BIGBASKETLTD/...`, `UPI/BLINKIT/...`, `UPI/INSTAMART/...`
- **E-commerce:** `UPI/AMAZONIN/...`, `UPI/FLIPKART/...`, `UPI/MYNTRA/...`
- **Subscriptions:** `NETFLIX*MEMBERSHIP`, `SPOTIFY INDIA`, `PRIME VIDEO`, `DISNEY+HOTSTAR`
- **Rent / housing:** typically `NEFT-OUT-...` or `IMPS/P2A/...` to a person's name
- **Salary:** `NEFT-IN-{COMPANY} SALARY`
- **Investments:** `ACH D-{MF NAME} SIP`, `BSE STAR MF`, `ZERODHA`
- **Insurance:** `HDFC ERGO`, `LIC PREMIUM`, `STAR HEALTH`
- **Utilities:** `BHARTI AIRTEL POSTPAID`, `BBPS-...`, `JIO RECHARGE`
- **Fuel:** `INDIANOIL`, `HPCL`, `BHARAT PETROLEUM`

The catalog lives in a JSON file in the backend. The generator picks from it according to category rules. New entries can be added as we eyeball real HDFC statements (the v0 side-spike).

---

## v0.5 connection

When v0.5's Excel parser lands, it produces the **same `Transaction` rows** as mock data — same schema, same categorization pipeline. The mock-data seeding becomes a "demo mode" toggle (e.g., a setting on the user: "use seeded data" vs "use uploaded statement data"). No agent code changes.

That's why the data model in [01_data_model.md](01_data_model.md) doesn't care about mock-vs-real: the agent treats both identically. Mock data is a v0 implementation detail, not a v0 architectural concept.

---

## Open questions

- **How is profile chosen for a new user?** Options:
  - Random (simplest, most variety across testers)
  - User picks during signup ("which persona resembles you?")
  - Builder-controlled via env var (for repeatable demos)

  Likely default: **random for v0**, with an admin override for the builder's own account. Trigger to revisit: when the first user feedback says "this isn't like me at all."

- **Should we seed Goals too?** Tempting (Flow 4's memory demo needs goals to exist), but Goals from seeding feels artificial — they're supposed to emerge from chat. Decision: **no seeded Goals**. The builder/test users will mention a goal in their first session, and the agent will store it. That's the *correct* demo of memory.

- **Do we ever need to re-seed an existing user?** For dev/testing yes; for production users no. Implementation: a CLI command `seed_user --force user_id=X profile=B`. Not exposed in the UI.

- **How much budget on the merchant string catalog initially?** Probably 100–200 entries across categories is enough for v0. Expand as gaps surface during testing.

---

## Non-goals

- **No live data simulation.** No "every day, generate new transactions." Six months of historical data, generated once at signup. Done.
- **No transaction graphs / spending heatmaps generated upfront.** The agent computes whatever it needs via tools; we don't precompute.
- **No "realistic emotional arcs."** Profiles are static configs, not stories. Resist the urge to model "a stressful month for Profile B."
- **No PII outside `User.email/name`.** Generated transactions don't reference real people. Friend-name UPI transfers use generic names ("Rohan", "Priya", "Aditya").
