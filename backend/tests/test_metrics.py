"""The coverage map and the metrics layer: honest about what's known, never zero for unknown."""

import uuid
from datetime import date

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models import MetricSnapshot, User
from app.domain.enums import AccountKind, Basis
from app.metrics.profile import financial_profile
from app.seed.generator import BALANCE_FLOOR_PAISE, generate_seed
from app.seed.profiles import PROFILES
from app.seed.service import seed_user

AS_OF = date(2026, 12, 7)


@pytest.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _profile(session_factory, code: str):  # type: ignore[no-untyped-def]
    async with session_factory() as session:
        user = User(auth0_id=f"auth0|metrics-{code}", email=f"metrics-{code}@example.com")
        session.add(user)
        await session.flush()
        await seed_user(session, user.id, code, seed="metrics", as_of=AS_OF)
        await session.commit()
        profile = await financial_profile(user.id, session, as_of=AS_OF)
        await session.commit()
        snapshots = await session.scalar(
            select(func.count())
            .select_from(MetricSnapshot)
            .where(MetricSnapshot.user_id == user.id)
        )
        return profile, snapshots


@pytest.mark.parametrize("code", sorted(PROFILES))
def test_no_sample_account_ever_goes_below_the_floor(code: str) -> None:
    """Net worth history is worked back from balances, so the history must be possible."""
    seed = generate_seed(uuid.uuid5(uuid.NAMESPACE_DNS, code), code, seed="floor", as_of=AS_OF)
    for account in seed.accounts:
        if account.kind == AccountKind.CREDIT_CARD:
            continue
        flows = sorted(
            (t for t in seed.transactions if t.account_id == account.id),
            key=lambda t: t.occurred_at,
        )
        running = account.current_balance_paise - sum(t.amount_paise for t in flows)
        lowest = running
        for tx in flows:
            running += tx.amount_paise
            lowest = min(lowest, running)
        assert lowest >= BALANCE_FLOOR_PAISE, (account.name, lowest)


async def test_unknown_is_never_zero(session_factory) -> None:
    profile, _ = await _profile(session_factory, "B")  # no investment or policy documents
    assert profile.coverage.layer("investments").status == "missing"
    investments = profile.get("investments_value")
    assert investments.value is None and investments.basis == Basis.UNKNOWN
    for key in ("life_cover", "own_health_cover", "life_cover_multiple"):
        assert profile.get(key).value is None, key
    net = profile.get("net_worth")
    assert net.value is not None
    assert "investments" in net.missing and "bank accounts" in net.covers
    assert net.note and "Without investments" in net.note


async def test_what_the_user_told_us_is_labelled_as_theirs(session_factory) -> None:
    profile, _ = await _profile(session_factory, "C")
    assert profile.coverage.layer("investments").status == "told"
    investments = profile.get("investments_value")
    assert investments.basis == Basis.USER_STATED and investments.value == 60_000_000
    assert profile.get("net_worth").basis == Basis.USER_STATED
    # C told us there's no health insurance: that's a known zero, not an unknown.
    own_health = profile.get("own_health_cover")
    assert own_health.value == 0 and own_health.basis == Basis.USER_STATED


async def test_the_whole_picture_finds_the_gaps(session_factory) -> None:
    profile, snapshots = await _profile(session_factory, "E")
    assert all(
        layer.status in ("present", "none")
        for layer in profile.coverage.layers
        if layer.key != "told"
    )
    assert profile.get("dependents_without_health_cover").value == 1  # the parent
    assert profile.get("policies_without_nominee").value == 1  # the old endowment
    assert profile.get("mixed_policy_premiums_yearly").value == 4_800_000
    assert profile.get("goals_on_track").value == 1.0
    net = profile.get("net_worth")
    assert net.missing == [] and net.value and net.value > 0
    # Twelve months of history, the latest one partial, completed months stored.
    assert len(profile.history) == 12
    assert profile.history[-1].partial and profile.history[-1].savings_rate is None
    assert all(point.net_worth_paise is not None for point in profile.history)
    assert snapshots == 11 * 4  # four metrics for each completed month


async def test_partial_layers_say_what_they_can_see(session_factory) -> None:
    profile, _ = await _profile(session_factory, "A")
    # A has policy documents and a CAS, so both layers are present.
    assert profile.coverage.layer("insurance").status == "present"
    assert profile.coverage.layer("investments").status == "present"
    assert profile.get("investments_value").basis == Basis.DATA
    # No loans and no EMIs anywhere: a genuine zero, from data.
    loans = profile.get("loans_outstanding")
    assert loans.value == 0 and loans.basis == Basis.DATA


async def test_the_agent_sees_unknowns_as_unknown(session_factory) -> None:
    from app.metrics.summary import profile_for_agent

    profile, _ = await _profile(session_factory, "B")
    summary = profile_for_agent(profile)
    assert summary["metrics"]["investments_value_paise"] == "unknown"
    assert summary["metrics"]["net_worth_leaves_out"] == ["investments"]
    assert summary["data_coverage"]["investments"].startswith("missing")
    assert "CAS" in summary["data_coverage"]["investments"]


async def test_profile_endpoint_serves_the_development_user() -> None:
    from httpx2 import ASGITransport, AsyncClient

    from app.config import Settings
    from app.main import create_app

    app = create_app(
        Settings(
            database_url="sqlite+aiosqlite:///:memory:",
            qdrant_url="http://127.0.0.1:1",
            dev_auth0_id="dev|profile",
        )
    )
    async with app.router.lifespan_context(app):
        async with app.state.database.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with app.state.database.session_factory() as session:
            user = User(auth0_id="dev|profile", email="profile@example.com")
            session.add(user)
            await session.flush()
            await seed_user(session, user.id, "E", seed="profile-api", as_of=date.today())
            await session.commit()
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            response = await client.get("/v1/profile")
    assert response.status_code == 200
    body = response.json()
    assert {"coverage", "metrics", "history"} <= set(body)
    assert len(body["history"]) == 12
