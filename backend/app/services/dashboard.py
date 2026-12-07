"""The Home dashboard: every widget's data, computed in code from the shared layers.

It builds on the glance (safe to spend, budget, dues, goals, insight, next step), the
financial profile (money, net worth, coverage) and the savings plan, so every figure matches
what the chat would say, and adds what the charts need: this week day by day, the month's
cumulative spending against the ideal pace, big expenses made and planned, and recent
transactions. Each widget can tell from `coverage` whether to show data or an empty state.
"""

import calendar
import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.presentation import category_label
from app.db.models import InsurancePolicy, Transaction
from app.domain.clock import IST
from app.metrics.assessments import assessments
from app.metrics.profile import financial_profile
from app.services.glance import Glance, build_glance
from app.tools.budget import FLEXIBLE_CATEGORIES
from app.tools.finance import NOT_SPENDING_CATEGORIES, get_balance, get_upcoming_bills
from app.tools.savings import SAVINGS_CATEGORIES, savings_plan
from app.tools.schemas import EmptyInput, UpcomingBillsInput

BIG_ITEMS = 5
RECENT_ITEMS = 6


class DayPoint(BaseModel):
    day: date
    spent_paise: int  # flexible (budgeted) spending that day


class PacePoint(BaseModel):
    day: int  # day of the month
    spent_paise: int | None  # cumulative flexible spending; None for days still to come
    ideal_paise: int  # the budget spread evenly up to this day


class Money(BaseModel):
    savings_paise: int | None
    card_owed_paise: int | None
    card_available_paise: int | None
    investments_paise: int | None
    investments_basis: str
    net_worth_paise: int | None
    net_worth_basis: str
    net_worth_covers: list[str]
    net_worth_missing: list[str]


class BigItem(BaseModel):
    name: str
    amount_paise: int
    day: date
    kind: Literal["made", "planned"]
    category: str | None = None


class RecentItem(BaseModel):
    transaction_id: uuid.UUID
    name: str
    amount_paise: int  # negative for money out
    occurred_at: datetime
    category: str
    channel: str | None


class SavingsWidget(BaseModel):
    target_paise: int
    target_source: str
    saved_this_month_paise: int


class Protection(BaseModel):
    status: Literal["ok", "gaps", "unknown"]
    summary: str
    renewals: list[BigItem]  # policies renewing in the next 30 days


class CoverageItem(BaseModel):
    key: str
    label: str
    status: str
    unlock: str | None


class Dashboard(BaseModel):
    as_of: date
    glance: Glance
    week: list[DayPoint]  # Monday to Sunday of this week
    week_spent_paise: int
    week_allowance_paise: int
    month_spent_paise: int  # flexible spending so far
    month_budget_paise: int
    pace: list[PacePoint]
    money: Money
    big_expenses: list[BigItem]
    recent: list[RecentItem]
    savings: SavingsWidget
    protection: Protection
    coverage: list[CoverageItem]


def _utc(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=IST).astimezone(UTC)


async def _flexible_by_day(
    user_id: uuid.UUID, session: AsyncSession, first: date, last: date
) -> dict[date, int]:
    rows = await session.scalars(
        select(Transaction).where(
            Transaction.user_id == user_id,
            Transaction.amount_paise < 0,
            Transaction.category.in_(FLEXIBLE_CATEGORIES),
            Transaction.occurred_at >= _utc(first),
            Transaction.occurred_at < _utc(last + timedelta(days=1)),
        )
    )
    totals: dict[date, int] = {}
    for row in rows:
        day = row.occurred_at.astimezone(IST).date()
        totals[day] = totals.get(day, 0) - row.amount_paise
    return totals


async def build_dashboard(user_id: uuid.UUID, session: AsyncSession, *, as_of: date) -> Dashboard:
    today = as_of
    glance = await build_glance(user_id, session, as_of=today)
    profile = await financial_profile(user_id, session, as_of=today)
    month_start = today.replace(day=1)
    days_in_month = calendar.monthrange(today.year, today.month)[1]

    # ---- this week, Monday to Sunday
    monday = today - timedelta(days=today.weekday())
    by_day = await _flexible_by_day(user_id, session, min(monday, month_start), today)
    week = [
        DayPoint(
            day=monday + timedelta(days=i), spent_paise=by_day.get(monday + timedelta(days=i), 0)
        )
        for i in range(7)
    ]
    week_spent = sum(point.spent_paise for point in week if point.day <= today)

    # ---- the month against the budget's even pace
    budget_total = glance.budget.total_budget_paise
    pace: list[PacePoint] = []
    running = 0
    for day_number in range(1, days_in_month + 1):
        day = month_start.replace(day=day_number)
        if day <= today:
            running += by_day.get(day, 0)
        pace.append(
            PacePoint(
                day=day_number,
                spent_paise=running if day <= today else None,
                ideal_paise=round(budget_total * day_number / days_in_month),
            )
        )

    # ---- money
    def metric(key: str) -> tuple[int | None, str]:
        m = profile.get(key)
        return (round(m.value) if m.value is not None else None), m.basis.value

    savings_value, _ = metric("liquid_savings")
    card_owed, _ = metric("card_outstanding")
    investments, investments_basis = metric("investments_value")
    net, net_basis = metric("net_worth")
    limits = None
    if card_owed is not None:
        balance = await get_balance(user_id, EmptyInput(), session)
        limits = sum(a.available_credit_paise or 0 for a in balance.accounts)
    net_metric = profile.get("net_worth")
    money = Money(
        savings_paise=savings_value,
        card_owed_paise=card_owed,
        card_available_paise=limits,
        investments_paise=investments,
        investments_basis=investments_basis,
        net_worth_paise=net,
        net_worth_basis=net_basis,
        net_worth_covers=net_metric.covers,
        net_worth_missing=net_metric.missing,
    )

    # ---- big expenses: made so far this month, and still to come
    made_rows = list(
        await session.scalars(
            select(Transaction).where(
                Transaction.user_id == user_id,
                Transaction.amount_paise < 0,
                Transaction.category.not_in(NOT_SPENDING_CATEGORIES),
                Transaction.category.not_in(SAVINGS_CATEGORIES),
                Transaction.occurred_at >= _utc(month_start),
                Transaction.occurred_at < _utc(today + timedelta(days=1)),
            )
        )
    )
    made = [
        BigItem(
            name=row.description_clean or row.merchant or "Payment",
            amount_paise=-row.amount_paise,
            day=row.occurred_at.astimezone(IST).date(),
            kind="made",
            category=category_label(row.category or "other"),
        )
        for row in sorted(made_rows, key=lambda r: r.amount_paise)[:BIG_ITEMS]
    ]
    month_end = month_start.replace(day=days_in_month)
    planned = [
        BigItem(name=due.name, amount_paise=due.amount_paise, day=due.due_date, kind="planned")
        for due in glance.dues
        if due.due_date <= month_end
    ]
    # Bills later this month that are beyond the glance's seven-day window.
    seen = {(item.name, item.day) for item in planned}
    for bill in await get_upcoming_bills(
        user_id,
        UpcomingBillsInput(horizon_days=max(1, (month_end - today).days)),
        session,
        as_of=today,
    ):
        day = bill.next_expected_at.astimezone(IST).date()
        if (bill.name, day) not in seen and day <= month_end:
            planned.append(
                BigItem(name=bill.name, amount_paise=bill.amount_paise, day=day, kind="planned")
            )
    planned = sorted(planned, key=lambda item: item.amount_paise, reverse=True)[:BIG_ITEMS]

    # ---- recent transactions
    recent_rows = list(
        await session.scalars(
            select(Transaction)
            .where(Transaction.user_id == user_id)
            .order_by(Transaction.occurred_at.desc())
            .limit(RECENT_ITEMS)
        )
    )
    recent = [
        RecentItem(
            transaction_id=row.id,
            name=row.description_clean or row.merchant or "Transaction",
            amount_paise=row.amount_paise,
            occurred_at=row.occurred_at,
            category=category_label(row.category or "other"),
            channel=row.channel,
        )
        for row in recent_rows
    ]

    # ---- savings this month
    plan = await savings_plan(user_id, None, session, as_of=today)
    savings = SavingsWidget(
        target_paise=plan.monthly_target_paise,
        target_source=plan.target_source,
        saved_this_month_paise=plan.saved_this_month_paise,
    )

    # ---- protection: the code's verdict, and renewals coming up
    verdict = next(a for a in assessments(profile) if a.area == "protection")
    renewals = [
        BigItem(
            name=f"{policy.insurer} ({policy.kind.replace('_', ' ')})",
            amount_paise=policy.premium_paise or 0,
            day=policy.renewal_date,
            kind="planned",
        )
        for policy in await session.scalars(
            select(InsurancePolicy).where(InsurancePolicy.user_id == user_id)
        )
        if policy.renewal_date and today <= policy.renewal_date <= today + timedelta(days=30)
    ]
    protection = Protection(
        status="unknown" if verdict.met is None else "ok" if verdict.met else "gaps",
        summary=verdict.summary,
        renewals=renewals,
    )

    return Dashboard(
        as_of=today,
        glance=glance,
        week=week,
        week_spent_paise=week_spent,
        week_allowance_paise=glance.safe_to_spend.daily_pace_paise * 7,
        month_spent_paise=running,
        month_budget_paise=budget_total,
        pace=pace,
        money=money,
        big_expenses=made + planned,
        recent=recent,
        savings=savings,
        protection=protection,
        coverage=[
            CoverageItem(key=layer.key, label=layer.label, status=layer.status, unlock=layer.unlock)
            for layer in profile.coverage.layers
        ],
    )
