from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agent.graph import AgentGraphRunner
from app.agent.model import LocalAgentModel, OpenAIAgentModel
from app.api.analysis import router as analysis_router
from app.api.auth import router as auth_router
from app.api.conversations import router as conversations_router
from app.api.dashboard import router as dashboard_router
from app.api.errors import APIError
from app.api.glance import router as glance_router
from app.api.meta import router as meta_router
from app.api.plan import router as plan_router
from app.api.profile import router as profile_router
from app.api.protection import router as protection_router
from app.api.summary import router as summary_router
from app.api.transactions import router as transactions_router
from app.api.wealth import router as wealth_router
from app.auth.tokens import TokenVerifier
from app.config import APP_NAME, TUNING, Settings, Tuning, get_settings
from app.db.session import Database
from app.memory.vector_store import QdrantMemoryStore


def create_app(settings: Settings | None = None, tuning: Tuning = TUNING) -> FastAPI:
    resolved_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = resolved_settings
        app.state.tuning = tuning
        app.state.turn_tasks = set()  # streamed turns still running
        app.state.database = Database(resolved_settings.database_url)
        headers = (
            {"api-key": qdrant_key} if (qdrant_key := resolved_settings.qdrant_key()) else None
        )
        app.state.http_client = httpx.AsyncClient(timeout=3.0, headers=headers)
        # Separate from the Qdrant client, which carries the Qdrant API key on every request.
        app.state.auth_http_client = httpx.AsyncClient(timeout=5.0)
        app.state.token_verifier = (
            TokenVerifier(
                resolved_settings.auth0_domain,
                resolved_settings.auth0_audience,
                app.state.auth_http_client,
            )
            if resolved_settings.auth0_domain and resolved_settings.auth0_audience
            else None
        )
        openai_key = resolved_settings.openai_key()
        app.state.agent_model = (
            OpenAIAgentModel(
                openai_key,
                resolved_settings.heavy_model,
                resolved_settings.fast_model,
                tuning.embedding_model,
                tuning.embedding_dimensions,
                tuning.llm_timeout_seconds,
                tuning.llm_max_retries,
                prompt_version=tuning.prompt_version,
            )
            if openai_key
            else LocalAgentModel(tuning.embedding_dimensions)
        )
        app.state.memory_store = QdrantMemoryStore(
            app.state.http_client,
            resolved_settings.qdrant_url,
            tuning.memory_collection,
            tuning.embedding_dimensions,
        )
        app.state.agent_runner = AgentGraphRunner(
            app.state.agent_model,
            app.state.memory_store,
            tuning.memory_top_k,
            tuning.memory_duplicate_threshold,
        )
        try:
            yield
        finally:
            await app.state.agent_model.close()
            await app.state.http_client.aclose()
            await app.state.auth_http_client.aclose()
            await app.state.database.close()

    app = FastAPI(title=APP_NAME, version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(APIError)
    async def api_error_handler(_request: Request, exc: APIError) -> JSONResponse:
        error: dict[str, object] = {"code": exc.code, "message": exc.message}
        if exc.details is not None:
            error["details"] = exc.details
        return JSONResponse(status_code=exc.status_code, content={"error": error})

    app.include_router(meta_router, prefix="/v1")
    app.include_router(auth_router, prefix="/v1")
    app.include_router(conversations_router, prefix="/v1")
    app.include_router(glance_router, prefix="/v1")
    app.include_router(dashboard_router, prefix="/v1")
    app.include_router(analysis_router, prefix="/v1")
    app.include_router(plan_router, prefix="/v1")
    app.include_router(wealth_router, prefix="/v1")
    app.include_router(protection_router, prefix="/v1")
    app.include_router(profile_router, prefix="/v1")
    app.include_router(summary_router, prefix="/v1")
    app.include_router(transactions_router, prefix="/v1")
    return app


app = create_app()
