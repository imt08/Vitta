"""The financial profile: every metric Vitta uses, computed in code, each with its basis.

One layer for everything. The dashboard, the analysis page and the agent all read these
values, so a number agrees everywhere. Each metric says what it's based on (data, what the
user told us, an estimate, or unknown) and what it covers. Unknown is never zero: without
investment data, "investments" is None, and net worth is computed from what is known and says
so in `covers` and `missing`.
"""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from statistics import median
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Account,
    Holding,
    HoldingValue,
    HouseholdMember,
    InsurancePolicy,
    Loan,
    MetricSnapshot,
    Transaction,
    User,
    UserFact,
)
from app.domain.clock import IST
from app.domain.enums import AccountKind, Basis, TransactionOrigin
from app.domain.loans import outstanding
from app.metrics.coverage import Coverage, coverage
from app.tools.budget import ENVELOPE_BY_KEY, FLEXIBLE_CATEGORIES
from app.tools.finance import (
    INCOME_CATEGORIES,
    get_balance,
    income_by_category,
    spending_by_category,
)
from app.tools.savings import SAVINGS_CATEGORIES, goal_progress
from app.tools.schemas import EmptyInput

Area = Literal["cash_flow", "safety", "debt", "investments", "net_worth", "protection", "goals"]
Unit = Literal["paise", "ratio", "months", "count"]
HISTORY_MONTHS = 12
TYPICAL_MONTHS = 3
EQUITY_CLASSES = {"equity_mutual_fund", "stock", "etf"}
MIXED_POLICIES = {"endowment", "money_back", "ulip"}
ESSENTIAL_FLEXIBLE = (
    ENVELOPE_BY_KEY["groceries"].categories | ENVELOPE_BY_KEY["transport"].categories
)
NOT_ESSENTIAL = SAVINGS_CATEGORIES | {"card_interest_fees", "fees_charges"}


class Metric(BaseModel):
    key: str
    area: Area
    label: str
    unit: Unit
    value: float | None  # None when unknown, never a stand-in zero
    basis: Basis
    covers: list[str] = []  # the parts included, when it's a sum of parts
    missing: list[str] = []  # the parts that would complete it
    note: str | None = None


class MonthPoint(BaseModel):
    month: date  # first day of the month
    partial: bool  # the current month, still in progress
    income_paise: int | None
    spending_paise: int | None  # excludes savings and card bill payments
    invested_paise: int | None  # SIPs and transfers into savings
    savings_rate: float | None
    net_worth_paise: int | None
    net_worth_covers: list[str]
    # The parts of net worth at the month end; None where that part isn't known.
    bank_paise: int | None = None
    investments_paise: int | None = None
    cards_paise: int | None = None  # owed, positive
    loans_paise: int | None = None  # owed, positive


class FinancialProfile(BaseModel):
    as_of: date
    coverage: Coverage
    metrics: list[Metric]
    history: list[MonthPoint]

    def get(self, key: str) -> Metric:
        return next(m for m in self.metrics if m.key == key)


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def _end(month: date) -> date:
    return _add_months(month, 1) - timedelta(days=1)


def _utc(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=IST).astimezone(UTC)


def _metric(
    key: str,
    area: Area,
    label: str,
    unit: Unit,
    value: float | None,
    basis: Basis,
    note: str | None = None,
    covers: list[str] | None = None,
    missing: list[str] | None = None,
) -> Metric:
    if value is None:
        basis = Basis.UNKNOWN
    return Metric(
        key=key,
        area=area,
        label=label,
        unit=unit,
        value=value,
        basis=basis,
        note=note,
        covers=covers or [],
        missing=missing or [],
    )


def _ratio(a: float | None, b: float | None) -> float | None:
    return round(a / b, 3) if a is not None and b else None


async def _month_totals(
    user_id: uuid.UUID, session: AsyncSession, month: date, today: date
) -> tuple[int, int, int, int]:
    """(income, spending, invested, essentials) for one month, in paise."""
    last = min(_end(month), today)
    spending = await spending_by_category(user_id, session, month, last)
    income = await income_by_category(user_id, session, month, last)
    invested = sum(spending.get(c, 0) for c in SAVINGS_CATEGORIES)
    spent = sum(v for k, v in spending.items() if k not in SAVINGS_CATEGORIES)
    essentials = sum(
        v
        for k, v in spending.items()
        if k not in NOT_ESSENTIAL and (k not in FLEXIBLE_CATEGORIES or k in ESSENTIAL_FLEXIBLE)
    )
    return sum(income.get(c, 0) for c in INCOME_CATEGORIES), spent, invested, essentials


async def _liquid_history(
    user_id: uuid.UUID, session: AsyncSession, current: int, month_ends: list[date]
) -> dict[date, int]:
    """Savings balances at past month ends: today's balance minus everything since."""
    rows = list(
        await session.execute(
            select(Transaction.occurred_at, Transaction.amount_paise)
            .join(Account, Account.id == Transaction.account_id)
            .where(
                Transaction.user_id == user_id,
                Account.kind != AccountKind.CREDIT_CARD,
                Transaction.origin == TransactionOrigin.IMPORTED,
            )
            # Balances come from the bank: every imported movement counts, excluded or not
            # (the money did move), and manual entries never do.
            .execution_options(include_excluded=True)
        )
    )
    history = {}
    for end in month_ends:
        cutoff = _utc(end + timedelta(days=1))
        after = sum(amount for when, amount in rows if _aware(when) >= cutoff)
        history[end] = current - after
    return history


async def _card_history(
    user_id: uuid.UUID, session: AsyncSession, current: int, month_ends: list[date]
) -> dict[date, int]:
    """Card balances owed at past month ends: today's minus the change since."""
    rows = list(
        await session.execute(
            select(Transaction.occurred_at, Transaction.amount_paise)
            .join(Account, Account.id == Transaction.account_id)
            .where(
                Transaction.user_id == user_id,
                Account.kind == AccountKind.CREDIT_CARD,
                Transaction.origin == TransactionOrigin.IMPORTED,
            )
            # Balances come from the bank: every imported movement counts, excluded or not
            # (the money did move), and manual entries never do.
            .execution_options(include_excluded=True)
        )
    )
    history = {}
    for end in month_ends:
        cutoff = _utc(end + timedelta(days=1))
        # On a card, spending (negative) raises what's owed and payments lower it.
        change_since = sum(-amount for when, amount in rows if _aware(when) >= cutoff)
        history[end] = max(0, current - change_since)
    return history


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


async def financial_profile(
    user_id: uuid.UUID, session: AsyncSession, *, as_of: date
) -> FinancialProfile:
    today = as_of
    cov = await coverage(user_id, session, today)
    facts = {
        row.key: row.value
        for row in await session.scalars(select(UserFact).where(UserFact.user_id == user_id))
    }
    month_start = today.replace(day=1)
    months = [_add_months(month_start, -offset) for offset in range(HISTORY_MONTHS - 1, -1, -1)]
    totals = {m: await _month_totals(user_id, session, m, today) for m in months}
    complete = [m for m in months if m < month_start][-TYPICAL_MONTHS:]
    metrics: list[Metric] = []
    bank = cov.has("bank")
    bank_basis = Basis.DATA

    # ---- cash flow
    income = round(median(totals[m][0] for m in complete)) if bank and complete else None
    income_basis = bank_basis
    if not income and "monthly_income_paise" in facts:
        income, income_basis = int(facts["monthly_income_paise"]), Basis.USER_STATED
    spending = round(median(totals[m][1] for m in complete)) if bank and complete else None
    invested = round(median(totals[m][2] for m in complete)) if bank and complete else None
    essentials = round(median(totals[m][3] for m in complete)) if bank and complete else None
    metrics += [
        _metric(
            "monthly_income", "cash_flow", "Usual monthly income", "paise", income, income_basis
        ),
        _metric(
            "monthly_spending",
            "cash_flow",
            "Usual monthly spending",
            "paise",
            spending,
            bank_basis,
            note="Excludes SIPs, transfers into savings and card bill payments.",
        ),
        _metric(
            "monthly_investing",
            "cash_flow",
            "Usual monthly SIPs and savings transfers",
            "paise",
            invested,
            bank_basis,
            note="Only what leaves your bank accounts; employer EPF isn't included.",
        ),
        _metric(
            "savings_rate",
            "cash_flow",
            "Share of income not spent",
            "ratio",
            _ratio((income or 0) - spending, income) if income and spending is not None else None,
            bank_basis,
        ),
        _metric(
            "monthly_essentials",
            "safety",
            "Usual monthly essentials",
            "paise",
            essentials,
            bank_basis,
            note="Fixed costs plus groceries and transport.",
        ),
    ]

    # ---- safety
    balance = await get_balance(user_id, EmptyInput(), session)
    liquid = balance.total_savings_paise if bank else None
    metrics += [
        _metric(
            "liquid_savings", "safety", "Money in savings accounts", "paise", liquid, bank_basis
        ),
        _metric(
            "emergency_months",
            "safety",
            "Months of essentials covered",
            "months",
            round(liquid / essentials, 1) if liquid is not None and essentials else None,
            bank_basis,
        ),
    ]

    # ---- debt
    cards = [a for a in balance.accounts if a.kind == "credit_card"]
    card_owed = balance.total_credit_card_outstanding_paise if cov.has("cards") else None
    limits = sum(a.credit_limit_paise or 0 for a in cards)
    loans = list(await session.scalars(select(Loan).where(Loan.user_id == user_id)))
    loans_owed = sum(loan.outstanding_paise or 0 for loan in loans) if loans else None
    emis = sum(loan.emi_paise or 0 for loan in loans) if loans else None
    loans_note = None
    if not loans and cov.layer("loans").status == "partial":
        emis = round(
            median(
                [
                    (await spending_by_category(user_id, session, m, _end(m))).get("loan_emi", 0)
                    for m in complete
                ]
            )
        )
        loans_note = "EMIs from your bank statement; the loans' balances aren't known yet."
    elif cov.layer("loans").status == "none":
        loans_owed, emis = 0, 0  # a full bank history with no EMIs: genuinely none
    last_month = _add_months(month_start, -1)
    interest = (await spending_by_category(user_id, session, last_month, _end(last_month))).get(
        "card_interest_fees", 0
    )
    metrics += [
        _metric("card_outstanding", "debt", "Owed on credit cards", "paise", card_owed, Basis.DATA),
        _metric(
            "card_utilisation",
            "debt",
            "Share of card limits in use",
            "ratio",
            _ratio(card_owed, limits),
            Basis.DATA,
        ),
        _metric(
            "card_interest_last_month",
            "debt",
            "Card interest and GST last month",
            "paise",
            interest if cov.has("cards") else None,
            Basis.DATA,
        ),
        _metric(
            "loans_outstanding",
            "debt",
            "Owed on loans",
            "paise",
            loans_owed,
            Basis.DATA,
            note=loans_note,
        ),
        _metric("monthly_emis", "debt", "Monthly EMIs", "paise", emis, Basis.DATA, note=loans_note),
        _metric(
            "emi_to_income",
            "debt",
            "EMIs as a share of income",
            "ratio",
            _ratio(emis, income),
            Basis.DATA,
        ),
    ]

    # ---- investments
    holdings = list(await session.scalars(select(Holding).where(Holding.user_id == user_id)))
    values: dict[uuid.UUID, list[HoldingValue]] = {h.id: [] for h in holdings}
    if holdings:
        for row in await session.scalars(
            select(HoldingValue).where(HoldingValue.holding_id.in_(values))
        ):
            values[row.holding_id].append(row)
    latest = {hid: max(rows, key=lambda r: r.as_of) for hid, rows in values.items() if rows}
    invest_value: float | None
    invest_basis = Basis.DATA
    invest_note = None
    if latest:
        invest_value = sum(v.value_paise for v in latest.values())
        equity = sum(
            v.value_paise
            for h in holdings
            if h.asset_class in EQUITY_CLASSES and (v := latest.get(h.id))
        )
        equity_share = _ratio(equity, invest_value)
        cost = sum(v.invested_paise or 0 for v in latest.values())
    elif "investments_estimate_paise" in facts:
        invest_value, invest_basis = float(facts["investments_estimate_paise"]), Basis.USER_STATED
        equity_share, cost = None, None
        invest_note = "Your own rough estimate; upload a CAS for the real figure."
    else:
        invest_value, equity_share, cost = None, None, None
        if cov.layer("investments").status == "partial":
            invest_note = "SIP payments are visible, but not what the investments are worth."
    metrics += [
        _metric(
            "investments_value",
            "investments",
            "Investments today",
            "paise",
            invest_value,
            invest_basis,
            note=invest_note,
        ),
        _metric("investments_cost", "investments", "Amount put in", "paise", cost, Basis.DATA),
        _metric(
            "equity_share", "investments", "Share in equity", "ratio", equity_share, Basis.DATA
        ),
    ]

    # ---- net worth: from whatever is known, saying what it covers
    parts: list[tuple[str, float | None]] = [
        ("bank accounts", liquid),
        ("investments", invest_value),
        ("credit cards", -card_owed if card_owed is not None else None),
        ("loans", -loans_owed if loans_owed is not None else None),
    ]
    known = [(name, v) for name, v in parts if v is not None]
    missing = [name for name, v in parts if v is None]
    net = sum(v for _, v in known) if known and liquid is not None else None
    net_basis = Basis.USER_STATED if invest_basis == Basis.USER_STATED else Basis.DATA
    metrics.append(
        _metric(
            "net_worth",
            "net_worth",
            "Net worth",
            "paise",
            net,
            net_basis,
            covers=[name for name, _ in known],
            missing=missing,
            note=f"Without {', '.join(missing)}." if missing and net is not None else None,
        )
    )

    # ---- protection
    policies = list(
        await session.scalars(select(InsurancePolicy).where(InsurancePolicy.user_id == user_id))
    )
    user = await session.get(User, user_id)
    members = []
    if user is not None and user.household_id is not None:
        members = list(
            await session.scalars(
                select(HouseholdMember).where(HouseholdMember.household_id == user.household_id)
            )
        )
    has_policies = bool(policies)
    life = sum(p.cover_paise for p in policies if p.kind == "term_life") if has_policies else None
    own_health = (
        max(
            (p.cover_paise for p in policies if p.kind == "health" and not p.employer_provided),
            default=0,
        )
        if has_policies
        else (0 if facts.get("has_health_insurance") is False else None)
    )
    employer_health = (
        max(
            (p.cover_paise for p in policies if p.kind == "health" and p.employer_provided),
            default=0,
        )
        if has_policies
        else None
    )
    insured = {i for p in policies if p.kind == "health" for i in p.insured_member_ids}
    dependents = [m for m in members if m.is_dependent]
    uncovered = (
        sum(1 for m in dependents if str(m.id) not in insured) if has_policies and members else None
    )
    no_nominee = sum(1 for p in policies if p.nominee_set is False) if has_policies else None
    mixed = (
        sum(
            (p.premium_paise or 0) * (12 if p.premium_frequency == "monthly" else 1)
            for p in policies
            if p.kind in MIXED_POLICIES
        )
        if has_policies
        else None
    )
    protection_basis = (
        Basis.DATA
        if has_policies
        else Basis.USER_STATED
        if own_health is not None
        else Basis.UNKNOWN
    )
    metrics += [
        _metric("life_cover", "protection", "Term life cover", "paise", life, protection_basis),
        _metric(
            "life_cover_multiple",
            "protection",
            "Life cover as years of income",
            "ratio",
            _ratio(life, income * 12 if income else None),
            protection_basis,
        ),
        _metric(
            "own_health_cover",
            "protection",
            "Health cover of your own",
            "paise",
            own_health,
            protection_basis,
            note="Not counting employer cover, which ends with the job.",
        ),
        _metric(
            "employer_health_cover",
            "protection",
            "Employer health cover",
            "paise",
            employer_health,
            protection_basis,
        ),
        _metric(
            "dependents",
            "protection",
            "People who depend on your income",
            "count",
            len(dependents) if members else None,
            Basis.USER_STATED,
        ),
        _metric(
            "dependents_without_health_cover",
            "protection",
            "Dependents not on any health policy",
            "count",
            uncovered,
            protection_basis,
        ),
        _metric(
            "policies_without_nominee",
            "protection",
            "Policies with no nominee",
            "count",
            no_nominee,
            protection_basis,
        ),
        _metric(
            "mixed_policy_premiums_yearly",
            "protection",
            "Yearly premiums on insurance-investment policies",
            "paise",
            mixed,
            protection_basis,
            note="Endowment, money-back and ULIP policies: usually costly as both.",
        ),
    ]

    # ---- goals
    goals = await goal_progress(user_id, session, today)
    metrics.append(
        _metric(
            "goals_on_track",
            "goals",
            "Goals on track",
            "ratio",
            # Goals without an amount or a date can't be judged either way.
            _ratio(
                sum(1 for g in goals if g.status in ("on_track", "done")),
                sum(1 for g in goals if g.status in ("on_track", "done", "behind")),
            )
            if any(g.status in ("on_track", "done", "behind") for g in goals)
            else None,
            Basis.DATA,
            note=None if goals else "No goals set yet.",
        )
    )

    history = await _history(
        user_id, session, months, totals, liquid, card_owed, loans, values, holdings, today
    )
    return FinancialProfile(as_of=today, coverage=cov, metrics=metrics, history=history)


async def _history(
    user_id: uuid.UUID,
    session: AsyncSession,
    months: list[date],
    totals: dict[date, tuple[int, int, int, int]],
    liquid_now: int | None,
    card_now: int | None,
    loans: list[Loan],
    values: dict[uuid.UUID, list[HoldingValue]],
    holdings: list[Holding],
    today: date,
) -> list[MonthPoint]:
    ends = [min(_end(m), today) for m in months]
    liquid = (
        await _liquid_history(user_id, session, liquid_now, ends) if liquid_now is not None else {}
    )
    cards = await _card_history(user_id, session, card_now, ends) if card_now is not None else {}
    points = []
    for month, end in zip(months, ends, strict=True):
        income, spent, invested, _ = totals[month]
        covers: list[str] = []
        net: int | None = None
        parts: dict[str, int] = {}
        if end in liquid:
            parts["bank"] = liquid[end]
            covers = ["bank accounts"]
            if holdings:
                parts["investments"] = sum(
                    max(
                        (v for v in values[h.id] if v.as_of <= end), key=lambda v: v.as_of
                    ).value_paise
                    for h in holdings
                    if any(v.as_of <= end for v in values[h.id])
                )
                covers.append("investments")
            if end in cards:
                parts["cards"] = cards[end]
                covers.append("credit cards")
            if loans:
                owed = 0
                for loan in loans:
                    if (
                        loan.start_date
                        and loan.tenure_months
                        and loan.interest_rate_bps is not None
                    ):
                        paid = (
                            (end.year - loan.start_date.year) * 12
                            + end.month
                            - loan.start_date.month
                        )
                        if paid >= 0:
                            owed += outstanding(
                                loan.principal_paise,
                                loan.interest_rate_bps / 10_000,
                                loan.tenure_months,
                                paid,
                            )
                parts["loans"] = owed
                covers.append("loans")
            net = (
                parts["bank"]
                + parts.get("investments", 0)
                - parts.get("cards", 0)
                - parts.get("loans", 0)
            )
        partial = end == today and month == today.replace(day=1)
        points.append(
            MonthPoint(
                month=month,
                partial=partial,
                income_paise=income if liquid_now is not None else None,
                spending_paise=spent if liquid_now is not None else None,
                invested_paise=invested if liquid_now is not None else None,
                # A month in progress has its salary but only part of its spending.
                savings_rate=_ratio(income - spent, income) if income and not partial else None,
                net_worth_paise=net,
                net_worth_covers=covers,
                bank_paise=parts.get("bank"),
                investments_paise=parts.get("investments"),
                cards_paise=parts.get("cards"),
                loans_paise=parts.get("loans"),
            )
        )
    await _store_snapshots(user_id, session, points, today)
    return points


async def _store_snapshots(
    user_id: uuid.UUID, session: AsyncSession, points: list[MonthPoint], today: date
) -> None:
    """Keep completed months, so trends don't need recomputing (the current month changes)."""
    month_start = today.replace(day=1)
    existing = {
        (row.month, row.key)
        for row in await session.scalars(
            select(MetricSnapshot).where(MetricSnapshot.user_id == user_id)
        )
    }
    for point in points:
        if point.month >= month_start:
            continue
        for key, value, covers in (
            ("net_worth", point.net_worth_paise, point.net_worth_covers),
            ("savings_rate", point.savings_rate, []),
            ("monthly_spending", point.spending_paise, []),
            ("monthly_income", point.income_paise, []),
        ):
            if (point.month, key) in existing:
                continue
            session.add(
                MetricSnapshot(
                    user_id=user_id,
                    month=point.month,
                    key=key,
                    value=float(value) if value is not None else None,
                    basis=(Basis.DATA if value is not None else Basis.UNKNOWN).value,
                    note=f"Covers {', '.join(covers)}." if covers else None,
                )
            )
    await session.flush()


class ProfileWithAssessments(FinancialProfile):
    # Verdicts computed in code (app/metrics/assessments.py), e.g. whether life cover is enough.
    assessments: list[Any] = []


async def financial_profile_tool(
    user_id: uuid.UUID, _input: object, session: AsyncSession
) -> ProfileWithAssessments:
    """The agent's get_financial_profile tool: the whole profile as of today in India, with
    the code's verdicts on protection and investing, so the model doesn't judge cover alone."""
    from app.domain.clock import today_ist
    from app.metrics.assessments import assessments

    profile = await financial_profile(user_id, session, as_of=today_ist())
    return ProfileWithAssessments(
        **profile.model_dump(), assessments=[a.model_dump() for a in assessments(profile)]
    )
