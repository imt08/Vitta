"""Budgets for flexible spending: proposed in code, adjusted by talking, tracked every day.

A budget here covers only what someone actually decides day to day, in a few envelopes
(food, groceries, shopping, transport, fun, other). Rent, EMIs and insurance are commitments,
and SIPs are savings, so they're context rather than budget lines.

The proposal starts from what the person really spends (the average of the last three
complete months), then checks it fits: income minus fixed costs minus a savings set-aside.
If it doesn't, discretionary envelopes are trimmed, by at most 20%, because a budget that
demands a sudden halving gets ignored. Essentials are barely touched. If it still doesn't fit,
the report says so plainly instead of pretending.
"""

import calendar
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import BudgetLine
from app.domain.clock import today_ist
from app.domain.money import format_inr_whole
from app.tools.finance import (
    INCOME_CATEGORIES,
    income_by_category,
    spending_by_category,
    spending_split_by_category,
)
from app.tools.schemas import BudgetLineView, BudgetReport, Envelope, SetBudgetInput

DEFAULT_SAVINGS_SHARE = 0.20  # until the user sets a savings target (Step C4)
SAVINGS_CATEGORIES = frozenset({"investment_sip", "investment_other"})
ROUND_TO_PAISE = 50_000  # ₹500
HISTORY_MONTHS = 3


@dataclass(frozen=True)
class EnvelopeSpec:
    key: Envelope
    label: str
    categories: frozenset[str]
    max_trim: float  # how much a proposal may cut below the usual spend


ENVELOPES: tuple[EnvelopeSpec, ...] = (
    EnvelopeSpec(
        "food", "Food delivery and eating out", frozenset({"food_delivery", "dining_out"}), 0.20
    ),
    EnvelopeSpec("groceries", "Groceries", frozenset({"groceries"}), 0.05),
    EnvelopeSpec(
        "shopping",
        "Shopping",
        frozenset({"shopping_discretionary", "shopping_essentials", "electronics"}),
        0.20,
    ),
    EnvelopeSpec("transport", "Transport", frozenset({"transport", "fuel"}), 0.05),
    EnvelopeSpec(
        "fun",
        "Fun and subscriptions",
        frozenset(
            {
                "leisure",
                "travel_booking",
                "wellness_fitness",
                "subscription_entertainment",
                "subscription_productivity",
            }
        ),
        0.20,
    ),
    EnvelopeSpec(
        "other", "Friends, gifts and other", frozenset({"friend_transfer", "gifts_charity"}), 0.20
    ),
)
ENVELOPE_BY_KEY: dict[str, EnvelopeSpec] = {spec.key: spec for spec in ENVELOPES}
FLEXIBLE_CATEGORIES = frozenset().union(*(spec.categories for spec in ENVELOPES))


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def _round(paise: int) -> int:
    """To the nearest ₹500, and never below ₹500 for something the person does spend on."""
    if paise <= 0:
        return 0
    return max(ROUND_TO_PAISE, (paise + ROUND_TO_PAISE // 2) // ROUND_TO_PAISE * ROUND_TO_PAISE)


def _round_down(paise: int) -> int:
    return max(ROUND_TO_PAISE, paise // ROUND_TO_PAISE * ROUND_TO_PAISE) if paise > 0 else 0


@dataclass(frozen=True)
class _Baseline:
    typical_by_envelope: dict[str, int]
    typical_income: int
    typical_fixed: int
    savings_set_aside: int

    @property
    def room(self) -> int:
        return self.typical_income - self.typical_fixed - self.savings_set_aside


async def _baseline(user_id: uuid.UUID, session: AsyncSession, today: date) -> _Baseline:
    month_start = today.replace(day=1)
    start = _add_months(month_start, -HISTORY_MONTHS)
    end = month_start - timedelta(days=1)
    spending = await spending_by_category(user_id, session, start, end)
    income = await income_by_category(user_id, session, start, end)
    # Usual spend per envelope is the median month, so one unusual month (a phone, a holiday)
    # doesn't become the budget.
    monthly: list[dict[str, int]] = []
    for offset in range(HISTORY_MONTHS, 0, -1):
        first = _add_months(month_start, -offset)
        last = _add_months(first, 1) - timedelta(days=1)
        monthly.append(await spending_by_category(user_id, session, first, last))
    typical_income = round(sum(income.get(c, 0) for c in INCOME_CATEGORIES) / HISTORY_MONTHS)
    if typical_income == 0:  # a first salary this month: work from what's come in so far
        current = await income_by_category(user_id, session, month_start, today)
        typical_income = sum(current.get(c, 0) for c in INCOME_CATEGORIES)
    typical: dict[str, int] = {
        spec.key: round(median(sum(month.get(c, 0) for c in spec.categories) for month in monthly))
        for spec in ENVELOPES
    }
    fixed = round(
        sum(
            amount
            for category, amount in spending.items()
            if category not in FLEXIBLE_CATEGORIES and category not in SAVINGS_CATEGORIES
        )
        / HISTORY_MONTHS
    )
    invested = round(sum(spending.get(c, 0) for c in SAVINGS_CATEGORIES) / HISTORY_MONTHS)
    set_aside = max(round(typical_income * DEFAULT_SAVINGS_SHARE), invested)
    return _Baseline(typical, typical_income, fixed, set_aside)


def propose(baseline: _Baseline) -> tuple[dict[str, int], list[str]]:
    """Proposed amount per envelope, and notes explaining any trimming."""
    proposal = {key: _round(amount) for key, amount in baseline.typical_by_envelope.items()}
    proposal = {key: amount for key, amount in proposal.items() if amount > 0}
    notes: list[str] = []
    over = sum(proposal.values()) - baseline.room
    if over > 0:
        trimmable = {
            key: round(amount * ENVELOPE_BY_KEY[key].max_trim) for key, amount in proposal.items()
        }
        available = sum(trimmable.values())
        share = min(1.0, over / available) if available else 0.0
        for key, room_to_trim in trimmable.items():
            if room_to_trim:
                proposal[key] = _round_down(proposal[key] - round(room_to_trim * share))
        notes.append(
            "Your usual spending is more than what's left after fixed costs and saving 20%, "
            "so food, shopping and fun are proposed a little below what you usually spend."
        )
        still_over = sum(proposal.values()) - baseline.room
        if still_over > 0:
            notes.append(
                f"Even trimmed, this budget is {format_inr_whole(still_over)} more than "
                "that room. Closing the gap fully would mean a bigger change than a budget "
                "should ask for in one go."
            )
    return proposal, notes


def _status(
    recurring: int, everyday: int, budget: int, elapsed: float
) -> tuple[Literal["ok", "watch", "over"], int | None]:
    """Over: past the budget. Watch: on pace to pass it by more than 10%. The pace projects
    only day-to-day spending; a subscription that has already landed is counted once."""
    spent = recurring + everyday
    on_pace = recurring + round(everyday / elapsed) if elapsed >= 0.2 else None
    if budget and spent > budget:
        return "over", on_pace
    if budget and on_pace is not None and on_pace > budget * 1.1:
        return "watch", on_pace
    return "ok", on_pace


async def budget_report(
    user_id: uuid.UUID, _input: object, session: AsyncSession, *, as_of: date | None = None
) -> BudgetReport:
    today = as_of or today_ist()
    baseline = await _baseline(user_id, session, today)
    stored = {
        line.envelope: line
        for line in await session.scalars(select(BudgetLine).where(BudgetLine.user_id == user_id))
    }
    notes: list[str] = []
    if stored:
        amounts = {key: line.amount_paise for key, line in stored.items()}
        sources = {key: line.source for key, line in stored.items()}
    else:
        amounts, notes = propose(baseline)
        sources = {key: "proposed" for key in amounts}

    month_start = today.replace(day=1)
    days = calendar.monthrange(today.year, today.month)[1]
    days_left = days - today.day
    elapsed = today.day / days
    recurring_now, everyday_now = await spending_split_by_category(
        user_id, session, month_start, today
    )

    lines: list[BudgetLineView] = []
    warnings: list[str] = []
    for spec in ENVELOPES:
        if spec.key not in amounts:
            continue
        budget = amounts[spec.key]
        recurring = sum(recurring_now.get(c, 0) for c in spec.categories)
        everyday = sum(everyday_now.get(c, 0) for c in spec.categories)
        spent = recurring + everyday
        status, on_pace = _status(recurring, everyday, budget, elapsed)
        used = round(spent / budget * 100) if budget else 0
        if status == "over" and spent - budget >= max(20_000, round(budget * 0.05)):
            warnings.append(
                f"{spec.label} is over budget: {format_inr_whole(spent)} of "
                f"{format_inr_whole(budget)}."
            )
        elif status == "watch":
            warnings.append(
                f"{spec.label} is at {used}% with {days_left} days left, on pace for about "
                f"{format_inr_whole(on_pace or spent)} against {format_inr_whole(budget)}."
            )
        lines.append(
            BudgetLineView(
                envelope=spec.key,
                label=spec.label,
                budget_paise=budget,
                typical_month_paise=baseline.typical_by_envelope[spec.key],
                spent_this_month_paise=spent,
                used_pct=used,
                on_pace_for_paise=on_pace,
                status=status,
                source="user" if sources.get(spec.key) == "user" else "proposed",
            )
        )
    return BudgetReport(
        status="active" if stored else "proposed",
        month=month_start.strftime("%B %Y"),
        days_left_in_month=days_left,
        typical_income_paise=baseline.typical_income,
        typical_fixed_costs_paise=baseline.typical_fixed,
        savings_set_aside_paise=baseline.savings_set_aside,
        room_for_flexible_paise=baseline.room,
        total_budget_paise=sum(line.budget_paise for line in lines),
        lines=lines,
        warnings=warnings,
        notes=notes,
    )


async def set_budget(
    user_id: uuid.UUID, changes: SetBudgetInput, session: AsyncSession, *, as_of: date | None = None
) -> BudgetReport:
    """Save the budget: the first time, the whole proposal with the requested changes."""
    today = as_of or today_ist()
    existing = {
        line.envelope: line
        for line in await session.scalars(select(BudgetLine).where(BudgetLine.user_id == user_id))
    }
    if not existing:
        proposal, _ = propose(await _baseline(user_id, session, today))
        for key, amount in proposal.items():
            line = BudgetLine(user_id=user_id, envelope=key, amount_paise=amount, source="proposed")
            session.add(line)
            existing[key] = line
    for change in changes.changes:
        amount = change.amount_rupees * 100
        if change.envelope in existing:
            existing[change.envelope].amount_paise = amount
            existing[change.envelope].source = "user"
        else:
            line = BudgetLine(
                user_id=user_id, envelope=change.envelope, amount_paise=amount, source="user"
            )
            session.add(line)
            existing[change.envelope] = line
    await session.flush()
    return await budget_report(user_id, None, session, as_of=today)
