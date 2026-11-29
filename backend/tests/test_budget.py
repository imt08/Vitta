from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models import BudgetLine, User
from app.seed.service import seed_user
from app.tools.budget import _status, budget_report, set_budget
from app.tools.schemas import BudgetChange, SetBudgetInput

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
    user = User(auth0_id=f"auth0|budget-{code}", email=f"budget-{code}@example.com")
    session.add(user)
    await session.flush()
    await seed_user(session, user.id, code, seed="budget", as_of=AS_OF)
    await session.commit()
    return session, user


@pytest.mark.parametrize("code", list("ABCDE"))
async def test_proposal_is_built_from_usual_spending_and_explains_itself(
    session_factory, code: str
) -> None:
    session, user = await _seeded(session_factory, code)
    async with session:
        report = await budget_report(user.id, None, session, as_of=AS_OF)
    assert report.status == "proposed"
    assert len(report.lines) >= 4
    assert all(line.budget_paise % 50_000 == 0 for line in report.lines)  # ₹500 steps
    assert all(line.source == "proposed" for line in report.lines)
    assert report.total_budget_paise == sum(line.budget_paise for line in report.lines)
    if report.total_budget_paise > report.room_for_flexible_paise:
        assert report.notes  # a budget that doesn't fit says so
    for line in report.lines:
        # Never more than 20% below what the person usually spends, rounded to ₹500.
        assert line.budget_paise >= line.typical_month_paise * 0.8 - 50_000


async def test_one_off_purchases_do_not_become_the_budget(session_factory) -> None:
    session, user = await _seeded(session_factory, "B")  # a ₹32,000 phone three months ago
    async with session:
        report = await budget_report(user.id, None, session, as_of=AS_OF)
    shopping = next(line for line in report.lines if line.envelope == "shopping")
    assert shopping.budget_paise < 1_000_000  # well under ₹10,000


async def test_setting_one_amount_saves_the_whole_budget(session_factory) -> None:
    session, user = await _seeded(session_factory, "D")
    async with session:
        proposed = await budget_report(user.id, None, session, as_of=AS_OF)
        saved = await set_budget(
            user.id,
            SetBudgetInput(changes=[BudgetChange(envelope="food", amount_rupees=8000)]),
            session,
            as_of=AS_OF,
        )
        assert saved.status == "active"
        food = next(line for line in saved.lines if line.envelope == "food")
        assert (food.budget_paise, food.source) == (800_000, "user")
        others = {
            line.envelope: line.budget_paise for line in saved.lines if line.envelope != "food"
        }
        assert others == {
            line.envelope: line.budget_paise for line in proposed.lines if line.envelope != "food"
        }

        again = await set_budget(
            user.id,
            SetBudgetInput(changes=[BudgetChange(envelope="fun", amount_rupees=1500)]),
            session,
            as_of=AS_OF,
        )
        rows = list(await session.scalars(select(BudgetLine).where(BudgetLine.user_id == user.id)))
        assert len(rows) == len(proposed.lines)  # updated in place, not duplicated
        assert {line.envelope: line.source for line in again.lines}["food"] == "user"


async def test_accepting_the_proposal_saves_it_unchanged(session_factory) -> None:
    session, user = await _seeded(session_factory, "A")
    async with session:
        proposed = await budget_report(user.id, None, session, as_of=AS_OF)
        saved = await set_budget(user.id, SetBudgetInput(), session, as_of=AS_OF)
    assert saved.status == "active"
    assert [line.budget_paise for line in saved.lines] == [
        line.budget_paise for line in proposed.lines
    ]


@pytest.mark.parametrize(
    ("recurring", "everyday", "budget", "elapsed", "expected"),
    [
        (0, 50_000, 100_000, 0.5, "ok"),  # on pace for exactly the budget
        (0, 60_000, 100_000, 0.5, "watch"),  # on pace for 120%
        (0, 101_000, 100_000, 0.9, "over"),
        # A subscription that already landed in full isn't projected forward.
        (64_900, 0, 70_000, 0.3, "ok"),
        (0, 30_000, 100_000, 0.1, "ok"),  # too early in the month to judge the pace
    ],
)
def test_status_projects_only_day_to_day_spending(
    recurring: int, everyday: int, budget: int, elapsed: float, expected: str
) -> None:
    status, _ = _status(recurring, everyday, budget, elapsed)
    assert status == expected
