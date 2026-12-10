import uuid
from datetime import date

import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent.model import LocalAgentModel
from app.agent.schemas import IntentKind
from app.config import Settings
from app.db.base import Base
from app.db.models import Loan, User
from app.domain.loans import emi
from app.main import create_app
from app.metrics.profile import financial_profile
from app.seed.service import seed_user
from app.services.wealth import build_wealth
from app.tools.decisions import PrepayOrInvestInput, investments_brief, prepay_or_invest
from app.tools.schemas import EmptyInput

AS_OF = date(2026, 12, 10)


@pytest.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _seeded(session, code: str, tag: str = "") -> uuid.UUID:  # type: ignore[no-untyped-def]
    user = User(auth0_id=f"auth0|w-{code}{tag}", email=f"w-{code}{tag}@example.com")
    session.add(user)
    await session.flush()
    await seed_user(session, user.id, code, seed="wealth", as_of=AS_OF)
    await session.commit()
    return user.id


async def test_holdings_add_up_and_the_mix_matches_the_profile(session_factory) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session, "E")
        wealth = await build_wealth(user_id, session, as_of=AS_OF)
        profile = await financial_profile(user_id, session, as_of=AS_OF)
    assert wealth.investments_status == "present" and len(wealth.holdings) == 8
    assert wealth.total_value_paise == sum(h.value_paise for h in wealth.holdings)
    assert wealth.total_value_paise == round(profile.get("investments_value").value or 0)
    assert abs(sum(b.share for b in wealth.mix) - 1) < 0.001
    assert wealth.equity_share == pytest.approx(profile.get("equity_share").value, abs=0.001)
    assert wealth.cost_known_for_all
    assert wealth.total_gain_paise == sum(h.gain_paise or 0 for h in wealth.holdings)
    assert all(len(h.history) == len(wealth.months) for h in wealth.holdings)
    # The Europe trip is backed by its recurring deposit.
    [link] = wealth.goal_links
    assert link.description == "Europe trip" and link.holdings_value_paise > 0
    assert {f.name for f in wealth.flows} >= {"Mutual fund SIP", "PPF deposit"}


@pytest.mark.parametrize("code", list("ABCDE"))
async def test_net_worth_history_is_the_sum_of_its_parts(session_factory, code: str) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session, code)
        wealth = await build_wealth(user_id, session, as_of=AS_OF)
    for point in wealth.history:
        if point.net_worth_paise is None:
            continue
        assert point.net_worth_paise == (
            (point.bank_paise or 0)
            + (point.investments_paise or 0)
            - (point.cards_paise or 0)
            - (point.loans_paise or 0)
        )


async def test_unknown_and_told_investments_stay_what_they_are(session_factory) -> None:
    async with session_factory() as session:
        unknown = await build_wealth(await _seeded(session, "B"), session, as_of=AS_OF)
        told = await build_wealth(await _seeded(session, "C"), session, as_of=AS_OF)
    assert unknown.investments_status == "missing" and unknown.investments_unlock
    assert unknown.total_value_paise is None and unknown.mix == []
    parts = {p.key: p.value_paise for p in unknown.net_worth_parts}
    assert parts["investments"] is None  # never ₹0
    assert told.investments_status == "told" and told.told_estimate_paise == 60_000_000
    assert told.holdings == [] and told.net_worth_basis == "user_stated"


async def test_investments_brief_for_the_chat(session_factory) -> None:
    async with session_factory() as session:
        brief = await investments_brief(
            await _seeded(session, "E"), EmptyInput(), session, as_of=AS_OF
        )
        missing = await investments_brief(
            await _seeded(session, "B"), EmptyInput(), session, as_of=AS_OF
        )
    assert brief.status == "present" and brief.holdings and brief.how_to_complete is None
    assert brief.linked_goals == {"Recurring deposit (Europe trip)": "Europe trip"}
    assert missing.status == "missing" and missing.total_value_paise is None
    assert missing.how_to_complete


# ---- prepay or invest


async def _with_loan(session, rate_bps: int, months: int, principal: int = 50_000_000) -> uuid.UUID:  # type: ignore[no-untyped-def]
    # E has the basics in place (cushion, no card balance), so the loan alone decides.
    user_id = await _seeded(session, "E", tag=f"-{rate_bps}-{months}")
    session.add(
        Loan(
            user_id=user_id,
            kind="home" if months > 120 else "personal",
            lender="Test loan",
            principal_paise=principal,
            interest_rate_bps=rate_bps,
            tenure_months=months,
            emi_paise=emi(principal, rate_bps / 10_000, months),
            start_date=date(2026, 1, 1),
            as_of=AS_OF,
            source="user_stated",
        )
    )
    await session.commit()
    return user_id


@pytest.mark.parametrize(
    ("rate_bps", "months", "verdict"),
    [(1400, 60, "prepay"), (720, 240, "invest"), (900, 120, "either"), (0, 12, "no_interest")],
)
async def test_the_loan_decides_once_the_basics_are_in_place(
    session_factory, rate_bps: int, months: int, verdict: str
) -> None:
    async with session_factory() as session:
        user_id = await _with_loan(session, rate_bps, months)
        out = await prepay_or_invest(
            user_id, PrepayOrInvestInput(amount_rupees=100_000), session, as_of=AS_OF
        )
    assert out.verdict == verdict and out.assumptions
    assert out.prepay is not None and out.invest is not None
    # Like for like: prepaying is worth the money back plus the interest not paid.
    assert out.prepay.worth_at_horizon_paise == out.amount_paise + out.prepay.interest_saved_paise
    if rate_bps:
        assert out.prepay.interest_saved_paise > 0 and out.prepay.months_saved > 0
    else:
        assert out.prepay.interest_saved_paise == 0
    # Equity is only shown for horizons of five years or more.
    assert (out.invest.equity_low_paise is None) == (out.invest.horizon_months < 60)


async def test_earlier_steps_come_first(session_factory) -> None:
    async with session_factory() as session:
        card = await prepay_or_invest(
            await _seeded(session, "B"),
            PrepayOrInvestInput(amount_rupees=50_000),
            session,
            as_of=AS_OF,
        )
        cushion = await prepay_or_invest(
            await _seeded(session, "D"),
            PrepayOrInvestInput(amount_rupees=20_000),
            session,
            as_of=AS_OF,
        )
        none = await prepay_or_invest(
            await _seeded(session, "A"), PrepayOrInvestInput(), session, as_of=AS_OF
        )
        bare = User(auth0_id="auth0|w-bare", email="w-bare@example.com")
        session.add(bare)
        await session.commit()
        unknown = await prepay_or_invest(bare.id, PrepayOrInvestInput(), session, as_of=AS_OF)
    assert card.verdict == "card_first" and card.loan_rate_pct == 15.5
    assert card.card_balance_carried_paise and card.bottom_line.startswith("Neither yet")
    assert cushion.verdict == "emergency_first"
    assert cushion.emergency_gap_paise and cushion.bottom_line.startswith("Neither yet")
    assert none.verdict == "no_loan"
    assert unknown.verdict == "unknown"


async def test_an_amount_above_the_balance_clears_the_loan(session_factory) -> None:
    async with session_factory() as session:
        user_id = await _with_loan(session, 1400, 24, principal=10_000_000)
        out = await prepay_or_invest(
            user_id, PrepayOrInvestInput(amount_rupees=5_000_000), session, as_of=AS_OF
        )
    assert out.amount_source == "whole_loan" and out.amount_paise == out.outstanding_paise
    assert out.prepay is not None and out.prepay.months_left_after == 0


async def test_the_local_model_routes_prepay_questions() -> None:
    model = LocalAgentModel(64)
    plan = await model.plan_tools(
        "Should I prepay my loan with ₹50,000 or invest it?", IntentKind.GENERAL_QUESTION, {}, []
    )
    [call] = plan.value.calls
    assert call.name == "prepay_or_invest" and call.arguments == {"amount_rupees": 50_000}


async def test_wealth_endpoint_for_the_development_user() -> None:
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        qdrant_url="http://127.0.0.1:1",
        dev_auth0_id="dev|wealth",
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with app.state.database.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with app.state.database.session_factory() as session:
            user = User(auth0_id="dev|wealth", email="wealth-api@example.com")
            session.add(user)
            await session.flush()
            await seed_user(session, user.id, "E", seed="wealth-api", as_of=date.today())
            await session.commit()
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            response = await client.get("/v1/wealth")
    assert response.status_code == 200
    body = response.json()
    assert body["investments_status"] == "present" and len(body["holdings"]) == 8
    assert len(body["history"]) == 12
