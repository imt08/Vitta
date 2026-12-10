from datetime import date

import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import Settings
from app.db.base import Base
from app.db.models import User
from app.main import create_app
from app.seed.service import seed_user
from app.services.protection import LIFE_COVER_YEARS, build_protection

AS_OF = date(2026, 12, 11)


@pytest.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _protection(session_factory, code: str):  # type: ignore[no-untyped-def]
    async with session_factory() as session:
        user = User(auth0_id=f"auth0|pr-{code}", email=f"pr-{code}@example.com")
        session.add(user)
        await session.flush()
        await seed_user(session, user.id, code, seed="protection", as_of=AS_OF)
        await session.commit()
        return await build_protection(user.id, session, as_of=AS_OF)


async def test_a_family_is_checked_person_by_person(session_factory) -> None:
    p = await _protection(session_factory, "E")
    people = {person.name: person for person in p.people}
    assert people["Lata"].status == "none" and "60" in (people["Lata"].note or "")
    assert people["Mira"].status == "own" and people["Mira"].shared
    assert people["Esha"].employer_paise > 0
    # Life cover: ten years of income plus loans, against the term cover she has.
    assert p.life.needed and p.life.dependents
    assert p.life.need_paise == LIFE_COVER_YEARS * (p.life.yearly_income_paise or 0) + (
        p.life.loans_paise or 0
    )
    assert p.life.gap_paise == p.life.need_paise - (p.life.cover_paise or 0) > 0
    keys = [g.key for g in p.gaps]
    assert keys[0] == "health_none_Lata"  # high severity first
    assert "life_short" in keys and "nominee" in keys


async def test_a_mixed_policy_shows_its_cost_against_term_cover(session_factory) -> None:
    p = await _protection(session_factory, "E")
    [endowment] = [c for c in p.policies if c.mixed]
    [term] = [c for c in p.policies if c.kind == "term_life"]
    assert endowment.per_lakh_paise and term.per_lakh_paise
    assert endowment.per_lakh_paise > 10 * term.per_lakh_paise
    gap = next(g for g in p.gaps if g.key.startswith("mixed_"))
    assert "surrender value" in gap.detail  # look before acting, never "stop it"
    assert p.yearly_premiums_paise == sum(c.yearly_premium_paise or 0 for c in p.policies)


async def test_employer_only_cover_is_a_gap_and_no_dependents_means_no_life_need(
    session_factory,
) -> None:
    p = await _protection(session_factory, "A")
    [arjun] = p.people
    assert arjun.status == "employer_only"
    assert not p.life.needed and p.life.need_paise is None
    assert [g.key for g in p.gaps] == ["health_employer_Arjun"]


async def test_unknown_policies_are_never_no_cover(session_factory) -> None:
    p = await _protection(session_factory, "B")
    assert p.status == "missing" and p.unlock and p.met is None
    assert [person.status for person in p.people] == ["unknown"]
    assert p.gaps == []


async def test_what_the_person_told_is_one_gap_not_two(session_factory) -> None:
    p = await _protection(session_factory, "C")
    assert p.told_no_health
    assert [g.key for g in p.gaps] == ["no_health"]


async def test_protection_endpoint_for_the_development_user() -> None:
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        qdrant_url="http://127.0.0.1:1",
        dev_auth0_id="dev|protection",
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with app.state.database.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with app.state.database.session_factory() as session:
            user = User(auth0_id="dev|protection", email="protection-api@example.com")
            session.add(user)
            await session.flush()
            await seed_user(session, user.id, "E", seed="protection-api", as_of=date.today())
            await session.commit()
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            response = await client.get("/v1/protection")
    assert response.status_code == 200
    assert {p["name"] for p in response.json()["people"]} == {"Esha", "Karan", "Mira", "Lata"}
