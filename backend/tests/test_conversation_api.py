import uuid
from datetime import date

import httpx
import openai
import pytest
from httpx2 import ASGITransport, AsyncClient

from app.agent.graph import AgentGraphRunner
from app.config import TUNING, Settings
from app.db.base import Base
from app.db.models import User
from app.main import create_app
from app.seed.service import seed_user
from tests.test_reliability import FailingModel


async def test_conversation_api_runs_turn_and_exposes_decision_log() -> None:
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        qdrant_url="http://127.0.0.1:1",
        dev_auth0_id="dev|api-test",
    )
    app = create_app(settings, TUNING.model_copy(update={"embedding_dimensions": 32}))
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
            chart = turn.json()["assistant_message"]["metadata"]["chart"]
            assert chart["kind"] == "flow"
            assert chart["rows"][-1]["role"] == "result"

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

            listed = await client.get(
                "/v1/decision-logs", params={"conversation_id": conversation_id}
            )
            assert listed.status_code == 200
            groups = listed.json()["groups"]
            # Newest first: the affordability turn, then the cold-start opener.
            assert [g["cold_start"] for g in groups] == [False, True]
            latest = groups[0]
            assert latest["turn_id"] == turn.json()["turn_id"]
            assert latest["message_preview"] == "Can I afford ₹25,000?"
            assert latest["response_preview"]
            assert latest["status"] == "completed"
            assert latest["has_errors"] is False
            assert latest["duration_ms"] is not None
            assert groups[1]["message_preview"] is None

            limited = await client.get(
                "/v1/decision-logs", params={"conversation_id": conversation_id, "limit": 1}
            )
            assert len(limited.json()["groups"]) == 1
            missing = await client.get(
                "/v1/decision-logs", params={"conversation_id": str(uuid.uuid4())}
            )
            assert missing.status_code == 404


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


@pytest.mark.parametrize(
    ("failure", "delay", "turn_limit", "status", "code"),
    [
        # Building a turn's context (the financial profile) takes a few hundred milliseconds.
        # The limit must outlast it, so the timeout lands while the model is "thinking": on
        # the in-memory test database, cancelling mid-query loses the database itself.
        ("outage", 0.0, 10.0, 503, "agent_unavailable"),
        (None, 6.0, 2.0, 504, "turn_timeout"),
    ],
)
async def test_turn_failures_become_honest_api_errors(
    failure: str | None, delay: float, turn_limit: float, status: int, code: str
) -> None:
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        qdrant_url="http://127.0.0.1:1",
        dev_auth0_id="dev|api-failures",
    )
    tuning = TUNING.model_copy(
        update={"embedding_dimensions": 32, "turn_timeout_seconds": turn_limit}
    )
    app = create_app(settings, tuning)
    async with app.router.lifespan_context(app):
        async with app.state.database.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with app.state.database.session_factory() as session:
            user = User(auth0_id="dev|api-failures", email="api-failures@example.com")
            session.add(user)
            await session.flush()
            await seed_user(session, user.id, "A", seed="api-failures", as_of=date.today())
            await session.commit()
        error = (
            openai.APIConnectionError(request=httpx.Request("POST", "https://api.openai.com"))
            if failure
            else None
        )
        app.state.agent_runner = AgentGraphRunner(
            FailingModel(error, delay), app.state.memory_store
        )

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            created = await client.post("/v1/conversations")
            response = await client.post(
                f"/v1/conversations/{created.json()['conversation_id']}/turn",
                headers={"Idempotency-Key": str(uuid.uuid4())},
                json={"content": "Can I afford ₹500?"},
            )
            listed = await client.get(
                "/v1/decision-logs",
                params={"conversation_id": created.json()["conversation_id"]},
            )

    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert "try again" in response.json()["error"]["message"].lower()
    failed = listed.json()["groups"][0]
    assert failed["status"] == "failed"
    assert failed["has_errors"] is True
    assert failed["response_preview"] is None
