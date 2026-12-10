import uuid
from datetime import date

import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import Settings
from app.db.base import Base
from app.db.models import User
from app.domain.enums import GoalStatus
from app.main import create_app
from app.seed.service import seed_user
from app.services.dashboard import build_dashboard
from app.services.plan import (
    BudgetEdit,
    BudgetLineEdit,
    GoalEdit,
    NewGoal,
    SavingsTargetEdit,
    add_goal,
    build_plan,
    edit_budget,
    edit_goal,
    edit_savings_target,
    reset_budget,
)
from app.tools.budget import budget_report
from app.tools.savings import savings_plan

AS_OF = date(2026, 12, 10)


@pytest.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _seeded(session, code: str) -> uuid.UUID:  # type: ignore[no-untyped-def]
    user = User(auth0_id=f"auth0|plan-{code}", email=f"plan-{code}@example.com")
    session.add(user)
    await session.flush()
    await seed_user(session, user.id, code, seed="plan", as_of=AS_OF)
    await session.commit()
    return user.id


@pytest.mark.parametrize("code", list("ABCDE"))
async def test_the_plan_matches_what_home_and_chat_see(session_factory, code: str) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session, code)
        plan = await build_plan(user_id, session, as_of=AS_OF)
        dash = await build_dashboard(user_id, session, as_of=AS_OF)
    assert plan.budget.total_budget_paise == dash.month_budget_paise
    assert plan.savings.monthly_target_paise == dash.savings.target_paise
    assert plan.protection.assessment.summary == dash.protection.summary
    assert [s.key for s in plan.priorities.steps]
    assert plan.protection.status in {"present", "partial", "told", "none", "missing"}


async def test_a_budget_edit_is_what_the_chat_then_sees(session_factory) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session, "A")
        before = await budget_report(user_id, None, session, as_of=AS_OF)
        assert before.status == "proposed"
        await edit_budget(
            user_id,
            BudgetEdit(lines=[BudgetLineEdit(envelope="food", amount_paise=800_000)]),
            session,
            as_of=AS_OF,
        )
        after = await budget_report(user_id, None, session, as_of=AS_OF)
        assert after.status == "active"
        lines = {line.envelope: line for line in after.lines}
        assert lines["food"].budget_paise == 800_000 and lines["food"].source == "user"
        # The rest of the suggestion is kept as it was.
        untouched = {
            line.envelope: line.budget_paise for line in before.lines if line.envelope != "food"
        }
        assert {k: lines[k].budget_paise for k in untouched} == untouched

        await reset_budget(user_id, session)
        again = await budget_report(user_id, None, session, as_of=AS_OF)
    assert again.status == "proposed" and again.total_budget_paise == before.total_budget_paise


async def test_a_savings_target_can_be_set_and_handed_back(session_factory) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session, "A")
        await edit_savings_target(
            user_id, SavingsTargetEdit(amount_paise=4_000_000), session, as_of=AS_OF
        )
        mine = await savings_plan(user_id, None, session, as_of=AS_OF)
        assert mine.monthly_target_paise == 4_000_000 and mine.target_source == "user"
        await edit_savings_target(
            user_id, SavingsTargetEdit(amount_paise=None), session, as_of=AS_OF
        )
        back = await savings_plan(user_id, None, session, as_of=AS_OF)
    assert back.target_source == "suggested"


async def test_goals_can_be_added_changed_reached_and_set_aside(session_factory) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session, "A")
        goal_id = await add_goal(
            user_id,
            NewGoal(
                description="New bike",
                target_paise=12_000_000,
                target_date=date(2027, 6, 1),
                saved_paise=2_000_000,
            ),
            session,
        )
        plan = await build_plan(user_id, session, as_of=AS_OF)
        [bike] = [g for g in plan.goals if g.goal_id == goal_id]
        assert bike.saved_paise == 2_000_000 and bike.needed_per_month_paise

        await edit_goal(
            user_id,
            goal_id,
            GoalEdit(description="Royal Enfield", target_paise=20_000_000, clear_target_date=True),
            session,
            as_of=AS_OF,
        )
        plan = await build_plan(user_id, session, as_of=AS_OF)
        [bike] = [g for g in plan.goals if g.goal_id == goal_id]
        assert bike.description == "Royal Enfield" and bike.target_amount_paise == 20_000_000
        assert bike.target_date is None
        # Without a date there's no pace to judge, so it isn't "behind".
        assert bike.status == "no_date"
        goals_step = next(s for s in plan.priorities.steps if s.key == "goals")
        assert "no date set" in goals_step.summary and "behind" not in goals_step.summary

        await edit_goal(
            user_id, goal_id, GoalEdit(status=GoalStatus.COMPLETED), session, as_of=AS_OF
        )
        plan = await build_plan(user_id, session, as_of=AS_OF)
    assert goal_id not in {g.goal_id for g in plan.goals}
    assert goal_id in {g.goal_id for g in plan.finished_goals}


async def test_saved_so_far_is_the_total_including_matched_transfers(session_factory) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session, "E")  # the Europe trip, fed by a monthly RD
        plan = await build_plan(user_id, session, as_of=AS_OF)
        [trip] = plan.goals
        assert trip.saved_paise > 0
        await edit_goal(
            user_id,
            trip.goal_id,
            GoalEdit(saved_paise=trip.saved_paise + 5_000_000),
            session,
            as_of=AS_OF,
        )
        plan = await build_plan(user_id, session, as_of=AS_OF)
    assert plan.goals[0].saved_paise == trip.saved_paise + 5_000_000


async def test_unknown_insurance_stays_unknown(session_factory) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session, "B")
        plan = await build_plan(user_id, session, as_of=AS_OF)
    assert plan.protection.policies == []
    assert plan.protection.status == "missing" and plan.protection.unlock
    assert plan.protection.assessment.met is None


async def test_household_members_are_named_on_their_policies(session_factory) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session, "E")
        plan = await build_plan(user_id, session, as_of=AS_OF)
    floaters = [p for p in plan.protection.policies if p.kind == "health" and len(p.covers) > 1]
    assert floaters and all(name for p in floaters for name in p.covers)


async def test_plan_api_for_the_development_user() -> None:
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        qdrant_url="http://127.0.0.1:1",
        dev_auth0_id="dev|plan",
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with app.state.database.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with app.state.database.session_factory() as session:
            user = User(auth0_id="dev|plan", email="plan-api@example.com")
            session.add(user)
            await session.flush()
            await seed_user(session, user.id, "A", seed="plan-api", as_of=date.today())
            await session.commit()
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            assert (await client.get("/v1/plan")).status_code == 200
            budget = await client.put(
                "/v1/plan/budget", json={"lines": [{"envelope": "fun", "amount_paise": 300_000}]}
            )
            assert budget.status_code == 200 and budget.json()["budget"]["status"] == "active"
            assert (
                await client.put(
                    "/v1/plan/budget", json={"lines": [{"envelope": "rent", "amount_paise": 1}]}
                )
            ).status_code == 422
            target = await client.put("/v1/plan/savings-target", json={"amount_paise": 3_000_000})
            assert target.json()["savings"]["monthly_target_paise"] == 3_000_000
            created = await client.post(
                "/v1/plan/goals", json={"description": "Laptop", "target_paise": 8_000_000}
            )
            assert (
                created.status_code == 201 and created.json()["goals"][0]["description"] == "Laptop"
            )
            assert (
                await client.patch(f"/v1/plan/goals/{uuid.uuid4()}", json={"status": "abandoned"})
            ).status_code == 404
            reset = await client.delete("/v1/plan/budget")
            assert reset.json()["budget"]["status"] == "proposed"
