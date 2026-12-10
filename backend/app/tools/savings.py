"""Savings planning: a monthly target, goals with dates, and progress from real transfers.

Saving means SIPs and transfers into savings (RD instalments, moves to a savings pot). A goal's
progress is what the user said they already had when they set it, plus the transfers into
savings *since then* whose text names the goal: an IMPS remark "EUROPE TRIP" counts towards a
goal called "Europe trip". That word matching is deliberately simple; the data pipeline can
replace it with something smarter without changing anything that reads progress.

Until the user sets a monthly target, Vitta suggests 20% of usual income. Safe-to-spend and
budgets both use whichever applies, so the whole app agrees on one number.
"""

import math
import re
import uuid
from datetime import UTC, date, datetime, timedelta
from statistics import median
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Goal, Transaction, User
from app.domain.clock import today_ist
from app.domain.enums import GoalStatus
from app.domain.money import format_inr_whole
from app.tools.finance import INCOME_CATEGORIES, income_by_category, spending_by_category
from app.tools.schemas import GoalProgressView, SavingsPlan, SetSavingsTargetInput

SUGGESTED_SAVINGS_SHARE = 0.20
SAVINGS_CATEGORIES = frozenset({"investment_sip", "investment_other", "savings_transfer"})
GOAL_TRANSFER_CATEGORIES = ("savings_transfer",)
HISTORY_MONTHS = 3
_STOPWORDS = frozenset(
    {
        "fund",
        "funds",
        "save",
        "saving",
        "savings",
        "goal",
        "money",
        "monthly",
        "month",
        "year",
        "this",
        "that",
        "with",
        "from",
        "into",
        "towards",
        "plan",
        "for",
        "the",
        "and",
        "my",
        # Amounts don't name a goal.
        "lakh",
        "lakhs",
        "crore",
        "crores",
        "thousand",
        "rupees",
    }
)


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def goal_terms(description: str) -> set[str]:
    """The words that identify a goal in a transfer's text: "Europe trip" -> {europe, trip}."""
    words = re.findall(r"[a-z]+", description.lower())
    return {word for word in words if len(word) >= 4 and word not in _STOPWORDS}


def _matches(terms: set[str], tx: Transaction) -> bool:
    text = f"{tx.description_raw} {tx.counterparty or ''}".lower()
    return any(re.search(rf"\b{re.escape(term)}\b", text) for term in terms)


async def typical_income(user_id: uuid.UUID, session: AsyncSession, today: date) -> int:
    month_start = today.replace(day=1)
    start = _add_months(month_start, -HISTORY_MONTHS)
    income = await income_by_category(user_id, session, start, month_start - timedelta(days=1))
    typical = round(sum(income.get(c, 0) for c in INCOME_CATEGORIES) / HISTORY_MONTHS)
    if typical == 0:  # a first salary this month
        current = await income_by_category(user_id, session, month_start, today)
        typical = sum(current.get(c, 0) for c in INCOME_CATEGORIES)
    return typical


async def monthly_target(
    user_id: uuid.UUID, session: AsyncSession, today: date
) -> tuple[int, Literal["user", "suggested"]]:
    """The user's own savings target, or the suggested 20% of usual income."""
    user = await session.get(User, user_id)
    if user is not None and user.savings_target_paise is not None:
        return user.savings_target_paise, "user"
    income = await typical_income(user_id, session, today)
    return round(income * SUGGESTED_SAVINGS_SHARE), "suggested"


async def saved_between(
    user_id: uuid.UUID, session: AsyncSession, date_from: date, date_to: date
) -> int:
    spending = await spending_by_category(user_id, session, date_from, date_to)
    return sum(spending.get(c, 0) for c in SAVINGS_CATEGORIES)


async def goal_progress(
    user_id: uuid.UUID,
    session: AsyncSession,
    today: date,
    goal_status: GoalStatus = GoalStatus.ACTIVE,
) -> list[GoalProgressView]:
    goals = list(
        await session.scalars(
            select(Goal)
            .where(Goal.user_id == user_id, Goal.status == goal_status)
            .order_by(Goal.created_at)
        )
    )
    if not goals:
        return []
    earliest = min(goal.created_at for goal in goals)
    transfers = list(
        await session.scalars(
            select(Transaction).where(
                Transaction.user_id == user_id,
                Transaction.category.in_(GOAL_TRANSFER_CATEGORIES),
                Transaction.amount_paise < 0,
                Transaction.occurred_at >= _aware(earliest),
            )
        )
    )
    # "Recent" is the last three complete months: this month's transfer may not be in yet.
    history_start = datetime.combine(
        _add_months(today.replace(day=1), -HISTORY_MONTHS), datetime.min.time(), tzinfo=UTC
    )
    history_end = datetime.combine(today.replace(day=1), datetime.min.time(), tzinfo=UTC)
    views = []
    for goal in goals:
        terms = goal_terms(goal.description)
        matched = [
            tx
            for tx in transfers
            if terms and _matches(terms, tx) and _aware(tx.occurred_at) >= _aware(goal.created_at)
        ]
        saved = (goal.progress_amount_paise or 0) + sum(-tx.amount_paise for tx in matched)
        recent = round(
            sum(
                -tx.amount_paise
                for tx in matched
                if history_start <= _aware(tx.occurred_at) < history_end
            )
            / HISTORY_MONTHS
        )
        target, target_date = goal.target_amount_paise, goal.target_date
        remaining = max(0, target - saved) if target is not None else None
        months_left = max(1, math.ceil((target_date - today).days / 30.4)) if target_date else None
        needed = (
            math.ceil(remaining / months_left)
            if remaining is not None and months_left is not None
            else None
        )
        if target is None:
            status: Literal["on_track", "behind", "done", "no_target", "no_date"] = "no_target"
        elif remaining == 0:
            status = "done"
        elif needed is None:
            status = "no_date"
        elif needed is not None and recent >= needed * 0.95:
            status = "on_track"
        else:
            status = "behind"
        views.append(
            GoalProgressView(
                goal_id=goal.id,
                description=goal.description,
                target_amount_paise=target,
                target_date=target_date,
                saved_paise=saved,
                remaining_paise=remaining,
                months_left=months_left,
                needed_per_month_paise=needed,
                recent_monthly_paise=recent,
                status=status,
            )
        )
    return views


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


async def savings_plan(
    user_id: uuid.UUID, _input: object, session: AsyncSession, *, as_of: date | None = None
) -> SavingsPlan:
    today = as_of or today_ist()
    month_start = today.replace(day=1)
    target, source = await monthly_target(user_id, session, today)
    saved_now = await saved_between(user_id, session, month_start, today)
    history = [
        await saved_between(
            user_id,
            session,
            _add_months(month_start, -offset),
            _add_months(month_start, -offset + 1) - timedelta(days=1),
        )
        for offset in range(HISTORY_MONTHS, 0, -1)
    ]
    goals = await goal_progress(user_id, session, today)
    goals_need = sum(g.needed_per_month_paise or 0 for g in goals if g.status != "done")
    notes: list[str] = []
    if source == "suggested":
        notes.append("No savings target set yet; this suggests 20% of usual income.")
    if goals_need > target:
        notes.append(
            f"Your goals need about {format_inr_whole(goals_need)} a month, more than the "
            f"{format_inr_whole(target)} target."
        )
    if any(g.status == "behind" for g in goals):
        notes.append("At least one goal is behind: recent transfers are below what it needs.")
    return SavingsPlan(
        monthly_target_paise=target,
        target_source=source,
        typical_income_paise=await typical_income(user_id, session, today),
        saved_this_month_paise=saved_now,
        typical_monthly_saving_paise=round(median(history)) if history else 0,
        still_to_save_this_month_paise=max(0, max(target, goals_need) - saved_now),
        goals=goals,
        goals_need_per_month_paise=goals_need,
        target_covers_goals=target >= goals_need,
        notes=notes,
    )


async def set_savings_target(
    user_id: uuid.UUID,
    target: SetSavingsTargetInput,
    session: AsyncSession,
    *,
    as_of: date | None = None,
) -> SavingsPlan:
    user = await session.get(User, user_id)
    if user is None:
        raise ValueError("unknown user")
    user.savings_target_paise = target.amount_rupees * 100
    await session.flush()
    return await savings_plan(user_id, None, session, as_of=as_of)
