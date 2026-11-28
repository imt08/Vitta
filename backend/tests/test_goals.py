import uuid
from collections.abc import AsyncIterator
from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.agent.model import LocalAgentModel, fill_missing_goal_fields
from app.agent.schemas import ExtractionContext, GoalAction, GoalCandidate, MemoryExtraction
from app.db.base import Base
from app.db.models import User
from app.repositories.goals import GoalRepository
from app.services.goals import apply_goal_candidates, validated_amount_paise, validated_date

TODAY = date(2026, 11, 26)


async def _goal(
    message: str, active: list[dict[str, object]] | None = None
) -> GoalCandidate | None:
    context = ExtractionContext(today=TODAY, active_goals=active or [])
    result = await LocalAgentModel(32).extract_memories(message, context)
    return result.value.goals[0] if result.value.goals else None


@pytest.mark.parametrize(
    ("message", "description", "rupees", "target"),
    [
        (
            "I'm saving ₹2 lakh for a Europe trip by October 2027.",
            "europe trip",
            200000,
            "2027-10-31",
        ),
        (
            "Let's say I want to cut that in half AND put aside ₹30,000 for my house fund this "
            "month — is that realistic?",
            "house fund",
            30000,
            "2026-11-30",
        ),
        # The 25th has already passed this month, so it means next month.
        (
            "I'm going to put ₹30,000 into my house fund on the 25th.",
            "house fund",
            30000,
            "2026-12-25",
        ),
        ("Saving 50k for a new bike by March", "new bike", 50000, "2027-03-31"),
        ("I want to set aside ₹10,000 for an emergency fund", "emergency fund", 10000, None),
    ],
)
async def test_local_model_detects_goals(
    message: str, description: str, rupees: int, target: str | None
) -> None:
    goal = await _goal(message)
    assert goal is not None
    assert (goal.description, goal.target_amount_rupees, goal.target_date) == (
        description,
        rupees,
        target,
    )
    assert goal.action == GoalAction.CREATE


@pytest.mark.parametrize(
    "message",
    [
        "Can I afford a ₹25,000 purchase this month?",
        "I prefer to keep at least ₹50,000 in savings as a buffer.",
        "Help me figure out how much I can realistically save this month.",
        "Where did my money go last month?",
    ],
)
async def test_local_model_ignores_non_goals(message: str) -> None:
    assert await _goal(message) is None


async def test_local_model_updates_a_matching_goal() -> None:
    existing = {"id": str(uuid.uuid4()), "description": "house fund"}
    goal = await _goal(
        "Remind me to transfer the ₹30,000 to my house fund on the 28th.", [existing]
    )
    assert goal is not None
    assert goal.action == GoalAction.UPDATE
    assert goal.matches_goal_id == existing["id"]
    assert goal.target_date == "2026-11-28"


def test_amount_and_date_validation() -> None:
    assert validated_amount_paise(30000) == 3_000_000
    assert validated_amount_paise(0) is None
    assert validated_amount_paise(-5) is None
    assert validated_amount_paise(10**12) is None
    assert validated_amount_paise(None) is None
    assert validated_date("2027-10-31", TODAY) == date(2027, 10, 31)
    assert validated_date("2025-01-01", TODAY) is None  # in the past
    assert validated_date("2200-01-01", TODAY) is None  # absurdly far
    assert validated_date("October 2027", TODAY) is None  # not ISO
    assert validated_date(None, TODAY) is None


@pytest.fixture
async def session_and_users() -> AsyncIterator[tuple[AsyncSession, User, User]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        user = User(auth0_id="dev|goals", email="goals@example.com")
        other = User(auth0_id="dev|goals-other", email="goals-other@example.com")
        session.add_all([user, other])
        await session.flush()
        yield session, user, other
    await engine.dispose()


def _candidate(
    description: str,
    rupees: int | None = None,
    target: str | None = None,
    action: GoalAction = GoalAction.CREATE,
    matches: str | None = None,
) -> GoalCandidate:
    return GoalCandidate(
        description=description,
        target_amount_rupees=rupees,
        target_date=target,
        action=action,
        matches_goal_id=matches,
    )


async def test_apply_creates_converts_and_never_duplicates(
    session_and_users: tuple[AsyncSession, User, User],
) -> None:
    session, user, _ = session_and_users
    repository = GoalRepository(session, user.id)

    [created] = await apply_goal_candidates(
        repository, [_candidate("my house fund", 30000, "2026-11-30")], TODAY
    )
    assert created.action == "created"
    assert created.goal.target_amount_paise == 3_000_000

    # The model said "create" again for the same goal: it must update, not duplicate.
    [again] = await apply_goal_candidates(
        repository, [_candidate("House Fund", None, "2026-12-25")], TODAY
    )
    assert again.action == "updated"
    assert again.goal.id == created.goal.id
    assert again.goal.target_amount_paise == 3_000_000  # unstated amount left alone
    assert again.goal.target_date == date(2026, 12, 25)
    assert len(await repository.list_active()) == 1


async def test_apply_drops_invalid_fields_and_reports_them(
    session_and_users: tuple[AsyncSession, User, User],
) -> None:
    session, user, _ = session_and_users
    [result] = await apply_goal_candidates(
        GoalRepository(session, user.id), [_candidate("car", -100, "2020-01-01")], TODAY
    )
    assert result.goal.target_amount_paise is None
    assert result.goal.target_date is None
    assert result.dropped == ["target_amount_rupees=-100", "target_date=2020-01-01"]


async def test_apply_cannot_update_another_users_goal(
    session_and_users: tuple[AsyncSession, User, User],
) -> None:
    session, user, other = session_and_users
    [theirs] = await apply_goal_candidates(
        GoalRepository(session, other.id), [_candidate("europe trip", 200000)], TODAY
    )
    [mine] = await apply_goal_candidates(
        GoalRepository(session, user.id),
        [_candidate("trip", 1000, action=GoalAction.UPDATE, matches=str(theirs.goal.id))],
        TODAY,
    )
    assert mine.action == "created"
    assert mine.goal.user_id == user.id
    assert theirs.goal.target_amount_paise == 20_000_000


def test_missing_goal_date_is_filled_from_the_message() -> None:
    extraction = MemoryExtraction(goals=[_candidate("house fund", 30000, None)])
    filled = fill_missing_goal_fields(
        extraction, "I'm going to put ₹30,000 into my house fund on the 25th.", TODAY
    )
    assert filled.goals[0].target_date == "2026-12-25"  # the 25th has passed on Nov 26


def test_model_supplied_dates_and_dateless_messages_are_left_alone() -> None:
    dated = MemoryExtraction(goals=[_candidate("trip", 200000, "2027-10-31")])
    assert fill_missing_goal_fields(dated, "Europe trip by March", TODAY) == dated
    undated = MemoryExtraction(goals=[_candidate("emergency fund", 100000, None)])
    assert fill_missing_goal_fields(undated, "Build an emergency fund", TODAY) == undated


def test_missing_goal_amount_is_filled_from_the_message() -> None:
    extraction = MemoryExtraction(goals=[_candidate("house fund", None, "2026-12-25")])
    filled = fill_missing_goal_fields(
        extraction, "I'm going to put ₹30,000 into my house fund on the 25th.", TODAY
    )
    assert filled.goals[0].target_amount_rupees == 30000


def test_ambiguous_amounts_are_not_guessed() -> None:
    # Two different amounts and no goal phrase: code can't tell which one the goal is.
    extraction = MemoryExtraction(goals=[_candidate("emergency fund", None, None)])
    message = "My rent is ₹35,000 and I spend about ₹8,000 on food; I want an emergency fund."
    assert fill_missing_goal_fields(extraction, message, TODAY) == extraction
