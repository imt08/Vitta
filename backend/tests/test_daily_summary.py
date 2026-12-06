from datetime import date, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent.model import LocalAgentModel
from app.db.base import Base
from app.db.models import DailySummary, User
from app.domain.clock import IST
from app.seed.service import seed_user
from app.services.daily_summary import daily_summary, day_facts

AS_OF = date(2026, 11, 20)


class ScriptedSummary(LocalAgentModel):
    def __init__(self, text: str) -> None:
        super().__init__(32)
        self.text = text
        self.calls = 0

    async def summarize_day(self, facts):  # type: ignore[no-untyped-def,override]
        self.calls += 1
        from app.agent.schemas import ModelResult

        return ModelResult(self.text)


@pytest.fixture
async def seeded():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        user = User(auth0_id="auth0|summary", email="summary@example.com")
        session.add(user)
        await session.flush()
        await seed_user(session, user.id, "D", seed="summary", as_of=AS_OF)
        await session.commit()
        yield session, user
    await engine.dispose()


EVENING = datetime(2026, 11, 20, 21, 0, tzinfo=IST)
MORNING = datetime(2026, 11, 20, 8, 0, tzinfo=IST)


async def test_evening_covers_today_and_morning_covers_yesterday(seeded) -> None:
    session, user = seeded
    model = LocalAgentModel(32)
    evening = await daily_summary(user.id, session, model, now=EVENING)
    morning = await daily_summary(user.id, session, model, now=MORNING)
    assert (evening.day, evening.label) == (date(2026, 11, 20), "Today")
    assert (morning.day, morning.label) == (date(2026, 11, 19), "Yesterday")
    assert evening.source == "template"  # no model locally: the plain version


async def test_a_grounded_wording_is_used_and_kept_for_the_day(seeded) -> None:
    session, user = seeded
    facts = await day_facts(user.id, session, date(2026, 11, 20), is_today=True)
    if not facts["day_to_day_payments"]:
        pytest.skip("seeded day has no day-to-day spending")
    spent = facts["day_to_day_spent_paise"]
    rupees = f"₹{round(spent / 100):,}"
    model = ScriptedSummary(f"Today you spent {rupees}, about usual.")
    first = await daily_summary(user.id, session, model, now=EVENING)
    second = await daily_summary(user.id, session, model, now=EVENING)
    assert first.source == "model" and first.text == second.text
    assert model.calls == 1  # stored, not rewritten on every visit
    rows = await session.scalar(select(func.count()).select_from(DailySummary))
    assert rows == 1


async def test_a_wording_with_an_invented_amount_falls_back_to_the_template(seeded) -> None:
    session, user = seeded
    facts = await day_facts(user.id, session, date(2026, 11, 20), is_today=True)
    if not facts["day_to_day_payments"]:
        pytest.skip("seeded day has no day-to-day spending")
    model = ScriptedSummary("Today you spent ₹98,765, a big day.")
    summary = await daily_summary(user.id, session, model, now=EVENING)
    assert summary.source == "template"
    assert "98,765" not in summary.text


async def test_quiet_days_skip_the_model(seeded) -> None:
    session, user = seeded
    model = ScriptedSummary("anything")
    # Find a day in the seeded data with no day-to-day spending, if there is one.
    for day in range(1, 20):
        facts = await day_facts(user.id, session, date(2026, 11, day), is_today=False)
        if facts["day_to_day_payments"] == 0:
            now = datetime(2026, 11, day + 1, 8, 0, tzinfo=IST)
            summary = await daily_summary(user.id, session, model, now=now)
            assert summary.source == "template" and "quiet" in summary.text
            assert model.calls == 0
            return
    pytest.skip("no quiet day in the seeded month")
