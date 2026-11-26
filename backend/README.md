# Finance AI backend

FastAPI, async SQLAlchemy, Alembic, PostgreSQL, and Qdrant foundation for the v0 system.

## Local development

1. Copy `.env.example` to `.env.local`.
2. From the repository root, start dependencies with `docker compose up -d postgres qdrant`.
3. Install `uv`, then run `uv sync --frozen` in this directory (the dev group is included by default).
4. Run `uv run alembic upgrade head`.
5. Start the API with `uv run uvicorn app.main:app --reload`.

Run checks with:

```text
uv run ruff check .
uv run mypy app
uv run pytest
```

The API exposes health/version metadata plus conversation, turn, and decision-log endpoints.

## Seed and inspect local data

With PostgreSQL running and migrations applied:

```text
uv run python -m app.cli.seed_user --profile A
uv run python -m app.cli.inspect_finances --purchase-rupees 25000
```

Profiles `A` through `E` match the personas in `docs/design/02_mock_data.md`. Seeding is
idempotent per user; use a different `--auth0-id` and `--email` to inspect another profile.

## Chat API

With the seeded `dev|local` user and the API running, create a conversation:

```powershell
$conversation = Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/v1/conversations
```

Send a turn with a unique idempotency key:

```powershell
$key = [guid]::NewGuid().ToString()
Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/v1/conversations/$($conversation.conversation_id)/turn" `
  -Headers @{ "Idempotency-Key" = $key } `
  -ContentType "application/json" `
  -Body '{"content":"Can I afford a ₹25,000 purchase?"}'
```

In development, requests resolve to `DEV_AUTH0_ID` (default `dev|local`); the optional
`X-Dev-Auth0-Id` header selects another seeded user. Production Auth0 verification remains a
separate implementation slice.

When `OPENAI_API_KEY` is set, agent classification, planning, synthesis, extraction, and embeddings
use OpenAI. Without a key, a deterministic local model keeps the complete LangGraph, tool,
persistence, memory, and logging path runnable without external model calls.

Relevant endpoints:

- `POST /v1/conversations`
- `GET /v1/conversations`
- `GET /v1/conversations/{conversation_id}`
- `POST /v1/conversations/{conversation_id}/turn`
- `GET /v1/decision-logs/{turn_id}`
