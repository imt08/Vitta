"""The plan -> execute -> plan loop (03_agent.md): rounds, repeats, limits, search_memories."""

import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import date
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.agent.graph import MAX_TOOL_CALLS, AgentGraphRunner
from app.agent.model import LocalAgentModel
from app.agent.schemas import IntentKind, ModelResult, PlannedToolCall, ToolPlan
from app.db.base import Base
from app.db.models import AgentDecisionLog, User
from app.domain.enums import MemoryKind
from app.memory.service import MemoryService
from app.seed.service import seed_user
from app.services.conversations import ConversationService
from evals.run import InMemoryVectorStore


class ScriptedPlanner(LocalAgentModel):
    """Plans whatever each test scripts, round by round, and records what it was shown."""

    def __init__(self, rounds: list[list[PlannedToolCall]]) -> None:
        super().__init__(64)
        self.rounds = rounds
        self.seen_previous: list[list[dict[str, object]]] = []
        self.synthesis_context: dict[str, object] = {}

    async def plan_tools(
        self,
        message: str,
        intent: IntentKind,
        context: dict[str, object],
        tool_schemas: Sequence[dict[str, Any]],
        previous_results: Sequence[dict[str, object]] = (),
    ) -> ModelResult[ToolPlan]:
        self.seen_previous.append(list(previous_results))
        index = len(self.seen_previous) - 1
        calls = self.rounds[index] if index < len(self.rounds) else []
        return ModelResult(ToolPlan(calls=calls))

    async def synthesize(
        self,
        message: str,
        intent: IntentKind,
        context: dict[str, object],
        tool_results: list[dict[str, object]],
        cold_start: bool,
        on_delta: object = None,
    ) -> ModelResult[str]:
        self.synthesis_context = context
        return ModelResult("Here's what I found. Want more detail?")


def call(name: str, **arguments: object) -> PlannedToolCall:
    return PlannedToolCall(name=name, arguments=arguments)


@pytest.fixture
async def seeded() -> AsyncIterator[tuple[AsyncSession, User, InMemoryVectorStore]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        user = User(auth0_id="dev|loop", email="loop@example.com")
        session.add(user)
        await session.flush()
        await seed_user(session, user.id, "A", seed="loop-tests", as_of=date.today())
        await session.commit()
        yield session, user, InMemoryVectorStore()
    await engine.dispose()


async def _turn(
    seeded: tuple[AsyncSession, User, InMemoryVectorStore], model: ScriptedPlanner
) -> list[AgentDecisionLog]:
    session, user, store = seeded
    service = ConversationService(session, user.id, AgentGraphRunner(model, store))
    conversation = await service.conversations.create()
    await session.commit()
    result = await service.run_turn(
        conversation.id, "Should I buy it?", idempotency_key=uuid.uuid4()
    )
    statement = (
        select(AgentDecisionLog)
        .where(AgentDecisionLog.turn_id == result.turn.id)
        .order_by(AgentDecisionLog.sequence)
    )
    return list((await session.scalars(statement)).all())


def _tools_run(events: list[AgentDecisionLog]) -> list[str]:
    return [str(e.payload["tool_name"]) for e in events if e.event_kind == "tool_call"]


async def test_second_round_sees_first_round_results(
    seeded: tuple[AsyncSession, User, InMemoryVectorStore],
) -> None:
    model = ScriptedPlanner([[call("get_balance")], [call("get_upcoming_bills", horizon_days=30)]])
    events = await _turn(seeded, model)

    assert _tools_run(events) == ["get_balance", "get_upcoming_bills"]
    assert model.seen_previous[0] == []
    assert [item["name"] for item in model.seen_previous[1]] == ["get_balance"]
    assert model.seen_previous[1][0]["result"] is not None  # the actual result, not a summary
    rounds = [e.payload["round"] for e in events if e.event_kind == "tool_plan_decided"]
    assert rounds == [1, 2]


async def test_no_third_round(seeded: tuple[AsyncSession, User, InMemoryVectorStore]) -> None:
    model = ScriptedPlanner(
        [
            [call("get_balance")],
            [call("get_goals")],
            [call("analyze_spending", window="last_month")],
        ]
    )
    events = await _turn(seeded, model)
    assert _tools_run(events) == ["get_balance", "get_goals"]
    assert len(model.seen_previous) == 2


async def test_an_empty_plan_ends_the_loop(
    seeded: tuple[AsyncSession, User, InMemoryVectorStore],
) -> None:
    model = ScriptedPlanner([[]])
    events = await _turn(seeded, model)
    assert _tools_run(events) == []
    assert len(model.seen_previous) == 1


async def test_exact_repeats_are_not_run_again(
    seeded: tuple[AsyncSession, User, InMemoryVectorStore],
) -> None:
    model = ScriptedPlanner(
        [
            [call("get_upcoming_bills", horizon_days=30)],
            [call("get_upcoming_bills", horizon_days=30)],
        ]
    )
    events = await _turn(seeded, model)
    assert _tools_run(events) == ["get_upcoming_bills"]
    second = [e for e in events if e.event_kind == "tool_plan_decided"][1]
    assert second.payload["repeats_dropped"] == 1


async def test_call_limit_is_enforced_logged_and_passed_to_the_reply(
    seeded: tuple[AsyncSession, User, InMemoryVectorStore],
) -> None:
    # One plan is capped at 8 by its schema, so the turn limit bites across rounds: 6 + 4.
    first = [call("get_upcoming_bills", horizon_days=days) for days in range(1, 7)]
    second = [call("get_upcoming_bills", horizon_days=days) for days in range(7, 11)]
    model = ScriptedPlanner([first, second])
    events = await _turn(seeded, model)

    assert len(_tools_run(events)) == MAX_TOOL_CALLS
    [limit] = [e for e in events if e.event_kind == "tool_limit_reached"]
    assert limit.payload["round"] == 2
    assert len(limit.payload["not_run"]) == len(first) + len(second) - MAX_TOOL_CALLS
    assert "limit" in str(model.synthesis_context.get("note", ""))


async def test_search_memories_runs_inside_the_loop(
    seeded: tuple[AsyncSession, User, InMemoryVectorStore],
) -> None:
    session, user, store = seeded
    memories = MemoryService(session, user.id, LocalAgentModel(64), store)
    await memories.write(MemoryKind.COMMITMENT, "Transfer ₹30,000 to the house fund", 0.9, None)

    model = ScriptedPlanner([[call("search_memories", query="house fund", kind="commitment")]])
    events = await _turn(seeded, model)

    [tool_call] = [e for e in events if e.event_kind == "tool_call"]
    assert tool_call.payload["tool_name"] == "search_memories"
    assert tool_call.payload["error"] is None
    assert tool_call.payload["result_summary"] == {"shape": "list", "count": 1}
