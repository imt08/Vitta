import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Account,
    Bill,
    CardStatement,
    Goal,
    Holding,
    HoldingValue,
    Household,
    HouseholdMember,
    InsurancePolicy,
    Loan,
    Transaction,
    TransactionSource,
    User,
    UserFact,
)
from app.domain.clock import today_ist
from app.domain.enums import DataSource
from app.seed.generator import GeneratedSeed, generate_seed
from app.seed.profiles import PROFILES
from app.seed.wealth import generate_wealth


@dataclass(frozen=True)
class SeedResult:
    profile_code: str
    profile_name: str
    account_count: int
    transaction_count: int
    bill_count: int
    already_seeded: bool


async def seed_user(
    session: AsyncSession,
    user_id: uuid.UUID,
    profile_code: str,
    *,
    seed: str | None = None,
    as_of: date | None = None,
) -> SeedResult:
    """Persist one deterministic profile. The caller owns the transaction commit."""
    statement = select(User).where(User.id == user_id).with_for_update()
    user = cast(User | None, await session.scalar(statement))
    if user is None:
        raise ValueError(f"user does not exist: {user_id}")
    if user.seeded_at is not None:
        return SeedResult(
            profile_code=profile_code.upper(),
            profile_name="already seeded",
            account_count=0,
            transaction_count=0,
            bill_count=0,
            already_seeded=True,
        )

    generated = generate_seed(user_id, profile_code, seed=seed, as_of=as_of)
    session.add_all(
        [
            Account(
                id=row.id,
                user_id=user_id,
                name=row.name,
                kind=row.kind,
                current_balance_paise=row.current_balance_paise,
                institution=row.institution,
                account_mask=row.account_mask,
                credit_limit_paise=row.credit_limit_paise,
                statement_day=row.statement_day,
            )
            for row in generated.accounts
        ]
    )
    session.add_all(
        [
            Transaction(
                id=row.id,
                user_id=user_id,
                account_id=row.account_id,
                amount_paise=row.amount_paise,
                occurred_at=row.occurred_at,
                description_raw=row.description_raw,
                description_clean=row.description_clean,
                category=row.category,
                category_confidence=1.0,
                merchant=row.merchant,
                is_recurring=row.is_recurring,
                channel=row.channel.value,
                counterparty=row.counterparty,
                reference=row.reference,
                transaction_metadata=row.metadata,
            )
            for row in generated.transactions
        ]
    )
    await session.flush()  # transactions before the sources that point at them
    session.add_all(
        [
            TransactionSource(
                id=uuid.uuid5(row.id, f"source:{index}"),
                user_id=user_id,
                transaction_id=row.id,
                kind=source.kind.value,
                sender=source.sender,
                raw_text=source.raw_text,
                received_at=source.received_at,
            )
            for row in generated.transactions
            for index, source in enumerate(row.sources)
        ]
    )
    session.add_all(
        [
            CardStatement(
                id=row.id,
                user_id=user_id,
                account_id=row.account_id,
                period_start=row.period_start,
                period_end=row.period_end,
                total_due_paise=row.total_due_paise,
                minimum_due_paise=row.minimum_due_paise,
                due_date=row.due_date,
            )
            for row in generated.card_statements
        ]
    )
    session.add_all(
        [
            Bill(
                id=row.id,
                user_id=user_id,
                account_id=row.account_id,
                name=row.name,
                amount_paise=row.amount_paise,
                frequency=row.frequency,
                next_expected_at=row.next_expected_at,
                source=DataSource.INFERRED,
            )
            for row in generated.bills
        ]
    )
    session.add_all(
        [
            Goal(
                id=row.id,
                user_id=user_id,
                description=row.description,
                target_amount_paise=row.target_amount_paise,
                target_date=row.target_date,
                progress_amount_paise=row.progress_amount_paise,
                source=DataSource.USER_STATED,
                created_at=row.set_at,
                updated_at=row.set_at,
            )
            for row in generated.goals
        ]
    )
    await _seed_wealth(session, user, profile_code, seed or str(user_id), as_of, generated)
    user.seeded_at = datetime.now(UTC)
    await session.flush()

    return SeedResult(
        profile_code=generated.profile_code,
        profile_name=generated.profile_name,
        account_count=len(generated.accounts),
        transaction_count=len(generated.transactions),
        bill_count=len(generated.bills),
        already_seeded=False,
    )


async def _seed_wealth(
    session: AsyncSession,
    user: User,
    profile_code: str,
    seed: str,
    as_of: date | None,
    generated: GeneratedSeed,
) -> None:
    """Household, holdings, loans, policies and facts: the parts beyond transactions."""
    wealth = generate_wealth(
        user.id, PROFILES[profile_code.upper()], seed=seed, as_of=as_of or today_ist()
    )
    if wealth.household_id is not None:
        session.add(Household(id=wealth.household_id, name=wealth.household_name or "Household"))
        await session.flush()
        user.household_id = wealth.household_id
        session.add_all(
            [
                HouseholdMember(
                    id=member.id,
                    household_id=wealth.household_id,
                    user_id=user.id if member.is_self else None,
                    name=member.name,
                    relation=member.relation,
                    birth_year=member.birth_year,
                    is_dependent=member.is_dependent,
                    earns=member.earns,
                )
                for member in wealth.members
            ]
        )
    goal_ids = [goal.id for goal in generated.goals]
    for holding in wealth.holdings:
        session.add(
            Holding(
                id=holding.id,
                user_id=user.id,
                asset_class=holding.asset_class,
                name=holding.name,
                identifier=holding.identifier,
                source=holding.source,
                goal_id=goal_ids[holding.goal_index] if holding.goal_index is not None else None,
                opened_on=holding.opened_on,
            )
        )
    await session.flush()
    session.add_all(
        [
            HoldingValue(
                id=uuid.uuid5(holding.id, f"value:{value.as_of.isoformat()}"),
                holding_id=holding.id,
                as_of=value.as_of,
                value_paise=value.value_paise,
                invested_paise=value.invested_paise,
            )
            for holding in wealth.holdings
            for value in holding.values
        ]
    )
    session.add_all(
        [
            Loan(
                id=loan.id,
                user_id=user.id,
                kind=loan.kind,
                lender=loan.lender,
                principal_paise=loan.principal_paise,
                interest_rate_bps=loan.interest_rate_bps,
                tenure_months=loan.tenure_months,
                emi_paise=loan.emi_paise,
                start_date=loan.start_date,
                outstanding_paise=loan.outstanding_paise,
                as_of=loan.as_of,
                source=loan.source,
            )
            for loan in wealth.loans
        ]
    )
    session.add_all(
        [
            InsurancePolicy(
                id=policy.id,
                user_id=user.id,
                kind=policy.kind,
                insurer=policy.insurer,
                cover_paise=policy.cover_paise,
                premium_paise=policy.premium_paise,
                premium_frequency=policy.premium_frequency,
                start_date=policy.start_date,
                renewal_date=policy.renewal_date,
                maturity_date=policy.maturity_date,
                insured_member_ids=list(policy.insured_member_ids),
                employer_provided=policy.employer_provided,
                nominee_set=policy.nominee_set,
                as_of=policy.as_of,
                source=policy.source,
            )
            for policy in wealth.policies
        ]
    )
    session.add_all(
        [UserFact(user_id=user.id, key=key, value=value) for key, value in wealth.facts]
    )
