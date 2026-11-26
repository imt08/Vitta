from httpx2 import ASGITransport, AsyncClient

from app.config import Settings
from app.main import create_app


async def test_version_endpoint_reports_build_metadata() -> None:
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        qdrant_url="http://127.0.0.1:1",
        build_sha="test-sha",
        deployed_at="2026-09-14T12:00:00Z",
        prompt_version="v0.test",
    )

    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            response = await client.get("/v1/version")

    assert response.status_code == 200
    assert response.json() == {
        "sha": "test-sha",
        "deployed_at": "2026-09-14T12:00:00Z",
        "prompt_version": "v0.test",
    }


async def test_health_endpoint_is_degraded_when_qdrant_is_unreachable() -> None:
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        qdrant_url="http://127.0.0.1:1",
    )

    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            response = await client.get("/v1/healthz")

    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "db": "ok", "qdrant": "error"}
