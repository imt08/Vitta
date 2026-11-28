# 10 — Infrastructure

*Last updated: 2026-05-24*

The runtime. Docker, deployment, CI/CD, environment management. The "real infrastructure" requirement from [product.md](../product.md): *"The whole thing runs on real infrastructure: auth, Postgres, deployed URL, CI/CD, structured logging, rate limiting."*

## Purpose

- Get the system to a deployed URL with auth, Postgres, Qdrant, the FastAPI backend, and the Next.js frontend.
- CI/CD on push so deploys aren't manual.
- Secrets handled properly (no `.env` files in the repo).
- Cost-conscious — v0 should run on free tiers or near-zero.

## Interface

- **GitHub repo** (single repo, monorepo-style): `/backend` (FastAPI + LangGraph), `/frontend` (Next.js), `/docs` (this directory), `/migrations` (Alembic).
- **CI:** GitHub Actions on push.
- **CD:** Auto-deploy to chosen platforms on `main`.

---

## Hosting targets

Multiple components, different homes:

### Frontend — **Vercel** (free tier)
- Next.js auto-deploys on push to `main`.
- Preview deploys on PRs.
- Custom domain optional in v0.

### Backend (FastAPI) — choosing between **Railway**, **Fly.io**, **Render**
All three offer:
- Generous free tiers for small services.
- Docker-based deploys.
- Auto-deploy from GitHub.
- Managed Postgres on the same platform.

**Recommendation: Railway** for v0:
- Simplest setup.
- Built-in Postgres provisioning that "just works."
- Reasonable free tier ($5 of usage/month free).
- Easy migration to paid if v0.5 outgrows it.

**Fallback: Fly.io** if Railway free tier proves too limiting.

### Postgres — **Railway's managed Postgres** (free tier)
- Co-located with the backend → low latency.
- Daily backups on paid tier; for free tier we accept ephemeral risk in v0 (mock data is regeneratable; user accounts via Auth0 are recoverable).

### Qdrant — **Qdrant Cloud free tier** OR **self-hosted on Railway**
- Qdrant Cloud free tier: 1GB cluster, plenty for v0.
- Trade-off: another vendor login vs. simpler infra.
- **Default: Qdrant Cloud** for v0 — less ops, faster setup.

### Auth0 — **Auth0 free tier**
- 25,000 MAU on free tier. Way past v0 needs.
- Universal login pages hosted by Auth0.

### Object storage — **not needed in v0**
- No file uploads in v0 (statement upload is v0.5).

---

## Docker

Each backend service has a Dockerfile. Multi-stage builds:

- **Backend image:**
  - Base: `python:3.12-slim`
  - Install deps (poetry or uv — pick one, lean toward uv for speed)
  - Copy code, run uvicorn
- **Frontend image:** not needed if deploying to Vercel directly. (Vercel handles the build.)

**Docker Compose for local dev:** spins up Postgres + Qdrant + backend in one command. Frontend runs separately via `npm run dev`. This is what the builder uses day-to-day.

```
docker-compose up    # starts postgres + qdrant + backend
npm run dev          # in /frontend
```

The compose file does **not** run in production. Each piece deploys independently to its target.

---

## Environment configuration

No hardcoded URLs, no embedded secrets, and no product behaviour in env vars.

*As built (2026-11-28):* [config.py](../../backend/app/config.py) has two parts.

- **`Tuning`, in code only:** prompt version, embedding model and dimensions, memory collection, top-k, duplicate threshold, LLM timeout and retries, and the turn timeout. Models per profile live in `MODEL_PROFILES`. Changing any of these is a commit, never an env edit. *Why:* a stale `PROMPT_VERSION=v0.1` in `.env.local` once silently overrode a new prompt.
- **`Settings`, from env vars or `backend/.env.local`:** only what differs per machine or deployment, validated strictly.
  - An unknown key in the env file stops startup, and the error says whether the key moved to code.
  - Secrets are `SecretStr`, and config errors name the variable without echoing its value.
  - `ENV=production` requires `DATABASE_URL`, `QDRANT_URL`, `OPENAI_API_KEY` and `CORS_ORIGINS` to be set explicitly.
  - Tests never read `.env.local` ([conftest.py](../../backend/tests/conftest.py)).

### Backend env vars (the complete list)

```
ENV=production                 # development | production
LOG_LEVEL=INFO                 # DEBUG | INFO | WARNING | ERROR
DATABASE_URL=postgresql://...
QDRANT_URL=https://...
QDRANT_API_KEY=...
OPENAI_API_KEY=...
MODEL_PROFILE=cheap            # cheap | quality (docs/models.md)
CORS_ORIGINS=["https://..."]
BUILD_SHA=...                  # set by the deploy
DEPLOYED_AT=...                # set by the deploy
DEV_AUTH0_ID=dev|local         # development only
AUTH0_DOMAIN=vitta.eu.auth0.com   # tenant host; set together with AUTH0_AUDIENCE
AUTH0_AUDIENCE=https://api...     # the Auth0 API identifier
DEV_EMAILS=["you@example.com"]   # who sees the inspector in production
```

List values (`CORS_ORIGINS`, `DEV_EMAILS`) are JSON arrays. Leave a key out rather than setting it empty.
`ENV=production` also requires `AUTH0_DOMAIN` and `AUTH0_AUDIENCE`.

### Frontend env vars

```
NEXT_PUBLIC_API_URL=https://api.<project>.<host>
AUTH0_SECRET=...
AUTH0_BASE_URL=https://<project>.vercel.app
AUTH0_ISSUER_BASE_URL=...
AUTH0_CLIENT_ID=...
AUTH0_CLIENT_SECRET=...
```

### Secret management

- **Local dev:** `.env.local` files, **gitignored**. A `.env.example` is checked in with placeholder values.
- **Vercel:** secrets in the Vercel dashboard.
- **Railway:** secrets in the Railway dashboard.
- **Auth0:** secrets in Auth0 dashboard (we just consume the values).
- **No secrets in CI logs.** GitHub Actions secrets used only at runtime, masked in logs.

**Never commit `.env*` files except `.env.example`.** Git pre-commit hook catches this.

---

## CI/CD

**GitHub Actions.** Workflows:

### `ci.yml` — runs on every push and PR
- Backend: lint (ruff), type-check (mypy or pyright), unit tests (pytest), migration smoke test (run all migrations against a fresh Postgres).
- Frontend: lint (eslint), type-check (tsc), build (`next build`).
- Both: dependency vulnerability scan (Dependabot is enough; no separate scanner in v0).

### `deploy-backend.yml` — runs on push to `main`
- Build Docker image, push to Railway / Fly registry.
- Trigger deploy.
- Smoke-test deployed URL (`GET /healthz` returns 200).
- Notify on failure (default: email; Slack later if there's a team).

### `deploy-frontend.yml` — handled by Vercel
- Vercel auto-deploys on push to `main`.
- Preview URLs on PRs.

---

## Database migrations

Alembic, per [01_data_model.md](01_data_model.md):

- Migrations live in `/migrations`.
- Local dev: `alembic upgrade head` before starting backend.
- CI: smoke-test by running all migrations on a clean Postgres.
- Deploy: migrations run automatically at container start (entrypoint script).

**Migration discipline:**
- Never edit a migration that's been deployed. Add a new one.
- Always migration-first, code-change second.
- Migrations should be reversible (`downgrade()` implemented) for v0; relax only when it would require destructive operations.

---

## Logging

Standard structured JSON logging to stdout:

```
{"ts": "2026-05-24T10:23:11Z", "level": "info", "request_id": "...", "user_id": "...", "event": "turn_completed", "duration_ms": 2340, ...}
```

- **Where it goes:** Railway captures stdout → its log viewer. Sufficient for v0.
- **Retention:** Railway's default (days). Don't worry about it in v0.
- **No third-party log aggregator** (Datadog, Honeycomb, etc.) in v0. v0.5+ if needed.

Decision logs (per [07_observability.md](07_observability.md)) are *not* in the application log — they go to Postgres for structured query. Application logs are for ops/errors; decision logs are for agent introspection.

---

## Monitoring / alerting

Minimum bar for v0:

- **Uptime check:** a basic uptime monitor (UptimeRobot free tier or similar) pinging `/healthz` every 5 minutes. Alerts to email.
- **No APM** in v0 (no New Relic, no Datadog).
- **No error tracking service** in v0 (no Sentry). Errors visible in Railway logs.

V0 is small enough that this is enough. Add Sentry the first time something silent breaks in production.

---

## Costs (v0 estimate, monthly)

| Service | Free tier covers v0? | Worst-case paid |
|---|---|---|
| Vercel | Yes | $0 |
| Railway (backend + Postgres) | Yes (~$5 free credit/mo) | $5-10 |
| Qdrant Cloud | Yes (1GB) | $0 |
| Auth0 | Yes (25K MAU) | $0 |
| OpenAI API | No — usage-billed | $5-30 depending on test volume |
| GitHub Actions | Yes (free for public repos; 2000 min/mo for private) | $0 |
| Domain name (optional) | n/a | $10-15/year |

**Realistic v0 monthly cost: ₹500-2500 INR ($5-30 USD).** Mostly OpenAI calls during development.

The biggest cost lever is **categorization caching** (see [05_tools.md](05_tools.md)) — caching deduplicates the most frequent LLM cost driver. Pre-categorizing the mock merchant catalog at seed time eliminates most categorization costs in v0.

---

## Backups

V0 stance: **minimal**.

- **Postgres:** no automated backups in free tier. Mock data is regeneratable. User identity lives in Auth0. Conversations are the only "real" data — losing them would hurt but isn't catastrophic for v0.
- **Decision:** accept the risk in v0. Enable automated backups when going to v0.5 (real user data via statement uploads).
- **Qdrant:** no backups. Memories are regenerable from Messages if absolutely needed (with degraded fidelity).

---

## Local development setup (what a new developer does)

1. Clone repo.
2. `cp .env.example .env.local` in both `backend/` and `frontend/`. Fill in dev values (Auth0 dev tenant, OpenAI key, etc.).
3. `docker-compose up -d` — Postgres + Qdrant come up.
4. In `backend/`: `uv sync`, `alembic upgrade head`, `uv run uvicorn app.main:app --reload`.
5. In `frontend/`: `npm install`, `npm run dev`.
6. Visit `localhost:3000`.

A `make setup` or `./scripts/setup.sh` collapses this to one command. Worth writing once we hit it.

---

## Open questions

- **Single repo or two?** Currently leaning **monorepo** (`/backend`, `/frontend`, `/docs`). Easier for a solo dev; PRs touch both sides cleanly. Trigger to split: when CI for one side starts blocking the other or when team grows.

- **Should we self-host Qdrant on Railway or use Qdrant Cloud?** Cloud is one-click; self-host is one-extra-container. **Default: Cloud** for v0; revisit if costs surprise us.

- **Custom domain?** Optional for v0. *project.vercel.app* is fine. Custom domain is v0.5 polish.

- **`uv` vs Poetry for Python dependency management?** uv is faster and increasingly the default in 2026. **Default: uv.** Trigger to switch: a teammate who only knows Poetry. (Not happening in v0.)

- **Do we need Redis?** Likely no for v0 (no rate-limiter at scale, no background queue). Adds a service. Trigger: first time we want a real job queue or a cross-process cache.

---

## Non-goals

- **No Kubernetes.** Massive overkill.
- **No service mesh, no API gateway.** Direct service-to-service is fine.
- **No multi-region deploys.** Single region (probably US-East or AP-South to be closer to Indian users — TBD at deploy time).
- **No blue/green deploys.** Push-to-deploy is fine at v0 scale.
- **No infra-as-code (Terraform) in v0.** Platform dashboards are the source of truth; document what's clicked. Add IaC if we ever need to recreate from scratch in a hurry — unlikely in v0.
- **No CDN configuration beyond what Vercel provides.**
- **No load testing.** Single-user testing is the v0 bar.
