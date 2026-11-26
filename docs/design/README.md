# Design — v0

*Last updated: 2026-05-24*

Component-by-component design for v0. Read [00_overview.md](00_overview.md) first — it stitches everything together.

For *what the product is and why*, see [../product.md](../product.md).
For *what else exists in the market*, see [../market_research.md](../market_research.md).
For *which LLMs we use, the free-token setup and prices*, see [../models.md](../models.md).
For *what to build next, in order*, see [../plan.md](../plan.md).

---

## How to read this

- **First read:** [00_overview.md](00_overview.md) → [01_data_model.md](01_data_model.md) → [03_agent.md](03_agent.md). That's the spine.
- **Implementing a component:** read its doc end-to-end, then check its "Interface" section against the components it depends on.
- **Open questions:** each doc has an "Open questions" section. Anything still unresolved is named there.

---

## Components

| # | Doc | What it covers |
|---|---|---|
| 00 | [System overview](00_overview.md) | Component map, request flow, stack summary |
| 01 | [Data model](01_data_model.md) | Entities, relationships, multi-tenancy, money handling |
| 02 | [Mock data](02_mock_data.md) | Seeded profiles, realism wrinkles, the merchant catalog |
| 03 | [Agent](03_agent.md) | LangGraph nodes, model choices, system prompt, error handling |
| 04 | [Memory](04_memory.md) | Schema, lifecycle, retrieval — **expect deep-dive iteration** |
| 05 | [Tools](05_tools.md) | The v0 toolset, contracts, categorization pipeline |
| 06 | [Conversation flow](06_conversation.md) | Cold-start (Flow 0), turn shape, progressive disclosure |
| 07 | [Observability](07_observability.md) | Structured decision logs, the dev inspector (Flow 5) |
| 08 | [API](08_api.md) | FastAPI endpoints, Auth0 verification, request/response shape |
| 09 | [Frontend](09_frontend.md) | Next.js + Auth0, chat UI, dev inspector |
| 10 | [Infrastructure](10_infra.md) | Docker, deploy targets, CI/CD, costs |

---

## Status

This is the **initial draft** of every component doc. Some are well-formed (data model, tools, observability); others — especially **memory** — are explicitly marked for deep-dive iteration before implementation.

The intended review rhythm: walk through each doc, mark sections to refine, iterate on specific components as deep-dives, then start building.

---

## Cross-doc principles to keep honest

A few stances cut across every component. If a doc proposes something that violates these, the doc is wrong.

- **Money is paise (bigint), always.** See [01_data_model.md](01_data_model.md).
- **Multi-tenancy is enforced application-side, by `user_id` on every user-data row.** The global merchant categorization cache is the only reference-data exception. No RLS in v0.
- **The agent never touches raw SQL or the DB directly.** All access via tools / repositories.
- **No live bank integration, ever (at least through v1).** See [../product.md](../product.md).
- **Mock data shape == v0.5 statement-upload shape.** Agent doesn't know the difference.
- **Progressive disclosure on every response.** Brief by default, depth on pull. No bullets/tables/charts in v0 defaults.
- **Every agent decision is logged.** Per-turn, structured, queryable.
