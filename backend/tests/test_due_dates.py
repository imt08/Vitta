"""Commitment due dates: parsed in code, stored, and always in context when due soon."""

import uuid
from collections.abc import AsyncIterator
from datetime import date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.agent.graph import AgentGraphRunner
from app.agent.model import LocalAgentModel, commitment_due_date
from app.db.base import Base
from app.db.models import AgentDecisionLog, Memory, User
from app.domain.clock import today_ist
from app.domain.enums import MemoryKind
from app.seed.service import seed_user
from app.services.conversations import ConversationService
from evals.run import InMemoryVectorStore

TODAY = date(2026, 11, 28)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("I'll transfer ₹5,000 tomorrow", date(2026, 11, 29)),
        ("I'll do it the day after tomorrow", date(2026, 11, 30)),
        ("paying it in 3 days", date(2026, 12, 1)),
        ("I'll pay the card bill today", TODAY),
        ("transfer ₹30,000 on the 25th", date(2026, 12, 25)),  # the 25th has passed
        ("transfer ₹30,000 on the 28th", TODAY),
        ("I'll start a SIP someday", None),
    ],
)
def test_due_date_from_the_users_words(message: str, expected: date | None) -> None:
    assert commitment_due_date(message, "", TODAY) == expected


def test_due_date_falls_back_to_a_plausible_iso_date_in_the_memory() -> None:
    assert commitment_due_date("as planned", "Transfer on 2026-12-05", TODAY) == date(2026, 12, 5)
    assert commitment_due_date("as planned", "Transfer on 2020-01-01", TODAY) is None
    assert commitment_due_date("as planned", "Transfer on 2026-13-45", TODAY) is None


@pytest.fixture
async def seeded() -> AsyncIterator[tuple[AsyncSession, User]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        user = User(auth0_id="dev|due", email="due@example.com")
        session.add(user)
        await session.flush()
        await seed_user(session, user.id, "A", seed="due-dates", as_of=today_ist())
        await session.commit()
        yield session, user
    await engine.dispose()


async def test_a_commitment_due_tomorrow_is_in_the_next_turns_context(
    seeded: tuple[AsyncSession, User],
) -> None:
    session, user = seeded
    service = ConversationService(
        session, user.id, AgentGraphRunner(LocalAgentModel(64), InMemoryVectorStore())
    )
    conversation = await service.conversations.create()
    await session.commit()

    await service.run_turn(
        conversation.id,
        "I'm going to transfer ₹5,000 to my emergency fund tomorrow.",
        idempotency_key=uuid.uuid4(),
    )
    memory = (
        await session.scalars(select(Memory).where(Memory.kind == MemoryKind.COMMITMENT))
    ).one()
    assert memory.due_on == today_ist() + timedelta(days=1)

    # A later, unrelated question still gets the due commitment in context.
    later = await ConversationService(
        session, user.id, AgentGraphRunner(LocalAgentModel(64), InMemoryVectorStore())
    ).run_turn(conversation.id, "Where did my money go last month?", idempotency_key=uuid.uuid4())
    retrieved = (
        await session.scalars(
            select(AgentDecisionLog).where(
                AgentDecisionLog.turn_id == later.turn.id,
                AgentDecisionLog.event_kind == "context_retrieved",
            )
        )
    ).one()
    assert retrieved.payload["commitments_due_ids"] == [str(memory.id)]
