# Product North Star

*Last updated: 2026-12-07 (vision and shape revised: see "Vision and shape (2026-12-07)", which supersedes earlier sections where they disagree)*

This document is the source of truth for what this project is, who it's for, and why decisions get made the way they do. Update it when the answers change — don't leave stale framing here.

---

## What this is

**Vitta** (वित्त, Sanskrit/Hindi for *finance, wealth*) is an AI companion that **guides and suggests** across every part of a person's financial life: budgeting, tracking spending, saving, deciding where savings should go, and later long-term goals such as financial independence. It guides and suggests; it doesn't teach or lecture. Anyone should be able to rely on it to help manage their personal finances.

**The wedge is people who've recently started earning,** for whom the first salary, first credit card and first goals arrive with no one showing them what to do. We start there because the need is sharpest and habits aren't set yet. It's an entry point, not a ceiling: the product must work for anyone, not only new earners.

This is a real product attempt — not a portfolio exercise, not a demo. The goal is to build something useful that real people would use, with the option to keep building it, open-source it, or grow it further. Portfolio and interview value are byproducts of having built something real.

---

## Vision and shape (2026-12-07)

*This section is the current direction. Where an older section below disagrees (notably
"chat-native, never a dashboard"), this one wins.*

**Vision:** a **family office for people and families starting out.** Wealth platforms give
HNIs and family offices one place that sees their whole financial picture and advises on it.
Vitta does that for people in their first years of earning and for young families: it covers
every aspect of their finances and guides them towards better ones.

**The AI is a companion, and a major component.** Its strength comes from well-structured
data and metrics computed in code: with the whole financial picture in context, it can do
serious calculations (prepay the loan or raise the SIP? is the life cover enough?) and give
grounded advice. Code computes; the model reasons, explains and advises.

### The areas Vitta covers

1. **Cash flow:** income, spending, budget, daily and weekly allowance.
2. **Safety net:** emergency fund.
3. **Protection:** term life, health (own, employer, floater, parents, top-ups), personal
   accident and critical illness, vehicle and home, and mixed insurance-investment policies
   (endowment, money-back, ULIPs). Vitta checks cover against need, gaps (dependents without
   term cover, employer-only health cover), cost, renewals and nominees.
4. **Debt:** cards, loans and EMIs: cost, ratios, payoff.
5. **Investments and holdings:** mutual funds, stocks, FDs and RDs, EPF, PPF, NPS, gold.
6. **Goals:** linked to the money set aside for them.
7. **Net worth:** assets minus liabilities, month by month.
8. **Tax:** deductions and regime, as general rules.
9. **Retirement and FIRE.**
10. **Family:** members, joint accounts, dependents, shared costs.

### Surfaces

One responsive web app for **computer and phone** (not phone-only):

- **Home:** an analytical dashboard with figures and charts, not paragraphs. It covers today,
  this week and this month against budget, money, budget by category, what's coming up, big
  expenses made and planned, recent transactions, savings and goals, and one insight or next
  step.
- **Analysis:** months and years: income against spending against savings, categories over
  time, fixed against flexible, merchants and recurring payments, patterns, credit card,
  goals, and net worth.
- **Wealth** *(added 2026-12-10)*: what the person owns and owes.
  - **Now:** net worth now and over the year, by part, and investments (holdings, gain, mix,
    monthly SIPs, goals a holding is for).
  - **Later steps:** protection, debt and family join it.
- **Transactions:** a clear list with search and filters, the original source of each
  transaction, and add, edit and exclude.
- **Plan:** budget, savings target, goals, protection, and where savings go next, all editable
  directly.
- **Chat:** reachable from every page (a side panel on a computer, a tab on a phone), with the
  whole profile in context.

**Rhythm:**
- **Daily:** the Home dashboard.
- **Weekly:** the week's allowance and a weekly chart on Home.
- **Monthly:** the main review unit (salary, rent, EMIs and budgets are all monthly), shown on
  the Analysis page.

### Layered data: every source optional

The app must be useful with whatever data the person has, and get better as more arrives:

| Layer | Source | Unlocks |
|---|---|---|
| 0. Told to us | Onboarding or chat: income, rent, dependents, rough savings | A starter plan: budget, emergency-fund target, insurance need |
| 1. Bank transactions | Bank statements, SMS | Cash flow, budget, safe to spend, spending analysis |
| 2. Cards and loans | Card and loan statements | Dues, interest, debt ratios |
| 3. Investments | CAS (CAMS/KFintech, NSDL/CDSL), broker statements, EPF | Holdings, asset mix, net worth, goal funding |
| 4. Insurance | Policy documents, insurance repository | Cover against need, gaps, renewals |
| 5. Household | Members, joint accounts | The family view |

Account Aggregator could feed several layers later. It needs RBI-regulated FIU status, so the
design never depends on it.

**Rules:**
1. **Unknown is never zero.** Missing investment data is not "₹0 invested". Every metric
   carries its basis: `data`, `user_stated`, `estimated` or `unknown`.
2. **Partial answers say what they cover:** "Net worth ₹2.1L (bank accounts only)".
3. **Empty states invite, they don't break:** they show what the widget would tell you and
   the one action that unlocks it, or a clearly labelled self-reported estimate.
4. **Stale is a kind of missing:** old data is labelled with its date, not shown as today's.
5. **The AI gets a data coverage map** (what's known, from where, how fresh, what's
   missing), so it never treats a gap as a fact.

### One metrics layer

Named metrics are computed in code and kept as monthly snapshots, for example:

- **Cash flow:** savings rate, fixed-cost ratio.
- **Safety:** emergency months covered.
- **Protection:** cover multiple.
- **Debt:** debt-to-income, EMI-to-income, card utilisation.
- **Wealth:** net worth, asset mix, goal funding ratio.

The pages and the AI read the same layer, so a number agrees everywhere. The monthly
snapshots give trends.

### The regulatory line

Vitta guides with categories, order and calculations ("the emergency fund comes before
investing", "a SIP into a broad index fund", "your term cover is about 4× income against a
need of roughly 12×"). It never recommends a specific fund, stock, insurer or policy: that is
regulated investment advice (SEBI) and insurance advice or distribution (IRDAI). Tax guidance
stays at the level of general rules.

---

## Who it's for

*Reframed 2026-11-29.* **Wedge user:** people in India who have recently started earning. They have their first salary and real money decisions, but no system yet for budgeting, tracking, saving or investing, and they need help with all four. Many also feel overwhelmed or avoidant about money (below), so the product should take work off them rather than add homework. **Beyond the wedge:** anyone managing their own finances. Features shouldn't assume the user is young or a beginner.

*Original framing (2026-05-24), kept for context:* **Primary user (v0):** Indian salaried professionals in their 20s and early 30s — early enough in their careers that habits aren't entrenched, but earning enough to have real money decisions to make. They know they should care more about their finances but feel overwhelmed, anxious, or avoidant around money management.

The builder is one of these users. That's deliberate — solo founders building for themselves ship better products than ones building for imagined personas.

**On language:** "lazy about finances" is internal shorthand. The underlying trait is closer to *avoidance* or *overwhelm*, often emotional rather than literal. A product that *reduces anxiety* is positioned differently from one that *removes work* — they may overlap, but the framing matters. User research will sharpen this further.

**Why this user is strategically right:**

- **Underserved.** Existing tools (Walnut, INDmoney, ET Money, Moneyview, etc.) assume an *engaged* user who'll categorize transactions, set budgets, log expenses, check dashboards. Avoidant users bounce off all of that. The opportunity is real. Even Fi Money — ex-Google Pay founders, $169M raised, 3.5M users — couldn't make Indian neobanking work and shut down consumer in March 2026. They served the engaged user. The avoidant lane is still open.
- **AI is the unlock.** Without LLMs, this user genuinely can't be served — the work is on the user, and the user won't do it. With LLMs, the AI can do the noticing, the summarizing, the asking. That's the wedge.
- **Positioning writes itself.** "The finance app for people who hate finance apps." No incumbent can credibly claim it. ChatGPT Personal Finance (launched May 2026, US-only, Plaid-based) is the closest large competitor; structurally blocked from India for years by the regulatory cliff (Plaid doesn't work in India; AA/FIU registration required). See [market_research.md](market_research.md) for the full landscape.

---

## Product shape (decided 2026-11-29)

*Superseded in part by "Vision and shape (2026-12-07)": the home is now an analytical dashboard, and the product covers all ten areas. The audience and wedge below still hold.*

**How it talks:** it guides and suggests. When a concept matters (an SIP, credit card interest, why an emergency fund comes first), it explains it briefly at that moment, as part of the advice, and never as a lesson.

**Two surfaces:**
1. **Daily glance (home).** A screen you can take in at a glance: safe to spend today and this week, budget progress this month, bills due in the next 7 days, savings goals, and one insight. Tapping anything opens the chat about it.
2. **AI chat on top of all of it.** Everything the glance shows, plus the analysis behind it, is available to ask about. This is the chat built in Phase A.

**Main features:**
- **Budget planning.** Proposed from income and actual spending, adapted to Indian costs (rent, EMIs, SIPs), adjusted by talking rather than through forms.
- **Expense tracking.** Automatic categorisation, with early warnings ("80% of food with 12 days left"), not end-of-month surprises.
- **Savings planning.** A monthly target, plus goals with dates whose progress is detected from transfers.
- **Where to direct savings.** A priority order: emergency fund, high-interest debt, insurance, then long-term investing, described by category. No specific funds or stocks, because that is investment advice regulated by SEBI.
- **Later: FIRE** (financial independence, retire early): an FI number, savings rate and years to independence.

**Data sources** (none of them a live bank link; see "No live bank integration"):
- **Bank statements** (Excel/PDF): date, raw narration, reference number, value date, withdrawal, deposit, closing balance.
- **Credit card statements:** transaction date, merchant and city, amount, debit or credit; plus statement period, total due, minimum due, due date, credit limit and available limit.
- **Transaction SMS on the user's phone:** amount, debit or credit, last 4 digits of the account or card, merchant or UPI ID, date and time, UPI reference, sometimes the available balance or limit. Reading SMS needs an Android app (iOS doesn't allow it, and Google Play restricts the permission). A web fallback is pasting or forwarding a message.

Category, clean merchant, payment channel and recurrence are never in the source data; we derive them. The same transaction can arrive twice (as an SMS and again in a statement), so merging duplicates is a core requirement. **Next step:** sample data that reproduces exactly these fields, raw text included, before any parser is written.

**Still open:** whether the glance or the chat is the primary surface; SMS via an Android app or paste/forward first.

---

## Product stance

**Long-term: proactive over reactive.** The AI does the noticing. The user doesn't initiate. Every other finance tool waits for you to open it; this one tells you when something matters.

**V0: reactive face, proactive-capable architecture.** Proactive nudges are easy to architect but hard to get right — wrong nudges are worse than no nudges. V0 ships conversational ("user opens chat, asks, agent answers"). The architecture must support proactive surfaces later (event hooks, background workers, notification primitives) without rewrites.

---

## V0 wedges (both, side by side)

V0 leads with two scenarios. They share the same spine (agent + memory + transaction tool + user profile/goals) but exercise the architecture in two different ways.

### 1. "Can I afford this?"

Reactive, on-demand. User asks about a purchase or commitment. Agent checks balance, upcoming bills, prior commitments stored in memory, and the user's stated goals. Responds with a grounded answer, not a flat yes/no.

**Stresses:** tool calling, tool-vs-LLM discipline, memory recall, judgment.

### 2. "Where did my money go?"

Periodic review. User asks where their money went last month / this week / on food delivery / etc. Agent retrieves transaction history, categorizes, aggregates, surfaces patterns. Later: user uploads a statement, agent grounds answers in it with citations.

**Stresses:** retrieval, aggregation, summarization, eventually RAG over uploaded documents.

### Future wedges the architecture must support (not in v0)

- **"You committed to X, here's a nudge"** — proactive memory / follow-through
- **"You're spending more on Y than you realize"** — proactive pattern surfacing

If a v0 design only fits one of the two v0 wedges, it's too narrow. If it tries to support every future wedge upfront, it's over-engineered. The bar is: does it support both v0 wedges cleanly *and* leave room for the proactive surfaces?

---

## Tonal stance

**Style:** analytical-but-warm. **Substance:** reassure honestly, grounded in the user's stated goals.

The style is *how* the agent talks. The substance is *what makes the talk worth listening to.* Both are required — style without substance is a vibe, substance without style is another dashboard app.

### Substance: reassure honestly, grounded in goals

Three components, all required:

1. **Reassure.** The avoidant user arrives anxious. Default state is "I'm probably doing this wrong." The product should leave them calmer than they came in, even when the answer is bad news — *"here's the picture, it's manageable, here's what to do next"* rather than *"you've overspent by 23%."* Reassurance is the antidote to the bounce reflex.
2. **Honest.** Reassurance without honesty becomes hype slop. If they can't afford it, the answer is they can't — phrased with care, but the number doesn't lie. Honesty is what makes reassurance earned. "Yes, you can afford it" from a product that always says yes is worth nothing.
3. **Grounded in their goals.** "Can I afford this ₹50K headphone?" has no universal answer — it has an answer relative to *this user's* goals (Europe trip, credit card payoff, emergency fund). The agent holds goals in working memory and frames answers against them. This is where the memory architecture earns its keep — goals aren't a dashboard widget, they're context the agent always reasons against.

**Failure modes to write prompts against:**
- ❌ Reassure-without-honest → glorified affirmation bot ("you got this!")
- ❌ Honest-without-reassure → another cold dashboard ("you've overspent by 23%")
- ❌ Honest-without-goal-grounding → competent but generic, reads like ChatGPT giving textbook advice instead of knowing *this user*

### Style: analytical-but-warm

**Why not Cleo's tone:** Cleo monetizes engagement (cash advances, credit-builder cards), so funny = revenue. We don't (currently) monetize engagement, and our user is overwhelmed, not bored. Constant jokes about their spending may read as *not taking their money seriously* — wrong signal for the anxious 28–34 professional. Cleo's tone is also a regional product (UK/US Gen Z humor) that may not translate.

**Why not dashboard-app tone:** Monarch / INDmoney / ET Money read as competent-but-cold. That's what the avoidant user has already bounced off of. "Based on your spending categories..." is the voice of a tool, not a companion.

**The target:** thoughtful friend who happens to be good with money. Grounded in specific numbers, conversational (not bullet-pointed), low-judgment, offers a next step. *"Looks like you've spent ₹4,200 on Swiggy this month, mostly weekends. Want me to look at whether it's the dinners or the late-night stuff?"* — grounded, warm, specific, optional follow-up.

### Progressive disclosure: brief by default, depth on pull

*Since 2026-12-07 this governs chat replies, not the Home dashboard, which shows figures and charts by design.*

The third leg of the tonal stance, alongside style and substance. Where substance is *what* the agent says and style is *how* it says it, progressive disclosure is *how much it says at once*.

> **Default to a brief insight. Offer depth, don't impose it. Let the user pull, never push everything at once.**

Two opposite failure modes this avoids:
- *Too little* → user walks away unsatisfied ("that's it?")
- *Too much* → user is overwhelmed and bounces ("this is just another dashboard")

The avoidant user is overwhelm-sensitive. An agent that opens with *"Here are 7 things I noticed about your spending"* reads as homework, not help. An agent that says *"You spent ₹78K last month"* and stops reads as evasive. The right shape is: one observation, one offered next step, user decides whether to go deeper.

**Concrete shape per turn:**
1. **One paragraph max** as the primary response — specific, grounded, conversational.
2. **One offered next step** if the user wants depth (*"Want me to break that down by week?"*).
3. **No bullet lists, no tables, no numbered lists in the default response.** Those arrive only after the user pulls.
4. **Charts arrive in v0.5**, not v0. When they arrive, they're agent-judged (rendered when a question genuinely benefits from a visual), not user-requested. The avoidant user won't ask for charts — they came here to *not* deal with dashboards.

### What v0 doesn't do

**One voice, no tone modes.** No roast/hype switch, no "blunt vs supportive" setting, no adaptive personality. Cleo offers roast/hype because they tested both — we haven't talked to users, so picking a second voice out of the air would be theater. A well-designed single voice that *modulates by context* (warmer on bad news, sharper on patterns the user keeps repeating) is probably the right long-term answer anyway. Tone adaptation is held for post-v0, and only if user research surfaces a real need.

---

## Design principles

### Two-horizon test for every decision

1. **Does it make the v0 ship?** Small, focused, ruthlessly scoped.
2. **Does it hold up when the product grows?** Won't need to be ripped out at v1, v2.

If a decision fails either horizon, it's wrong. The trap is at both ends:

- **Over-engineering:** microservices for an MVP, premature abstractions, building for hypothetical users.
- **Vibe-coding:** ad-hoc schemas, hard-coded mock-data assumptions, "we'll fix it later" foundations.

The right answer is usually the simplest design that doesn't paint into a corner.

### Concrete implications

- **Domain model is real schema, not invented for the demo.** User, account, transaction, memory, conversation are designed as a real product would design them.
- **Multi-tenancy from day one.** Real auth, user-scoped data, no globals. Cheap now, painful to retrofit.
- **Data sources are abstract.** Mock JSON today, uploaded CSV tomorrow, real bank aggregator someday — agent code doesn't know which.
- **Memory is a product-defining design problem.** Not "dump to JSON." Distinguish what's worth keeping (commitments, preferences, goals, patterns) from what isn't (raw chat turns, transient state).
- **Observability + structured agent decision logs from day one.** Every tool call, memory read/write, and LLM decision is logged. Foundation for evals later.
- **No live bank integration, ever (at least in v1).** No Plaid-style account linking, no AA/FIU registration. The moment we become a regulated entity, this stops being an AI product and starts being a fintech. Real data enters via *user-uploaded statements* (see v0.5 below), not live connections. Beyond being a scope decision, this is positioning: ChatGPT Personal Finance *is* its Plaid integration, Fi died trying to be the data layer — "you don't have to connect anything, just drop in a statement" is a defensible lane against both.
- **Minimal-permission posture.** Don't ask for anything the user doesn't choose to hand us. No Gmail/inbox scraping, no OAuth into adjacent accounts to "discover" their finances, no contacts, no SMS reads. The user uploads what they want analyzed, and that's all we touch. Kuber.AI / Simplify Money demands Gmail read access to function — for the avoidant user (who is also the privacy-cautious user), that's a positioning collapse. Our stance is the opposite: the *less* we ask for, the more our user trusts us.

---

## Stack

The stack mirrors industry-standard tools — the same ones the builder uses at work — so the public artifact is directly verifiable proof of the skills claimed.

**The point is not to build things from scratch to demonstrate restraint.** That's a different project's framing. The point is to build a real product with the right tools.

### Confirmed choices

- **Agent orchestration:** LangGraph (or similar, decided per-component)
- **Vector store:** Qdrant
- **API:** FastAPI
- **Primary DB:** PostgreSQL (with migrations)
- **Containerization:** Docker
- **Deployment:** Live URL (Railway / Fly.io / Render — TBD)
- **CI/CD:** GitHub Actions

### Open architectural questions

- Memory schema and lifecycle (episodic vs. semantic vs. commitments)
- LLM provider and abstraction layer
- Background worker / async task queue choice
- Auth provider
- Frontend (Next.js, plain React, or none for v0)
- Observability stack
- RAG ingestion path (when statement upload comes in)

These get decided in subsequent design docs, not here.

---

## What v0 ships

V0 is the **architecture-validation milestone.** Audience: builder + ~5 friendly users. Mock data only, deliberately. Polish is not the goal — proving the agent / memory / tool / tone spine works end-to-end is.

A deployed web app where:

1. Anyone can sign up and gets seeded with realistic mock transaction data scoped to them.
2. Users can chat with an agent that uses tools to check balance, transactions, upcoming bills, and that persists memory across sessions.
3. The agent handles both v0 wedges — "can I afford this?" and "where did my money go?" — in conversation.
4. Every agent decision is logged in a way a developer can inspect.
5. The whole thing runs on real infrastructure: auth, Postgres, deployed URL, CI/CD, structured logging, rate limiting.

What v0 explicitly does **not** include:

- Live bank integration (Plaid-style account linking, AA/FIU registration — see v1+ note above)
- Statement upload (deliberately deferred to v0.5)
- **Charts or visualizations** (deferred to v0.5 — text-based depth is enough for v0)
- Proactive notifications or nudges
- Mobile app
- Multi-user / shared accounts (couples)
- Investment advice or planning
- Tax features

**Side spike during v0 (research, not shipped):** parse one HDFC Excel statement locally. Goals: validate "Excel parsing is easy" empirically, inform the canonical transaction schema before it locks in, stress-test LLM categorization on real Indian merchant strings, and use the learnings to seed *better* mock data for v0. The parser code becomes v0.5's starting point.

**Mock data quality is upstream of every v0 demo, especially Flow 0.** Generic transactions like *"Transaction 1: ₹500"* won't produce *"your weekend food delivery is 3x your weekday"* — and that observation is what makes Flow 0 work. Realistic Indian merchant strings (Swiggy, Zomato, Amazon, BookMyShow, UPI/PhonePe transfers), realistic recurring patterns (rent, SIPs, EMIs, salary), and one or two interesting wrinkles per seeded profile (a credit card balance mid-cycle, a goal in progress, a forgotten subscription) are what let the agent find something to say. A weekend invested early in making the mock data feel real is probably the single highest-leverage thing in v0.

### V0 demo-able flows

Six user/dev-facing flows that exercise the v0 architecture meaningfully. Each is demo-able in under 90 seconds.

**Flow 0 — First-contact analytical observations (the opener).**
Right after signup and seeding, before the user asks anything, the agent surfaces one or two specific, non-obvious observations about the user's (mock) spending. User can pull on either, or steer the conversation elsewhere. Example: *"I've taken a quick look at your last few months. Two things stood out: your food delivery is about ₹8K/month — heaviest on weekends — and you've got a small subscription you haven't touched in 3 months that's still charging ₹299. Want to start with either, or is there something else on your mind?"*

Why this flow matters most: it's the user's actual first instinct on opening a finance app (*"analyze my spending"*), it's how the agent earns trust before there are stated goals to ground against, and it's the proactive opener that no competitor does well — ChatGPT Finance shows a dashboard, Kuber.AI asks 10 onboarding questions, we *look at the data and notice something.*

**Design constraint that keeps this from becoming a dashboard:** observations should be the kind of thing a thoughtful friend would point out, not the kind of thing a pie chart would show. *"You spent ₹12K on food delivery"* is a dashboard. *"Your food delivery jumps 3x on weekends, specifically late-night Saturdays"* is an insight. The first one a chart can do; the second one needs an LLM. Two observations max, never seven.

**Flow 1 — First-time signup and seeded data.** Proves multi-tenancy, auth, per-user scoping, and the seeding pipeline. The "infra is real" demo, not a feature demo. Flows directly into Flow 0.

**Flow 2 — "Can I afford this?" (the affordability wedge).** User asks about a purchase. Agent checks balance, upcoming bills, prior commitments, stated goals. Exercises tool calling, memory recall, and the substance test (reassure + honest + goal-grounded).

**Flow 3 — "Where did my money go?" (the review wedge, deeper).** User asks an explicit retrospective question. Agent retrieves, aggregates, surfaces a pattern. Same wedge as Flow 0, different trigger — Flow 0 is the proactive opener, Flow 3 is when the user pulls explicitly.

**Flow 4 — Cross-session memory.** User mentions a goal in one session ("saving for a Europe trip in October"). In a later session, the agent references that goal when answering an affordability question. **Highest "wow factor" per unit of engineering effort** — every other finance app has zero memory across sessions. Worth structuring the portfolio demo around this.

**Flow 5 — Inspectable agent decisions.** Developer-facing log shows tool calls, memory reads/writes, and agent reasoning per turn. Talks to engineers reviewing the work, not to end users. At least as important as user-facing flows for portfolio audience.

**What looks like a v0 flow but isn't:** connect-your-bank (no, ever), upload-your-statement (v0.5), proactive nudges (post-v0), set-goals-via-form (no — goals captured in conversation, not via UI; deliberate avoidance-friendly choice), categorize-transactions-yourself (no — avoidant user doesn't categorize).

---

## What v0.5 ships

V0.5 is the **real-data milestone** — the version that turns this from a working architecture into a product that's useful to a stranger. **This is the portfolio / MS-application milestone**, because most projects are judged on how they hold up against real data, not curated demos.

Scope: **Excel-first statement upload, PDF fallback.**

- **Phase A:** Excel upload for HDFC end-to-end. Parser → canonical transaction schema → store → agent queries real data. Proves the whole pipeline on one bank.
- **Phase B:** Generalize to ICICI, SBI, Axis, Kotak. Each bank is a small parser module mapping to the same canonical schema; agent code doesn't change.
- **Phase C:** PDF fallback for banks/credit cards that don't ship Excel (Federal, IDFC First, Yes, regional cooperatives, most credit card statements). Quality is bank-dependent; that's acceptable.
- **Visualizations:** v0.5 introduces agent-rendered charts inline in chat — agent-judged (rendered when a question genuinely benefits from a visual), not user-requested. Charts are *output of a turn*, not the structure of the product. Still chat-native, never dashboard.

**Why Excel-first, not PDF-first:** Indian banks are shipping AI-friendly exports (HDFC, ICICI, SBI, Axis all offer Excel/CSV). Excel parsing is days of work per bank; PDF parsing is weeks plus OCR for image-PDFs. We bet in the direction the ecosystem is moving.

**Why upload, not live integration:** the avoidant user's failure mode is commitment, not curiosity. A 30-second upload is psychologically different from a multi-step account connection, even if the data overlaps. This may be the long-term final form for our user — not a stepping stone to live integration. Holding that stance loosely for now.

**Hard constraint for v0.5:** never produce confidently-wrong financial numbers. A bad parse that silently mislabels Swiggy as "Other" is recoverable; a bad parse that shows the user a wrong balance breaks trust on the first session and is a positioning-killing bug.

---

## Timeline anchor

*Updated 2026-11-26.* The original anchor (Oct/Nov 2026 MS applications) has passed, and there is no fixed deadline now. The work is an ordered list of steps — finish one, start the next — in [plan.md](plan.md), which also holds the v0.5 sequencing. Scoping discipline still applies: ship v0 unglamorous; save polish for v0.5 when real data makes it matter.

---

## Open questions for research

These don't need to be answered to start v0, but should be sharpened as the project progresses.

- What exactly is the avoidant user's most painful moment? (research with 5–10 people who fit)
- Is the wedge anxiety-reduction or work-removal? They feel similar but design differently.
- What's the long-term product shape — personal CFO, spending coach, goal companion, something else? V0 should leave room for any of these.

---

## Out-of-scope reminders

This doc captures *what the product is and why*. It does **not** capture:

- The implementation plan or timeline — that lives in issues / a planning doc
- Architecture and component design — that's a separate design doc
- Stack rationale or library evaluation — separate doc per decision
- User research findings — separate doc as research happens

Keep this one focused on product framing. If something here gets outdated, fix it.
