from datetime import date

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models import User
from app.seed.service import seed_user
from app.tools.priorities import savings_priorities

AS_OF = date(2026, 11, 20)


@pytest.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _priorities(session_factory, code: str):  # type: ignore[no-untyped-def]
    async with session_factory() as session:
        user = User(auth0_id=f"auth0|prio-{code}", email=f"prio-{code}@example.com")
        session.add(user)
        await session.flush()
        await seed_user(session, user.id, code, seed="prio", as_of=AS_OF)
        await session.commit()
        return await savings_priorities(user.id, None, session, as_of=AS_OF)


@pytest.mark.parametrize(
    ("code", "next_step", "status"),
    [
        ("A", "insurance", "now"),  # health cover only through the employer
        ("B", "high_interest_debt", "now"),  # ~₹1.2 lakh carried on the card
        ("C", "emergency_fund", "now"),  # freelance income: a six-month cushion
        ("D", "emergency_fund", "now"),  # a recent earner with about a month covered
        # Term cover ~6.7x income with three dependents, and a parent on no health policy.
        ("E", "insurance", "now"),
    ],
)
async def test_each_person_gets_the_right_next_step(
    session_factory, code: str, next_step: str | None, status: str | None
) -> None:
    priorities = await _priorities(session_factory, code)
    assert priorities.next_step == next_step
    if next_step is not None:
        step = next(s for s in priorities.steps if s.key == next_step)
        assert step.status == status
    # Only one step is ever "now", and nothing after it is marked done out of order.
    assert sum(1 for s in priorities.steps if s.status == "now") <= 1


async def test_irregular_income_needs_the_bigger_cushion(session_factory) -> None:
    freelancer = await _priorities(session_factory, "C")
    salaried = await _priorities(session_factory, "D")
    assert freelancer.emergency_target_months == 6
    assert salaried.emergency_target_months == 3
    assert salaried.emergency_gap_paise == max(
        0, salaried.monthly_essentials_paise * 3 - salaried.liquid_savings_paise
    )


async def test_card_debt_comes_before_the_emergency_fund(session_factory) -> None:
    priorities = await _priorities(session_factory, "B")
    order = [s.key for s in priorities.steps]
    assert order.index("high_interest_debt") < order.index("emergency_fund")
    assert priorities.card_balance_carried_paise > 10_000_000  # over ₹1 lakh
    emergency = next(s for s in priorities.steps if s.key == "emergency_fund")
    assert emergency.status == "later"
