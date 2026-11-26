import uuid
from datetime import date

from httpx2 import ASGITransport, AsyncClient

from app.config import Settings
from app.db.base import Base
from app.db.models import User
from app.main import create_app
from app.seed.service import seed_user


async def test_conversation_api_runs_turn_and_exposes_decision_log() -> None:
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        qdrant_url="http://127.0.0.1:1",
        embedding_dimensions=32,
        dev_auth0_id="dev|api-test",
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with app.state.database.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with app.state.database.session_factory() as session:
            user = User(auth0_id="dev|api-test", email="api-test@example.com")
            session.add(user)
            await session.flush()
            await seed_user(session, user.id, "A", seed="api-test", as_of=date.today())
            await session.commit()

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            created = await client.post("/v1/conversations")
            assert created.status_code == 200
            assert created.json()["status"] == "ready"
            conversation_id = created.json()["conversation_id"]

            idempotency_key = str(uuid.uuid4())
            turn = await client.post(
                f"/v1/conversations/{conversation_id}/turn",
                headers={"Idempotency-Key": idempotency_key},
                json={"content": "Can I afford ₹25,000?"},
            )
            assert turn.status_code == 200
            assert turn.json()["replayed"] is False
            assert "comfortable" in turn.json()["assistant_message"]["content"].lower()

            replay = await client.post(
                f"/v1/conversations/{conversation_id}/turn",
                headers={"Idempotency-Key": idempotency_key},
                json={"content": "duplicate submit"},
            )
            assert replay.status_code == 200
            assert replay.json()["replayed"] is True

            logs = await client.get(f"/v1/decision-logs/{turn.json()['turn_id']}")
            assert logs.status_code == 200
            assert logs.json()["events"][-1]["event_kind"] == "turn_end"


async def test_unknown_development_user_gets_standard_error_envelope() -> None:
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        qdrant_url="http://127.0.0.1:1",
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with app.state.database.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            response = await client.get("/v1/conversations")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "user_not_synced"
