import json
import uuid
from datetime import date

import httpx
import openai
import pytest
from httpx2 import ASGITransport, AsyncClient

from app.agent.graph import AgentGraphRunner
from app.agent.presentation import readable_dates, to_plain_text
from app.agent.streaming import StreamCleaner
from app.config import TUNING, Settings
from app.db.base import Base
from app.db.models import User
from app.main import create_app
from app.seed.service import seed_user
from tests.test_reliability import FailingModel

TODAY = date(2026, 11, 28)


def _saved(text: str) -> str:
    plain, _ = to_plain_text(text)
    return readable_dates(plain, TODAY)


@pytest.mark.parametrize(
    "chunks",
    [
        ["It's **doa", "ble**, but tight: ₹4,0", "51 left."],
        ["Your transfer is due on 2026-1", "2-25, and the trip is 2027-10-01", "."],
        ["Two things:\n", "- food delivery\n", "- a ₹299 app"],
        ["Plain text with nothing to clean, ", "streamed in ", "three parts."],
    ],
)
def test_streamed_text_matches_the_saved_reply_and_never_shows_markup(chunks: list[str]) -> None:
    cleaner = StreamCleaner(TODAY)
    shown = [cleaner.feed(chunk) for chunk in chunks] + [cleaner.flush()]
    streamed = "".join(shown)
    assert streamed == _saved("".join(chunks))
    assert "**" not in streamed
    assert "2026-" not in streamed


def _events(body: str) -> list[dict[str, object]]:
    events = []
    for block in body.strip().split("\n\n"):
        data = next(line for line in block.splitlines() if line.startswith("data: "))
        events.append(json.loads(data.removeprefix("data: ")))
    return events


async def _app_with_user(auth0_id: str):  # type: ignore[no-untyped-def]
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        qdrant_url="http://127.0.0.1:1",
        dev_auth0_id=auth0_id,
    )
    return create_app(settings, TUNING.model_copy(update={"embedding_dimensions": 32}))


async def _seed(app, auth0_id: str) -> None:  # type: ignore[no-untyped-def]
    async with app.state.database.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with app.state.database.session_factory() as session:
        user = User(auth0_id=auth0_id, email=f"{auth0_id.replace('|', '-')}@example.com")
        session.add(user)
        await session.flush()
        await seed_user(session, user.id, "A", seed="stream", as_of=date.today())
        await session.commit()


async def test_streamed_turn_sends_progress_text_chart_then_the_saved_turn() -> None:
    app = await _app_with_user("dev|stream")
    async with app.router.lifespan_context(app):
        await _seed(app, "dev|stream")
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            conversation_id = (await client.post("/v1/conversations")).json()["conversation_id"]
            key = str(uuid.uuid4())
            response = await client.post(
                f"/v1/conversations/{conversation_id}/turn/stream",
                headers={"Idempotency-Key": key},
                json={"content": "Can I afford ₹25,000?"},
            )
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            events = _events(response.text)

            kinds = [e["type"] for e in events]
            assert kinds[-1] == "done"
            assert "status" in kinds and "delta" in kinds and "chart" in kinds
            assert kinds.index("status") < kinds.index("delta")
            done = events[-1]
            streamed = "".join(str(e["text"]) for e in events if e["type"] == "delta")
            assert streamed == done["assistant_message"]["content"]  # type: ignore[index]
            chart = next(e["chart"] for e in events if e["type"] == "chart")
            assert done["assistant_message"]["metadata"]["chart"] == chart  # type: ignore[index]

            # The turn was saved like any other: it's in the history and replays by key.
            history = await client.get(f"/v1/conversations/{conversation_id}")
            assert history.json()["messages"][-1]["content"] == streamed
            replay = await client.post(
                f"/v1/conversations/{conversation_id}/turn/stream",
                headers={"Idempotency-Key": key},
                json={"content": "Can I afford ₹25,000?"},
            )
            replayed = _events(replay.text)
            assert replayed[-1]["type"] == "done" and replayed[-1]["replayed"] is True

            missing = await client.post(
                f"/v1/conversations/{uuid.uuid4()}/turn/stream",
                headers={"Idempotency-Key": str(uuid.uuid4())},
                json={"content": "hello"},
            )
            assert missing.status_code == 404


async def test_a_failed_streamed_turn_ends_with_an_honest_error_event() -> None:
    app = await _app_with_user("dev|stream-fail")
    async with app.router.lifespan_context(app):
        await _seed(app, "dev|stream-fail")
        outage = openai.APIConnectionError(request=httpx.Request("POST", "https://api.openai.com"))
        app.state.agent_runner = AgentGraphRunner(FailingModel(outage, 0.0), app.state.memory_store)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            conversation_id = (await client.post("/v1/conversations")).json()["conversation_id"]
            response = await client.post(
                f"/v1/conversations/{conversation_id}/turn/stream",
                headers={"Idempotency-Key": str(uuid.uuid4())},
                json={"content": "Can I afford ₹500?"},
            )
    events = _events(response.text)
    assert events[-1]["type"] == "error"
    assert events[-1]["code"] == "agent_unavailable"
    assert events[-1]["status"] == 503
    assert not any(e["type"] == "done" for e in events)
