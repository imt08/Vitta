import uuid
from datetime import date

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent.graph import AgentGraphRunner
from app.agent.model import LocalAgentModel
from app.db.base import Base
from app.db.models import AgentDecisionLog, Memory, Message, User
from app.domain.enums import EmbeddingStatus, MemoryKind
from app.memory.service import MemoryService
from app.memory.vector_store import VectorMatch
from app.seed.service import seed_user
from app.services.conversations import ConversationService


class FakeVectorStore:
    def __init__(self) -> None:
        self.points: dict[uuid.UUID, tuple[uuid.UUID, list[float]]] = {}

    async def upsert(
        self,
        memory_id: uuid.UUID,
        user_id: uuid.UUID,
        vector: list[float],
    ) -> str:
        self.points[memory_id] = (user_id, vector)
        return str(memory_id)

    async def search(
        self,
        user_id: uuid.UUID,
        vector: list[float],
        limit: int,
    ) -> list[VectorMatch]:
        matches = [
            VectorMatch(memory_id, sum(a * b for a, b in zip(stored, vector, strict=True)))
            for memory_id, (owner_id, stored) in self.points.items()
            if owner_id == user_id
        ]
        return sorted(matches, key=lambda item: item.score, reverse=True)[:limit]


@pytest.fixture
async def agent_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        user = User(auth0_id="dev|agent", email="agent@example.com")
        other = User(auth0_id="dev|other-agent", email="other-agent@example.com")
        session.add_all([user, other])
        await session.flush()
        await seed_user(session, user.id, "A", seed="agent-tests", as_of=date.today())
        await session.commit()
        yield session, user, other
    await engine.dispose()


async def test_memory_write_is_idempotent_and_tenant_scoped(agent_session) -> None:
    session, user, other = agent_session
    model = LocalAgentModel(32)
    store = FakeVectorStore()
    service = MemoryService(session, user.id, model, store)

    first = await service.write(
        MemoryKind.PREFERENCE,
        "I prefer a ₹50,000 savings buffer",
        0.9,
        None,
    )
    duplicate = await service.write(
        MemoryKind.PREFERENCE,
        "I prefer a ₹50,000 savings buffer",
        0.8,
        None,
    )

    assert duplicate.relation == "duplicate"
    assert duplicate.memory.id == first.memory.id
    assert first.memory.embedding_status == EmbeddingStatus.READY
    assert len(await service.search("savings buffer")) == 1
    assert await MemoryService(session, other.id, model, store).search("savings buffer") == []


async def test_conversation_turns_are_logged_and_idempotent(agent_session) -> None:
    session, user, _ = agent_session
    runner = AgentGraphRunner(LocalAgentModel(32), FakeVectorStore(), memory_top_k=5)
    service = ConversationService(session, user.id, runner)

    conversation_id, opener = await service.create_with_opener()

    assert opener is not None
    assert opener.assistant_message.message_metadata["cold_start"] is True
    assert "weekend" in opener.assistant_message.content.lower()

    key = uuid.uuid4()
    turn = await service.run_turn(
        conversation_id,
        "Can I afford a ₹25,000 purchase?",
        idempotency_key=key,
    )
    replay = await service.run_turn(
        conversation_id,
        "This body is ignored for the same idempotency key",
        idempotency_key=key,
    )

    assert turn.replayed is False
    assert replay.replayed is True
    assert replay.turn.id == turn.turn.id
    assert "comfortable" in turn.assistant_message.content.lower()
    message_count = await session.scalar(
        select(func.count(Message.id)).where(Message.conversation_id == conversation_id)
    )
    assert message_count == 3

    event_kinds = set(
        (
            await session.scalars(
                select(AgentDecisionLog.event_kind).where(AgentDecisionLog.turn_id == turn.turn.id)
            )
        ).all()
    )
    assert {
        "turn_start",
        "intent_classified",
        "context_retrieved",
        "tool_plan_decided",
        "tool_call",
        "memory_extracted",
        "response_synthesized",
        "turn_end",
    } <= event_kinds


async def test_agent_writes_and_retrieves_cross_turn_memory(agent_session) -> None:
    session, user, _ = agent_session
    runner = AgentGraphRunner(LocalAgentModel(32), FakeVectorStore(), memory_top_k=5)
    service = ConversationService(session, user.id, runner)
    conversation_id, _ = await service.create_with_opener()

    await service.run_turn(
        conversation_id,
        "I prefer not to be told what to cut.",
        idempotency_key=uuid.uuid4(),
    )
    recall = await service.run_turn(
        conversation_id,
        "What do you remember about me?",
        idempotency_key=uuid.uuid4(),
    )

    memory = await session.scalar(select(Memory).where(Memory.user_id == user.id))
    assert memory is not None
    assert memory.kind == MemoryKind.PREFERENCE
    assert "not to be told what to cut" in recall.assistant_message.content
