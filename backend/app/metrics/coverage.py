"""What Vitta knows about a person's finances, layer by layer.

Every source is optional. This map says, for each layer, whether it's there, where it came from,
how fresh it is, and what's only partly known (SIP payments seen but no holdings statement).
Pages use it to decide between a figure and an empty state; the agent gets it in context so it
never treats a gap as a fact.
"""

import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Account,
    CardStatement,
    Holding,
    HoldingValue,
    HouseholdMember,
    InsurancePolicy,
    Loan,
    Transaction,
    User,
    UserFact,
)
from app.domain.clock import IST
from app.domain.enums import AccountKind

LayerKey = Literal["told", "bank", "cards", "loans", "investments", "insurance", "household"]
# none: the data we have shows there is nothing here (no EMIs in a full bank history).
Status = Literal["present", "partial", "told", "none", "missing"]
STALE_AFTER_DAYS = 45

LABELS: dict[str, str] = {
    "told": "What you've told Vitta",
    "bank": "Bank transactions",
    "cards": "Credit card statements",
    "loans": "Loan details",
    "investments": "Investments",
    "insurance": "Insurance policies",
    "household": "Household",
}
UNLOCKS: dict[str, str] = {
    "bank": "Upload a bank statement to see your spending and budget",
    "cards": "Upload a card statement to see dues and interest",
    "loans": "Add your loan details to see what each loan really costs",
    "investments": "Upload your CAS or broker statement to see your investments and net worth",
    "insurance": "Add your policies to check your cover against what you need",
    "household": "Add your family to plan for everyone",
}


class Layer(BaseModel):
    key: LayerKey
    label: str
    status: Status
    sources: list[str]
    as_of: date | None
    stale: bool
    note: str  # what's known, or what's partly known
    unlock: str | None  # the one action that would complete this layer


class Coverage(BaseModel):
    as_of: date
    layers: list[Layer]

    def layer(self, key: str) -> Layer:
        return next(layer for layer in self.layers if layer.key == key)

    def has(self, key: str) -> bool:
        return self.layer(key).status in ("present", "partial")


def _layer(
    key: LayerKey,
    status: Status,
    today: date,
    *,
    sources: list[str] | None = None,
    as_of: date | None = None,
    note: str,
) -> Layer:
    stale = as_of is not None and (today - as_of).days > STALE_AFTER_DAYS
    return Layer(
        key=key,
        label=LABELS[key],
        status=status,
        sources=sorted(set(sources or [])),
        as_of=as_of,
        stale=stale,
        note=note + (f" Last updated {as_of:%d %b %Y}." if stale and as_of else ""),
        unlock=None if status in ("present", "none") and not stale else UNLOCKS.get(key),
    )


async def _facts(user_id: uuid.UUID, session: AsyncSession) -> dict[str, object]:
    rows = await session.scalars(select(UserFact).where(UserFact.user_id == user_id))
    return {row.key: row.value for row in rows}


async def coverage(user_id: uuid.UUID, session: AsyncSession, today: date) -> Coverage:
    facts = await _facts(user_id, session)
    layers: list[Layer] = []

    layers.append(
        _layer(
            "told",
            "present" if facts else "missing",
            today,
            sources=["user_stated"] if facts else [],
            note=f"{len(facts)} things you've told Vitta." if facts else "Nothing told yet.",
        )
    )

    # Bank: the latest transaction on a savings or current account.
    latest_bank = await session.scalar(
        select(func.max(Transaction.occurred_at))
        .join(Account, Account.id == Transaction.account_id)
        .where(Transaction.user_id == user_id, Account.kind != AccountKind.CREDIT_CARD)
    )
    bank_day = latest_bank.astimezone(IST).date() if latest_bank else None
    layers.append(
        _layer(
            "bank",
            "present" if bank_day else "missing",
            today,
            sources=["bank_statement", "sms"] if bank_day else [],
            as_of=bank_day,
            note="Transactions from your bank accounts." if bank_day else "No bank data yet.",
        )
    )

    latest_statement = await session.scalar(
        select(func.max(CardStatement.period_end)).where(CardStatement.user_id == user_id)
    )
    layers.append(
        _layer(
            "cards",
            "present" if latest_statement else "missing",
            today,
            sources=["card_statement"] if latest_statement else [],
            as_of=latest_statement,
            note="Card statements with dues and limits."
            if latest_statement
            else "No card statements yet.",
        )
    )

    loans = list(await session.scalars(select(Loan).where(Loan.user_id == user_id)))
    emi_seen = await session.scalar(
        select(func.count())
        .select_from(Transaction)
        .where(Transaction.user_id == user_id, Transaction.category == "loan_emi")
    )
    if loans:
        layers.append(
            _layer(
                "loans",
                "present",
                today,
                sources=[loan.source for loan in loans],
                as_of=max(loan.as_of for loan in loans),
                note=f"{len(loans)} loan{'s' if len(loans) != 1 else ''} with terms.",
            )
        )
    elif emi_seen:
        layers.append(
            _layer(
                "loans",
                "partial",
                today,
                sources=["bank_statement"],
                note="EMI payments are visible, but not the loans' rates or what's still owed.",
            )
        )
    elif bank_day is not None:
        layers.append(
            _layer(
                "loans",
                "none",
                today,
                sources=["bank_statement"],
                note="No loans or EMIs in your bank data.",
            )
        )
    else:
        layers.append(_layer("loans", "missing", today, note="No loan data yet."))

    holdings = list(await session.scalars(select(Holding).where(Holding.user_id == user_id)))
    latest_value = await session.scalar(
        select(func.max(HoldingValue.as_of))
        .join(Holding, Holding.id == HoldingValue.holding_id)
        .where(Holding.user_id == user_id)
    )
    sip_seen = await session.scalar(
        select(func.count())
        .select_from(Transaction)
        .where(Transaction.user_id == user_id, Transaction.category == "investment_sip")
    )
    if holdings:
        layers.append(
            _layer(
                "investments",
                "present",
                today,
                sources=[h.source for h in holdings],
                as_of=latest_value,
                note=f"{len(holdings)} holdings from your statements.",
            )
        )
    elif "investments_estimate_paise" in facts:
        layers.append(
            _layer(
                "investments",
                "told",
                today,
                sources=["user_stated"],
                note="Only the rough total you told Vitta; no statements yet.",
            )
        )
    elif sip_seen:
        layers.append(
            _layer(
                "investments",
                "partial",
                today,
                sources=["bank_statement"],
                note="SIP payments are visible, but not what your investments are worth.",
            )
        )
    else:
        layers.append(_layer("investments", "missing", today, note="No investment data yet."))

    policies = list(
        await session.scalars(select(InsurancePolicy).where(InsurancePolicy.user_id == user_id))
    )
    premiums_seen = await session.scalar(
        select(func.count())
        .select_from(Transaction)
        .where(Transaction.user_id == user_id, Transaction.category == "insurance")
    )
    if policies:
        layers.append(
            _layer(
                "insurance",
                "present",
                today,
                sources=[p.source for p in policies],
                as_of=max(p.as_of for p in policies),
                note=f"{len(policies)} {'policies' if len(policies) != 1 else 'policy'} "
                "with cover details.",
            )
        )
    elif "has_health_insurance" in facts:
        layers.append(
            _layer(
                "insurance",
                "told",
                today,
                sources=["user_stated"],
                note="Only what you told Vitta; no policy documents yet.",
            )
        )
    elif premiums_seen:
        layers.append(
            _layer(
                "insurance",
                "partial",
                today,
                sources=["bank_statement"],
                note="Premium payments are visible, but not what they cover.",
            )
        )
    else:
        layers.append(_layer("insurance", "missing", today, note="No insurance data yet."))

    user = await session.get(User, user_id)
    members = 0
    if user is not None and user.household_id is not None:
        members = int(
            await session.scalar(
                select(func.count())
                .select_from(HouseholdMember)
                .where(HouseholdMember.household_id == user.household_id)
            )
            or 0
        )
    layers.append(
        _layer(
            "household",
            "present" if members > 1 else ("partial" if members == 1 else "missing"),
            today,
            sources=["user_stated"] if members else [],
            note=f"{members} people in your household."
            if members > 1
            else "Just you so far."
            if members == 1
            else "Household not set up.",
        )
    )
    return Coverage(as_of=today, layers=layers)
