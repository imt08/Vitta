# 00 — System Overview

*Last updated: 2026-05-24*

This is the entry point for the v0 design. Each component has its own doc (01–10); this one stitches them together so a reader can hold the whole shape in their head.

For *what the product is and why*, see [../product.md](../product.md). For *what else exists in the market*, see [../market_research.md](../market_research.md). This doc and the rest of the `design/` directory only cover *how we'll build it*.

---

## What v0 is, in one paragraph

A deployed web app where a user signs up, gets seeded with realistic mock Indian financial transactions, and chats with an LLM agent that can check their balance, look at transactions, and remember what the user has told it across sessions. The agent's first message proactively surfaces an analytical observation about the user's spending. The whole thing runs on real infrastructure (auth, Postgres, vector DB, deployed URL, structured logging), and every agent decision is inspectable by a developer.

V0 uses **mock data only**. Real data lands in v0.5 via Excel statement upload.

---

## Components (one paragraph each)

Each is a separate doc in this directory.

### [01 — Data model](01_data_model.md)
The entities (User, Account, Transaction, Conversation, Message, Memory, Goal) and how they relate. Multi-tenancy from day one — every row is scoped to a user. Postgres with migrations from the start. This is the schema layer; everything else reads/writes through it.

### [02 — Mock data](02_mock_data.md)
The seeded transaction data that gets generated for each new user. Realistic Indian merchant strings, recurring patterns (rent, salary, SIPs, EMIs), and at least one or two interesting wrinkles per profile (a forgotten subscription, a goal in progress, a credit card balance mid-cycle). Mock data quality is upstream of every v0 demo.

### [03 — Agent](03_agent.md)
The LangGraph-orchestrated agent that handles each chat turn. Defines the node structure (parse intent → retrieve context → decide tool calls → synthesize response), the system prompt that encodes the tonal stance, and how the agent's reasoning gets logged.

### [04 — Memory](04_memory.md)
The product-defining design problem (per [product.md](../product.md)). What's worth keeping (goals, commitments, preferences, patterns), what isn't (raw chat turns), how memories are written and retrieved, when they decay or update. **Initial draft only — expect a focused deep-dive after first review.**

### [05 — Tools](05_tools.md)
The functions the agent can call: `get_balance`, `get_transactions`, `get_upcoming_bills`, `get_goals`, `analyze_spending`, etc. Each tool's contract is defined here. Also covers transaction categorization (LLM-based, cached).

### [06 — Conversation flow](06_conversation.md)
How turns work end-to-end. How Flow 0 (first-contact proactive observation) works on cold start. How progressive disclosure ("brief by default, depth on pull") shapes responses. Turn-level logging.

### [07 — Observability](07_observability.md)
Structured agent decision logs. The developer-facing inspector (Flow 5). What gets logged per turn, what shape it lives in, how it's surfaced to the developer audience.

### [08 — API](08_api.md)
FastAPI shape. Endpoints, request/response contracts, Auth0 integration. The boundary between the Next.js frontend and the LangGraph backend.

### [09 — Frontend](09_frontend.md)
Next.js + Auth0 + the chat UI. The minimum-viable shell — login, chat, dev inspector. Deliberately unpolished for v0; polish lands in v0.5.

### [10 — Infrastructure](10_infra.md)
Docker, deploy target, CI/CD, secrets, environment management. The "real infrastructure" requirement from [product.md](../product.md).

---

## Request flow for a typical chat turn

A user sending one message touches most of the system. Here's the path:

```
1. User types message in Next.js chat UI
       ↓
2. Frontend POSTs to FastAPI /chat/turn (auth via Auth0 JWT)
       ↓
3. API resolves user, loads conversation context
       ↓
4. LangGraph agent runs:
   a. Parse intent
   b. Retrieve relevant memories (from Postgres + Qdrant)
   c. Decide tool calls (e.g., get_balance, get_transactions)
   d. Execute tools, get results
   e. Maybe write new memories (e.g., user mentioned a goal)
   f. Synthesize response with substance + style + brevity
       ↓
5. Every step in (4) is logged as structured decision log
       ↓
6. Response + decision log returned to frontend
       ↓
7. Chat UI renders response; dev inspector shows decision log
```

This is the spine. Every component in 01–10 lives somewhere along it.

---

## What v0 deliberately doesn't have

These come up often enough during architecture conversations that listing them once here saves repetition in the component docs:

- **Live bank integration** (no Plaid-style linking, no AA/FIU registration, ever)
- **Statement upload** (v0.5)
- **Charts/visualizations** (v0.5)
- **Proactive notifications** (post-v0; v0 is reactive *except* for Flow 0's first-contact opener, which fires only at conversation start)
- **Mobile app**
- **Couples / shared accounts**
- **Investment advice, tax features**
- **Tone modes** (no roast/hype switch — one voice)
- **Bullet lists / tables / numbered lists in default responses** (progressive disclosure)

If a component design proposes any of these, the design is out of scope.

---

## Stack summary (confirmed)

| Layer | Choice |
|---|---|
| LLM | OpenAI |
| Agent orchestration | LangGraph |
| Backend API | FastAPI (Python) |
| Primary DB | Postgres with migrations |
| Vector store | Qdrant |
| Frontend | Next.js |
| Auth | Auth0 |
| Containerization | Docker |
| CI/CD | GitHub Actions |
| Deployment | Railway / Fly.io / Render (TBD in [10_infra.md](10_infra.md)) |

---

## How to read this directory

- **First read:** this overview, then [01_data_model.md](01_data_model.md), then [03_agent.md](03_agent.md). That gives you the spine.
- **Implementing a component:** read its doc end-to-end, then check its "Interface" section against the components it depends on.
- **Open architectural questions:** each doc has an "Open questions" section. Anything still unresolved is named there with a trigger for when to decide.

---

## What this doc is *not*

- Not a tutorial. Assumes familiarity with the stack.
- Not a sequence diagram per flow. The request-flow above is the only one — individual components show their own internal flow if needed.
- Not an API reference. Endpoint specifics live in [08_api.md](08_api.md).
- Not a roadmap. The v0/v0.5 split lives in [product.md](../product.md); this is *how* we build v0.
