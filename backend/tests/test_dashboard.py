import calendar
from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models import User
from app.seed.service import seed_user
from app.services.dashboard import build_dashboard

AS_OF = date(2026, 12, 18)  # a Friday, mid-month


@pytest.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _dashboard(session_factory, code: str):  # type: ignore[no-untyped-def]
    async with session_factory() as session:
        user = User(auth0_id=f"auth0|dash-{code}", email=f"dash-{code}@example.com")
        session.add(user)
        await session.flush()
        await seed_user(session, user.id, code, seed="dash", as_of=AS_OF)
        await session.commit()
        return await build_dashboard(user.id, session, as_of=AS_OF)


@pytest.mark.parametrize("code", list("ABCDE"))
async def test_charts_are_well_formed(session_factory, code: str) -> None:
    dash = await _dashboard(session_factory, code)
    # This week, Monday to Sunday, nothing spent on days still to come.
    assert [p.day for p in dash.week] == [
        AS_OF - timedelta(days=AS_OF.weekday()) + timedelta(days=i) for i in range(7)
    ]
    assert all(p.spent_paise == 0 for p in dash.week if p.day > AS_OF)
    assert dash.week_spent_paise == sum(p.spent_paise for p in dash.week)
    # The month's pace: cumulative so far, nothing after today, ideal ends at the budget.
    assert len(dash.pace) == calendar.monthrange(AS_OF.year, AS_OF.month)[1]
    so_far = [p.spent_paise for p in dash.pace if p.spent_paise is not None]
    assert len(so_far) == AS_OF.day and so_far == sorted(so_far)
    assert so_far[-1] == dash.month_spent_paise
    assert dash.pace[-1].ideal_paise == dash.month_budget_paise
    assert len(dash.recent) == 6
    assert {item.kind for item in dash.big_expenses} <= {"made", "planned"}


async def test_unknown_layers_stay_unknown_on_the_dashboard(session_factory) -> None:
    dash = await _dashboard(session_factory, "B")
    assert dash.money.investments_paise is None and dash.money.investments_basis == "unknown"
    assert dash.money.net_worth_missing == ["investments"]
    assert dash.protection.status == "unknown"
    statuses = {c.key: c.status for c in dash.coverage}
    assert statuses["investments"] == "missing" and statuses["insurance"] == "missing"
    unlocks = {c.key: c.unlock for c in dash.coverage}
    assert unlocks["investments"] and "CAS" in unlocks["investments"]


async def test_the_whole_picture_on_the_dashboard(session_factory) -> None:
    dash = await _dashboard(session_factory, "E")
    assert dash.money.net_worth_missing == [] and (dash.money.net_worth_paise or 0) > 0
    assert dash.protection.status == "gaps" and "10 times" in dash.protection.summary
    assert dash.week_allowance_paise == dash.glance.safe_to_spend.daily_pace_paise * 7
