# Vitta

AI for personal finance.

Vitta (वित्त, "finance, wealth") sees a person's whole financial picture (income, spending, bills,
savings, goals, investments and insurance) and helps them manage it. Code computes the numbers;
the model reasons, explains and advises.

**Status:** under development. It runs on generated sample data; connecting real accounts comes later.

## What it does

- **Ask in plain language:** "Can I afford ₹25,000 this month?" gets an answer grounded in the
  current balance, upcoming bills and savings targets, not a guess.
- **Remembers across conversations:** goals and plans carry over, and are updated or retired when
  the user changes their mind.
- **Pages for the whole picture:** a daily glance, transactions, spending analysis, a plan
  (budgets, savings targets, where savings should go next) and wealth (investments and insurance cover).
- **Charts and streaming replies** inside the chat.

## How it works

- **Agent:** a LangGraph graph classifies each turn, plans tool calls (up to two rounds), runs
  them and writes the reply.
- **17 deterministic tools** for balances, transactions, spending analysis, bills, budgets,
  savings room and targets, savings priorities, purchase simulation, prepay-or-invest and
  insurance cover. Arithmetic, dates and money (stored in paise) never go through the model.
- **Memory:** long-term memories in Qdrant, with a lifecycle (superseded, completed, de-duplicated by meaning).
- **Inspector:** every turn records its intent, tool calls and memory reads and writes, viewable in the UI.
- **Evals:** a scenario harness runs scripted multi-session conversations through the real agent
  and checks what each turn did; judgment checks run against the live model.
- **Quality:** 335 tests, ruff and mypy, run in CI on every push.

## Stack

- **Backend:** Python, FastAPI, LangGraph, OpenAI, PostgreSQL (async SQLAlchemy, Alembic), Qdrant
- **Frontend:** Next.js 16, React 19, TypeScript, Tailwind CSS 4
- **Local infrastructure:** Docker Compose

## Repository layout

```text
backend/    API, agent, tools, memory, sample-data generator, evals and tests
frontend/   Next.js app
docs/       product direction, design documents and the build plan
```

## Running locally

```bash
docker compose up -d postgres qdrant
```

Then follow [backend/README.md](backend/README.md) (migrations, sample data, API) and
[frontend/README.md](frontend/README.md).

## Licence

[PolyForm Noncommercial 1.0.0](LICENSE.md): free for personal use, study, research and non-profit
organisations. Commercial use is not permitted.
