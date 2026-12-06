"""The whole-picture sample data: realistic, linked, and different coverage per person."""

import uuid
from datetime import date

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models import (
    Goal,
    Holding,
    HoldingValue,
    HouseholdMember,
    InsurancePolicy,
    Loan,
    User,
    UserFact,
)
from app.domain.loans import emi, outstanding
from app.seed.profiles import PROFILES
from app.seed.service import seed_user
from app.seed.wealth import generate_wealth

AS_OF = date(2026, 12, 7)
USER = uuid.UUID("44444444-4444-4444-4444-444444444444")


def test_loan_maths_matches_the_standard_formulas() -> None:
    # ₹2.72 lakh at 15.5% over 36 months: an EMI of about ₹9,496.
    assert round(emi(27_200_000, 0.155, 36) / 100) == 9496
    assert outstanding(27_200_000, 0.155, 36, 0) == 27_200_000
    assert outstanding(27_200_000, 0.155, 36, 36) == 0
    # A no-cost EMI simply divides the price.
    assert emi(5_400_000, 0.0, 12) == 450_000
    assert outstanding(5_400_000, 0.0, 12, 3) == 4_050_000


def test_contributions_show_up_in_holding_values() -> None:
    wealth = generate_wealth(USER, PROFILES["A"], seed="w", as_of=AS_OF)
    index_fund = next(h for h in wealth.holdings if h.asset_class == "equity_mutual_fund")
    first, last = index_fund.values[0], index_fund.values[-1]
    assert len(index_fund.values) == 12
    assert last.invested_paise - first.invested_paise == 11 * 1_500_000  # ₹15,000 SIPs
    assert last.as_of == AS_OF  # the latest value is today's


@pytest.mark.parametrize(
    ("code", "has_holdings", "has_policies", "has_loans", "has_facts"),
    [
        ("A", True, True, False, False),
        ("B", False, False, True, False),  # no statements uploaded: unknown, not zero
        ("C", False, False, False, True),  # only what they told us
        ("D", True, True, True, False),
        ("E", True, True, False, False),
    ],
)
def test_each_person_has_different_coverage(
    code: str, has_holdings: bool, has_policies: bool, has_loans: bool, has_facts: bool
) -> None:
    wealth = generate_wealth(USER, PROFILES[code], seed="w", as_of=AS_OF)
    assert bool(wealth.holdings) == has_holdings
    assert bool(wealth.policies) == has_policies
    assert bool(wealth.loans) == has_loans
    assert bool(wealth.facts) == has_facts


def test_policies_insure_household_members_and_renew_on_different_days() -> None:
    wealth = generate_wealth(USER, PROFILES["E"], seed="w", as_of=AS_OF)
    member_ids = {str(m.id): m for m in wealth.members}
    floater = next(p for p in wealth.policies if p.kind == "health" and not p.employer_provided)
    assert {member_ids[i].name for i in floater.insured_member_ids} == {"Esha", "Karan", "Mira"}
    # The parent depends on the family but isn't on any policy: a gap Vitta should find.
    insured = {i for p in wealth.policies for i in p.insured_member_ids}
    lata = next(m for m in wealth.members if m.relation == "parent")
    assert lata.is_dependent and str(lata.id) not in insured
    renewals = {p.renewal_date for p in wealth.policies if p.renewal_date}
    assert len(renewals) > 1 and all(r > AS_OF for r in renewals)


async def test_everything_is_stored_and_linked() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        user = User(auth0_id="auth0|wealth", email="wealth@example.com")
        session.add(user)
        await session.flush()
        await seed_user(session, user.id, "E", seed="wealth", as_of=AS_OF)
        await session.commit()

        async def count(model: type, column: object) -> int:
            return int(
                await session.scalar(
                    select(func.count()).select_from(model).where(column == user.id)  # type: ignore[arg-type]
                )
                or 0
            )

        assert user.household_id is not None
        members = await session.scalar(
            select(func.count())
            .select_from(HouseholdMember)
            .where(HouseholdMember.household_id == user.household_id)
        )
        assert members == 4
        assert await count(Holding, Holding.user_id) == 8
        assert await count(InsurancePolicy, InsurancePolicy.user_id) == 4
        assert await count(Loan, Loan.user_id) == 0
        assert await count(UserFact, UserFact.user_id) == 0
        values = await session.scalar(select(func.count()).select_from(HoldingValue))
        assert values and values >= 80
        # The Europe trip RD is linked to the Europe trip goal.
        rd = await session.scalar(select(Holding).where(Holding.asset_class == "recurring_deposit"))
        goal = await session.scalar(select(Goal).where(Goal.user_id == user.id))
        assert rd is not None and goal is not None and rd.goal_id == goal.id
    await engine.dispose()
