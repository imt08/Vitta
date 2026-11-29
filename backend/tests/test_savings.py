import math
from datetime import UTC, date, datetime

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models import Goal, User
from app.domain.enums import DataSource
from app.seed.service import seed_user
from app.services.glance import build_glance
from app.tools.budget import budget_report
from app.tools.savings import goal_terms, savings_plan, set_savings_target
from app.tools.schemas import SetSavingsTargetInput

AS_OF = date(2026, 11, 20)


@pytest.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _seeded(session_factory, code: str):  # type: ignore[no-untyped-def]
    session = session_factory()
    user = User(auth0_id=f"auth0|savings-{code}", email=f"savings-{code}@example.com")
    session.add(user)
    await session.flush()
    await seed_user(session, user.id, code, seed="savings", as_of=AS_OF)
    await session.commit()
    return session, user


@pytest.mark.parametrize(
    ("description", "terms"),
    [
        ("Europe trip", {"europe", "trip"}),
        ("House fund", {"house"}),
        ("Save ₹2 lakh for my MS abroad", {"abroad"}),
        ("emergency savings fund", {"emergency"}),
    ],
)
def test_goal_terms_keep_the_words_that_name_the_goal(description: str, terms: set[str]) -> None:
    assert goal_terms(description) == terms


async def test_progress_comes_from_matched_transfers_since_the_goal_was_set(
    session_factory,
) -> None:
    session, user = await _seeded(session_factory, "E")
    async with session:
        plan = await savings_plan(user.id, None, session, as_of=AS_OF)
    [goal] = plan.goals
    # Set four months ago (July); ₹25,000 on the 3rd of Jul, Aug, Sep, Oct and Nov.
    assert goal.saved_paise == 5 * 2_500_000
    assert goal.recent_monthly_paise == 2_500_000  # Aug, Sep, Oct
    assert goal.remaining_paise == 30_000_000 - goal.saved_paise
    assert goal.needed_per_month_paise == math.ceil(goal.remaining_paise / goal.months_left)
    assert goal.status == "on_track"
    assert plan.saved_this_month_paise >= 2_500_000  # the RD and the SIP both count as saving


async def test_transfers_before_a_goal_was_set_do_not_count(session_factory) -> None:
    session, user = await _seeded(session_factory, "E")
    async with session:
        session.add(
            Goal(
                user_id=user.id,
                description="Europe trip, second one",
                target_amount_paise=10_000_000,
                target_date=date(2027, 6, 30),
                progress_amount_paise=500_000,  # what they said they already had
                source=DataSource.USER_STATED,
                created_at=datetime(2026, 11, 19, tzinfo=UTC),
            )
        )
        await session.flush()
        plan = await savings_plan(user.id, None, session, as_of=AS_OF)
    later = next(g for g in plan.goals if g.description.endswith("second one"))
    assert later.saved_paise == 500_000
    assert later.status == "behind"


async def test_a_saved_target_is_used_by_budgets_and_safe_to_spend(session_factory) -> None:
    session, user = await _seeded(session_factory, "D")
    async with session:
        before = await savings_plan(user.id, None, session, as_of=AS_OF)
        assert before.target_source == "suggested"
        plan = await set_savings_target(
            user.id, SetSavingsTargetInput(amount_rupees=15000), session, as_of=AS_OF
        )
        assert (plan.monthly_target_paise, plan.target_source) == (1_500_000, "user")

        budget = await budget_report(user.id, None, session, as_of=AS_OF)
        assert budget.savings_set_aside_paise == 1_500_000
        glance = await build_glance(user.id, session, as_of=AS_OF)
        assert "₹15,000" in glance.safe_to_spend.set_aside_rule
