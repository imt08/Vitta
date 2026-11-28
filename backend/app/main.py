from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agent.graph import AgentGraphRunner
from app.agent.model import LocalAgentModel, OpenAIAgentModel
from app.api.conversations import router as conversations_router
from app.api.errors import APIError
from app.api.meta import router as meta_router
from app.config import Settings, get_settings
from app.db.session import Database
from app.memory.vector_store import QdrantMemoryStore


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = resolved_settings
        app.state.database = Database(resolved_settings.database_url)
        headers = (
            {"api-key": resolved_settings.qdrant_api_key}
            if resolved_settings.qdrant_api_key
            else None
        )
        app.state.http_client = httpx.AsyncClient(timeout=3.0, headers=headers)
        app.state.agent_model = (
            OpenAIAgentModel(
                resolved_settings.openai_api_key,
                resolved_settings.heavy_model,
                resolved_settings.fast_model,
                resolved_settings.embedding_model,
                resolved_settings.embedding_dimensions,
                resolved_settings.llm_timeout_seconds,
                resolved_settings.llm_max_retries,
                prompt_version=resolved_settings.prompt_version,
            )
            if resolved_settings.openai_api_key
            else LocalAgentModel(resolved_settings.embedding_dimensions)
        )
        app.state.memory_store = QdrantMemoryStore(
            app.state.http_client,
            resolved_settings.qdrant_url,
            resolved_settings.memory_collection,
            resolved_settings.embedding_dimensions,
        )
        app.state.agent_runner = AgentGraphRunner(
            app.state.agent_model,
            app.state.memory_store,
            resolved_settings.memory_top_k,
            resolved_settings.memory_duplicate_threshold,
        )
        try:
            yield
        finally:
            await app.state.agent_model.close()
            await app.state.http_client.aclose()
            await app.state.database.close()

    app = FastAPI(title=resolved_settings.app_name, version="0.1.0", lifespan=lifespan)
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
    app.include_router(conversations_router, prefix="/v1")
    return app


app = create_app()
