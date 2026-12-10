"""Step 5 reliability: provider retries, honest outage errors, the turn time limit, India dates."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime

import httpx
import openai
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.agent.graph import AgentGraphRunner
from app.agent.model import LocalAgentModel, OpenAIAgentModel
from app.agent.schemas import IntentKind, ModelResult
from app.db.base import Base
from app.db.models import AgentDecisionLog, AgentTurn, User
from app.domain.clock import IST
from app.domain.enums import AgentTurnStatus
from app.seed.service import seed_user
from app.services.conversations import (
    AgentUnavailableError,
    ConversationService,
    TurnTimeoutError,
)
from evals.run import InMemoryVectorStore, _session_state

EMBEDDING_OK = {
    "object": "list",
    "data": [{"object": "embedding", "index": 0, "embedding": [0.1, 0.2, 0.3]}],
    "model": "text-embedding-3-small",
    "usage": {"prompt_tokens": 3, "total_tokens": 3},
}


def _model_with(responses: list[httpx.Response]) -> tuple[OpenAIAgentModel, list[int]]:
    """An OpenAI model whose HTTP calls get these responses in order; returns a call counter."""
    calls: list[int] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return responses[min(len(calls), len(responses)) - 1]

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    model = OpenAIAgentModel(
        "sk-test", "heavy", "fast", "text-embedding-3-small", 3, http_client=client
    )
    return model, calls


def test_client_has_a_short_timeout_and_one_retry() -> None:
    model = OpenAIAgentModel("sk-test", "heavy", "fast", "embed", 3)
    assert model.client.max_retries == 1
    assert model.client.timeout == 30.0


async def test_a_transient_provider_error_is_retried_once_and_recovers() -> None:
    model, calls = _model_with(
        [
            httpx.Response(503, json={"error": {"message": "busy"}}),
            httpx.Response(200, json=EMBEDDING_OK),
        ]
    )
    assert await model.embed("hello") == [0.1, 0.2, 0.3]
    assert len(calls) == 2


async def test_a_persistent_outage_fails_after_one_retry() -> None:
    model, calls = _model_with([httpx.Response(503, json={"error": {"message": "down"}})])
    with pytest.raises(openai.InternalServerError):
        await model.embed("hello")
    assert len(calls) == 2  # the first try plus exactly one retry


async def test_a_bad_request_is_not_retried() -> None:
    model, calls = _model_with([httpx.Response(400, json={"error": {"message": "bad schema"}})])
    with pytest.raises(openai.BadRequestError):
        await model.embed("hello")
    assert len(calls) == 1


class FailingModel(LocalAgentModel):
    def __init__(self, failure: BaseException | None = None, delay: float = 0.0) -> None:
        super().__init__(64)
        self.failure = failure
        self.delay = delay

    async def synthesize(
        self,
        message: str,
        intent: IntentKind,
        context: dict[str, object],
        tool_results: list[dict[str, object]],
        cold_start: bool,
        on_delta: object = None,
    ) -> ModelResult[str]:
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.failure is not None:
            raise self.failure
        return ModelResult("ok")


# Building a turn's context (the financial profile) takes a few hundred milliseconds. The limit
# must outlast it so the timeout lands while the model is "thinking": on the in-memory test
# database, cancelling mid-query loses the database itself.
SLOW_LIMIT = 2.0


@pytest.fixture
async def seeded() -> AsyncIterator[tuple[AsyncSession, User]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        user = User(auth0_id="dev|reliability", email="reliability@example.com")
        session.add(user)
        await session.flush()
        await seed_user(session, user.id, "A", seed="reliability", as_of=date.today())
        await session.commit()
        yield session, user
    await engine.dispose()


async def _run(
    seeded: tuple[AsyncSession, User], model: LocalAgentModel, turn_limit: float = 60.0
) -> tuple[ConversationService, uuid.UUID]:
    session, user = seeded
    service = ConversationService(
        session, user.id, AgentGraphRunner(model, InMemoryVectorStore()), turn_limit
    )
    conversation = await service.conversations.create()
    await session.commit()
    return service, conversation.id


async def _only_turn(session: AsyncSession) -> AgentTurn:
    return (await session.scalars(select(AgentTurn))).one()


async def test_provider_outage_becomes_an_honest_error_and_a_failed_turn(
    seeded: tuple[AsyncSession, User],
) -> None:
    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    service, conversation_id = await _run(
        seeded, FailingModel(openai.APIConnectionError(request=request))
    )
    with pytest.raises(AgentUnavailableError):
        await service.run_turn(conversation_id, "Can I afford ₹500?", idempotency_key=uuid.uuid4())

    turn = await _only_turn(seeded[0])
    assert turn.status == AgentTurnStatus.FAILED
    assert turn.error_code == "APIConnectionError"


async def test_a_slow_turn_is_cut_off_and_marked_failed(
    seeded: tuple[AsyncSession, User],
) -> None:
    service, conversation_id = await _run(seeded, FailingModel(delay=6.0), turn_limit=SLOW_LIMIT)
    with pytest.raises(TurnTimeoutError):
        await service.run_turn(conversation_id, "Can I afford ₹500?", idempotency_key=uuid.uuid4())

    session = seeded[0]
    turn = await _only_turn(session)
    assert turn.status == AgentTurnStatus.FAILED
    end = (
        await session.scalars(
            select(AgentDecisionLog).where(AgentDecisionLog.event_kind == "turn_end")
        )
    ).one()
    assert "TimeoutError" in str(end.payload["error"])


async def test_other_errors_are_not_disguised_as_outages(
    seeded: tuple[AsyncSession, User],
) -> None:
    service, conversation_id = await _run(seeded, FailingModel(RuntimeError("bug")))
    with pytest.raises(RuntimeError):
        await service.run_turn(conversation_id, "Can I afford ₹500?", idempotency_key=uuid.uuid4())


def test_india_date_rolls_over_at_indian_midnight() -> None:
    # 19:00 UTC on 30 Nov is already 00:30 on 1 Dec in India.
    late_utc = datetime(2026, 11, 30, 19, 0, tzinfo=UTC)
    assert late_utc.astimezone(IST).date() == date(2026, 12, 1)


async def test_the_session_keeps_working_after_a_failed_turn(
    seeded: tuple[AsyncSession, User],
) -> None:
    # Regression: after a failed turn the session is rolled back and ORM objects expire; the
    # eval harness then crashed with MissingGreenlet on the next attribute read.
    session, user = seeded
    user_id = user.id
    service, conversation_id = await _run(seeded, FailingModel(delay=6.0), turn_limit=SLOW_LIMIT)
    with pytest.raises(TurnTimeoutError):
        await service.run_turn(conversation_id, "Can I afford ₹500?", idempotency_key=uuid.uuid4())

    await session.rollback()  # what the harness does after any failed turn
    assert (await _session_state(session, user_id)).active_goals == 0
    healthy = ConversationService(
        session, user_id, AgentGraphRunner(LocalAgentModel(64), InMemoryVectorStore())
    )
    result = await healthy.run_turn(
        conversation_id, "Can I afford ₹500?", idempotency_key=uuid.uuid4()
    )
    assert result.turn.status == AgentTurnStatus.COMPLETED
