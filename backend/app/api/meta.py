from typing import Literal

import httpx
from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import text

router = APIRouter(tags=["meta"])


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    db: Literal["ok", "error"]
    qdrant: Literal["ok", "error"]


class VersionResponse(BaseModel):
    sha: str
    deployed_at: str | None
    prompt_version: str


@router.get("/healthz", response_model=HealthResponse)
async def health(request: Request, response: Response) -> HealthResponse:
    db_status: Literal["ok", "error"] = "ok"
    qdrant_status: Literal["ok", "error"] = "ok"

    try:
        async with request.app.state.database.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception:
        db_status = "error"

    try:
        qdrant_response = await request.app.state.http_client.get(
            f"{request.app.state.settings.qdrant_url}/healthz"
        )
        qdrant_response.raise_for_status()
    except (httpx.HTTPError, ValueError):
        qdrant_status = "error"

    overall: Literal["ok", "degraded"] = "ok" if db_status == qdrant_status == "ok" else "degraded"
    if overall == "degraded":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthResponse(status=overall, db=db_status, qdrant=qdrant_status)


@router.get("/version", response_model=VersionResponse)
async def version(request: Request) -> VersionResponse:
    settings = request.app.state.settings
    return VersionResponse(
        sha=settings.build_sha,
        deployed_at=settings.deployed_at,
        prompt_version=request.app.state.tuning.prompt_version,
    )
