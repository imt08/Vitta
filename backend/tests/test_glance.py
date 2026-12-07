from datetime import date

import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import Settings
from app.db.base import Base
from app.db.models import User
from app.domain.clock import today_ist
from app.main import create_app
from app.seed.service import seed_user
from app.services.glance import build_glance
from app.tools.finance import estimate_savings_room
from app.tools.schemas import EmptyInput

MID_MONTH = date(2026, 11, 12)
MONTH_END = date(2026, 11, 29)


@pytest.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _glance(session_factory, code: str, as_of: date):  # type: ignore[no-untyped-def]
    async with session_factory() as session:
        user = User(auth0_id=f"auth0|glance-{code}-{as_of}", email=f"{code}{as_of}@example.com")
        session.add(user)
        await session.flush()
        await seed_user(session, user.id, code, seed="glance", as_of=as_of)
        await session.commit()
        room = await estimate_savings_room(user.id, EmptyInput(), session, as_of=as_of)
        return await build_glance(user.id, session, as_of=as_of), room


@pytest.mark.parametrize("code", list("ABCDE"))
@pytest.mark.parametrize("as_of", [MID_MONTH, MONTH_END])
async def test_safe_to_spend_is_consistent_and_never_above_the_normal_pace(
    session_factory, code: str, as_of: date
) -> None:
    glance, room = await _glance(session_factory, code, as_of)
    safe = glance.safe_to_spend
    assert safe.days_left_in_month == (date(2026, 11, 30) - as_of).days + 1
    # Same arithmetic as the chat's savings-room tool: income, minus spending so far, minus
    # bills still due, minus what's still to set aside.
    left = (
        room.income_this_month_paise
        - room.spent_so_far_paise
        - room.bills_still_due_paise
        - safe.set_aside_paise
    )
    assert safe.rest_of_month_paise == max(0, left)
    assert safe.today_paise * safe.days_left_in_month <= safe.rest_of_month_paise
    assert safe.rest_of_week_paise <= safe.rest_of_month_paise
    assert safe.status in {"ok", "tight", "over"}

    assert all(0 <= due.days_until <= 7 or due.kind == "card" for due in glance.dues)
    assert [d.due_date for d in glance.dues] == sorted(d.due_date for d in glance.dues)
    assert glance.month.buckets and all(b.label for b in glance.month.buckets)
    assert set(glance.asks) == {
        "safe_to_spend",
        "month",
        "next_step",
        "budget",
        "dues",
        "goals",
        "insight",
    }


async def test_month_end_surplus_is_shown_as_left_over_not_as_spend_today(session_factory) -> None:
    glance, _ = await _glance(session_factory, "A", MONTH_END)
    safe = glance.safe_to_spend
    assert safe.left_over_paise > 0
    assert safe.today_paise < safe.rest_of_month_paise // 2
    assert "left over" in safe.note


@pytest.mark.parametrize(
    ("code", "kind", "ask_contains"),
    [
        ("A", "dormant_subscription", "cancel"),
        ("B", "card_interest", "credit card"),
        ("D", "category_mom_spike", "go up"),  # food delivery or shopping, both D's story
    ],
)
async def test_each_persona_gets_its_own_insight(
    session_factory, code: str, kind: str, ask_contains: str
) -> None:
    glance, _ = await _glance(session_factory, code, MONTH_END)
    assert glance.insight is not None and glance.insight.kind == kind
    assert ask_contains in glance.asks["insight"]
    assert "." not in glance.insight.title.split("₹")[-1].split()[0]  # whole rupees


async def test_card_dues_show_with_the_minimum_and_a_debt_aware_note(session_factory) -> None:
    glance, _ = await _glance(session_factory, "B", MONTH_END)
    [card] = [d for d in glance.dues if d.kind == "card"]
    assert card.due_date == date(2026, 12, 2)
    assert card.minimum_paise and card.minimum_paise < card.amount_paise
    # B's salary is fully spoken for (rent, loan, card, parents), so with a savings set-aside
    # the month can be over. When there is money left over, it should point at the card.
    if glance.safe_to_spend.left_over_paise > 0:
        assert "card balance" in glance.safe_to_spend.note
    else:
        assert glance.safe_to_spend.status in {"over", "tight", "ok"}


async def test_a_card_paid_at_least_the_minimum_is_not_shown_as_overdue(session_factory) -> None:
    # B pays a fixed amount above the minimum each month. After the due date the rest is a
    # carried balance (card debt), not an overdue bill.
    glance, _ = await _glance(session_factory, "B", date(2026, 12, 7))
    assert not [d for d in glance.dues if d.kind == "card" and d.days_until < 0]
    assert glance.card_outstanding_paise > 0


async def test_glance_endpoint_serves_the_development_user() -> None:
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        qdrant_url="http://127.0.0.1:1",
        dev_auth0_id="dev|glance",
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with app.state.database.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with app.state.database.session_factory() as session:
            user = User(auth0_id="dev|glance", email="glance@example.com")
            session.add(user)
            await session.flush()
            await seed_user(session, user.id, "A", seed="glance-api", as_of=date.today())
            await session.commit()
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            response = await client.get("/v1/glance")
    assert response.status_code == 200
    body = response.json()
    assert body["as_of"] == today_ist().isoformat()
    assert {"safe_to_spend", "month", "dues", "goals", "insight", "asks"} <= set(body)
