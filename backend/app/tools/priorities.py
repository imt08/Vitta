"""Where savings should go first: an ordered checklist, computed from the data.

The order is the common personal-finance sequence, adapted for India:

1. Starter buffer: savings cover a month of essentials, so one surprise doesn't become debt.
2. High-interest debt: a credit card balance carried at ~45% a year costs more than almost
   any saving earns, so paying it off comes before building more savings.
3. Emergency fund: three months of essentials (six with irregular income).
4. Insurance: health cover, and term life cover if anyone depends on the income. Premiums
   show up in the data; employer health cover doesn't, so a missing premium is a question
   ("check"), never an assumption.
5. Long-term investing: regular SIPs of roughly a tenth of income or more.
6. Goals: on track.

The first step that isn't in place is the next step. Vitta talks in categories (an emergency
fund in a savings account or liquid fund, a broad index fund SIP) and never names a specific
fund, stock or policy: in India that is investment advice, regulated by SEBI.
"""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from statistics import median
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Transaction
from app.domain.clock import today_ist
from app.domain.money import format_inr_whole
from app.tools.budget import ENVELOPE_BY_KEY, FLEXIBLE_CATEGORIES
from app.tools.finance import card_dues, get_balance, income_by_category, spending_by_category
from app.tools.savings import (
    SAVINGS_CATEGORIES,
    goal_progress,
    monthly_target,
    typical_income,
)
from app.tools.schemas import EmptyInput, PriorityKey, PriorityStep, SavingsPriorities

HISTORY_MONTHS = 3
STARTER_MONTHS = 1
STARTER_CAP_PAISE = 3_000_000  # ₹30,000: a starter buffer is small on purpose
EMERGENCY_MONTHS = 3
EMERGENCY_MONTHS_IRREGULAR = 6
INVESTING_SHARE = 0.10
NOT_ESSENTIAL = SAVINGS_CATEGORIES | {"card_interest_fees", "fees_charges"}
ESSENTIAL_FLEXIBLE = (
    ENVELOPE_BY_KEY["groceries"].categories | ENVELOPE_BY_KEY["transport"].categories
)

Status = Literal["done", "now", "later", "check"]


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


async def _monthly(user_id: uuid.UUID, session: AsyncSession, today: date) -> list[dict[str, int]]:
    month_start = today.replace(day=1)
    months = []
    for offset in range(HISTORY_MONTHS, 0, -1):
        first = _add_months(month_start, -offset)
        last = _add_months(first, 1) - timedelta(days=1)
        months.append(await spending_by_category(user_id, session, first, last))
    return months


def _essentials(month: dict[str, int]) -> int:
    """Fixed costs plus groceries and transport: what a month costs even when careful."""
    return sum(
        amount
        for category, amount in month.items()
        if category not in NOT_ESSENTIAL
        and (category not in FLEXIBLE_CATEGORIES or category in ESSENTIAL_FLEXIBLE)
    )


async def _insurance(user_id: uuid.UUID, session: AsyncSession, today: date) -> set[str]:
    """Which kinds of cover have premiums in the data: {"health", "term"}."""
    since = _add_months(today.replace(day=1), -12)
    rows = await session.scalars(
        select(Transaction).where(
            Transaction.user_id == user_id,
            Transaction.category == "insurance",
            Transaction.amount_paise < 0,
            Transaction.occurred_at >= datetime.combine(since, time.min, tzinfo=UTC),
        )
    )
    kinds: set[str] = set()
    for row in rows:
        text = f"{row.description_clean or ''} {row.description_raw} {row.counterparty or ''}"
        text = text.lower()
        if "health" in text or "ergo" in text or "star health" in text:
            kinds.add("health")
        if "term" in text or "life" in text:
            kinds.add("term")
    return kinds


async def savings_priorities(
    user_id: uuid.UUID, _input: object, session: AsyncSession, *, as_of: date | None = None
) -> SavingsPriorities:
    today = as_of or today_ist()
    months = await _monthly(user_id, session, today)
    essentials = round(median(_essentials(month) for month in months)) if months else 0
    investing = round(median(sum(m.get(c, 0) for c in SAVINGS_CATEGORIES) for m in months))
    income = await typical_income(user_id, session, today)
    target, _ = await monthly_target(user_id, session, today)

    balance = await get_balance(user_id, EmptyInput(), session)
    liquid = balance.total_savings_paise
    covered = round(liquid / essentials, 1) if essentials else 0.0

    # Irregular income needs a bigger cushion: freelance income, or salary that hasn't come
    # in every month.
    month_start = today.replace(day=1)
    recent_income = await income_by_category(
        user_id, session, _add_months(month_start, -HISTORY_MONTHS), month_start - timedelta(days=1)
    )
    irregular = recent_income.get("freelance_income", 0) > 0
    emergency_months = EMERGENCY_MONTHS_IRREGULAR if irregular else EMERGENCY_MONTHS
    emergency_gap = max(0, essentials * emergency_months - liquid)

    dues = await card_dues(user_id, session, as_of=today)
    last_month = months[-1] if months else {}
    interest = last_month.get("card_interest_fees", 0)
    carried = sum(due.total_due_paise for due in dues) if interest > 0 else 0

    cover = await _insurance(user_id, session, today)
    goals = await goal_progress(user_id, session, today)

    def money(paise: int) -> str:
        return format_inr_whole(paise)

    def months_text(value: float) -> str:
        return f"{value:g} month" if value == 1 else f"{value:g} months"

    starter = min(essentials * STARTER_MONTHS, STARTER_CAP_PAISE)

    raw: list[tuple[PriorityKey, str, bool | None, str, str]] = [
        (
            "starter_buffer",
            "A starter buffer",
            liquid >= starter,
            f"Savings of {money(liquid)} cover about {months_text(covered)} of essentials "
            f"({money(essentials)} a month).",
            "A month of essentials (up to ₹30,000) in the bank stops one surprise from "
            "turning into debt.",
        ),
        (
            "high_interest_debt",
            "Clear credit card debt",
            carried == 0,
            f"A card balance of about {money(carried)} is being carried, and "
            f"{money(interest)} went on interest last month."
            if carried
            else "No card balance is being carried from one statement to the next.",
            "Card interest runs at about 45% a year, more than any saving or investment "
            "reliably earns, so every rupee paid off early is a sure return.",
        ),
        (
            "emergency_fund",
            f"An emergency fund of {emergency_months} months",
            emergency_gap == 0,
            f"About {months_text(covered)} covered; {money(emergency_gap)} more would make "
            f"{emergency_months}."
            if emergency_gap
            else f"About {months_text(covered)} of essentials covered.",
            "Enough to ride out a job change or a medical bill without selling investments "
            "or borrowing. Kept somewhere safe and easy to reach, like a savings account or a "
            "liquid fund." + (" Irregular income needs the bigger cushion." if irregular else ""),
        ),
        (
            "insurance",
            "Health and life cover",
            True if {"health", "term"} <= cover else None,
            "Premiums for "
            + " and ".join(sorted(f"{kind} insurance" for kind in cover))
            + " show up in your payments."
            if cover
            else "No insurance premiums show up in your payments.",
            "One hospital stay can undo years of saving. Many employers provide health cover, "
            "so it's worth checking whether yours does and whether it's enough. Term life "
            "cover matters if anyone depends on your income.",
        ),
        (
            "long_term_investing",
            "Regular long-term investing",
            income > 0 and investing >= income * INVESTING_SHARE,
            f"About {money(investing)} a month goes into SIPs and savings, "
            f"{round(investing / income * 100) if income else 0}% of usual income."
            if investing
            else "Nothing goes into SIPs or savings in a usual month.",
            "Money you won't need for five years or more does best invested steadily, for "
            "example a SIP into a broad index fund, rather than sitting in a savings account.",
        ),
        (
            "goals",
            "Goals on track",
            all(goal.status in ("on_track", "done") for goal in goals) if goals else None,
            "; ".join(f"{goal.description}: {goal.status.replace('_', ' ')}" for goal in goals)
            + "."
            if goals
            else "No goals set yet.",
            "With the basics in place, savings can go towards the things you're planning for.",
        ),
    ]

    steps: list[PriorityStep] = []
    next_step: PriorityKey | None = None
    for key, title, met, summary, why in raw:
        status: Status
        if met is True:
            status = "done"
        elif next_step is None and met is False:
            status, next_step = "now", key
        elif met is None:
            status = "check"
        else:
            status = "later"
        steps.append(PriorityStep(key=key, title=title, status=status, summary=summary, why=why))
    # If the only open items are questions (insurance, goals), the first of them is next.
    if next_step is None:
        next_step = next((s.key for s in steps if s.status == "check"), None)

    return SavingsPriorities(
        monthly_essentials_paise=essentials,
        liquid_savings_paise=liquid,
        months_covered=covered,
        emergency_target_months=emergency_months,
        emergency_gap_paise=emergency_gap,
        card_balance_carried_paise=carried,
        card_interest_last_month_paise=interest,
        monthly_investing_paise=investing,
        monthly_savings_target_paise=target,
        steps=steps,
        next_step=next_step,
    )
