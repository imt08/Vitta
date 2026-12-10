from datetime import date, datetime

import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import Settings
from app.db.base import Base
from app.db.models import Transaction, User
from app.domain.clock import IST
from app.main import create_app
from app.seed.service import seed_user
from app.services.analysis import build_analysis
from app.services.dashboard import build_dashboard
from app.services.transactions import TransactionEdit, edit_transaction

AS_OF = date(2026, 12, 10)
AS_OF_NOW = datetime(2026, 12, 10, 18, 0, tzinfo=IST)


@pytest.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _seeded(session, code: str):  # type: ignore[no-untyped-def]
    user = User(auth0_id=f"auth0|an-{code}", email=f"an-{code}@example.com")
    session.add(user)
    await session.flush()
    await seed_user(session, user.id, code, seed="analysis", as_of=AS_OF)
    await session.commit()
    return user.id


@pytest.mark.parametrize("code", list("ABCDE"))
async def test_every_view_is_consistent(session_factory, code: str) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session, code)
        a = await build_analysis(user_id, session, as_of=AS_OF, period=12)
    assert len(a.months) == 12 and a.months[-1].partial and not a.months[-2].partial
    assert a.months[-1].savings_rate is None  # a month in progress has no savings rate
    for i, month in enumerate(a.months):
        if month.spending_paise is None:
            continue
        # Fixed and flexible add up to the month's spending, and so do the categories.
        assert month.fixed_paise + month.flexible_paise == month.spending_paise
        assert sum(c.by_month[i] for c in a.categories) == month.spending_paise
    assert [c.total_paise for c in a.categories] == sorted(
        (c.total_paise for c in a.categories), reverse=True
    )
    # The calendar covers every day of the period, and weekdays are Monday to Sunday.
    assert a.calendar[0].day == date(2026, 1, 1) and a.calendar[-1].day == AS_OF
    assert len(a.calendar) == (AS_OF - date(2026, 1, 1)).days + 1
    assert [w.weekday for w in a.weekdays] == list(range(7))
    assert len(a.merchants) <= 10
    assert all(r.count >= 1 and r.typical_paise > 0 for r in a.recurring)
    assert a.review is not None and a.review.month == date(2026, 11, 1)
    assert a.review.highlights


async def test_a_shorter_period_is_the_tail_of_the_longer(session_factory) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session, "A")
        year = await build_analysis(user_id, session, as_of=AS_OF, period=12)
        quarter = await build_analysis(user_id, session, as_of=AS_OF, period=3)
    assert [m.month for m in quarter.months] == [m.month for m in year.months[-3:]]
    assert quarter.months == year.months[-3:]
    assert quarter.calendar[0].day == date(2026, 10, 1)


async def test_a_card_carried_month_to_month_shows_part_payments_and_interest(
    session_factory,
) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session, "B")
        a = await build_analysis(user_id, session, as_of=AS_OF, period=6)
    settled = [c for c in a.card if c.paid_status != "pending"]
    assert settled and all(c.paid_status == "part" for c in settled)
    assert any(c.interest_paise > 0 for c in settled)
    assert all(c.utilisation and c.utilisation > 0.5 for c in settled)
    # Spending more than came in is said plainly, not as a negative percentage.
    assert a.review is not None
    assert not any("-" in line.split("%")[0] for line in a.review.highlights if "%" in line)
    assert all("interest" not in line for line in a.review.highlights if "rose to" in line)


async def test_unknown_layers_stay_unknown(session_factory) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session, "B")
        a = await build_analysis(user_id, session, as_of=AS_OF)
    parts = dict(a.net_worth_parts)
    assert parts["Investments"] is None  # B hasn't shared investments: unknown, not ₹0
    assert parts["Bank accounts"] is not None


async def test_labels_keep_their_acronyms(session_factory) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session, "B")
        a = await build_analysis(user_id, session, as_of=AS_OF)
    labels = {c.key: c.label for c in a.categories}
    assert labels["loan_emi"] == "Loan EMI"
    assert labels["card_interest_fees"] == "Credit card interest and GST"


async def test_an_excluded_transaction_leaves_the_analysis_and_the_dashboard_alike(
    session_factory,
) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session, "A")
        before = await build_analysis(user_id, session, as_of=AS_OF, period=3)
        row = await session.scalar(
            select(Transaction)
            .where(Transaction.user_id == user_id, Transaction.category == "food_delivery")
            .order_by(Transaction.occurred_at.desc())
        )
        assert row is not None
        await edit_transaction(
            user_id, row.id, TransactionEdit(excluded=True), session, now=AS_OF_NOW
        )
        after = await build_analysis(user_id, session, as_of=AS_OF, period=3)
        dash = await build_dashboard(user_id, session, as_of=AS_OF)
    month_i = [m.month for m in after.months].index(
        row.occurred_at.astimezone(IST).date().replace(day=1)
    )
    assert (
        after.months[month_i].spending_paise
        == before.months[month_i].spending_paise + row.amount_paise
    )
    if month_i == len(after.months) - 1:
        assert dash.month_spent_paise == after.months[-1].flexible_paise


async def test_analysis_endpoint_for_the_development_user() -> None:
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        qdrant_url="http://127.0.0.1:1",
        dev_auth0_id="dev|analysis",
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with app.state.database.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with app.state.database.session_factory() as session:
            user = User(auth0_id="dev|analysis", email="analysis@example.com")
            session.add(user)
            await session.flush()
            await seed_user(session, user.id, "A", seed="analysis-api", as_of=date.today())
            await session.commit()
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            ok = await client.get("/v1/analysis", params={"months": 6})
            bad = await client.get("/v1/analysis", params={"months": 5})
    assert ok.status_code == 200 and len(ok.json()["months"]) == 6
    assert bad.status_code == 422
