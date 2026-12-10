"""The daily glance: what someone should see in the few seconds after opening the app.

Everything here is computed in code from the same tools the agent uses, so a number on the
glance and the same number in the chat always agree. No model call: the glance has to load
instantly, and its job is to show where you stand, not to talk. Each card carries a question
the person can tap to continue in the chat.
"""

import calendar
import uuid
from datetime import date, timedelta
from typing import Literal, TypeVar

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.presentation import category_label, category_title
from app.domain.clock import today_ist
from app.domain.money import format_inr, format_inr_whole
from app.tools.budget import budget_report
from app.tools.finance import (
    analyze_spending,
    card_dues,
    estimate_savings_room,
    get_balance,
    get_upcoming_bills,
    recurring_spending,
    spending_by_category,
)
from app.tools.priorities import savings_priorities
from app.tools.savings import SAVINGS_CATEGORIES, goal_progress, monthly_target
from app.tools.schemas import (
    AnalyzeSpendingInput,
    BudgetReport,
    CategoryMoMSpike,
    DormantSubscription,
    EmptyInput,
    LargeOneTimeSpend,
    PriorityStep,
    SpendingWindow,
    UpcomingBillsInput,
    WeekdayVsWeekendSpike,
)

P = TypeVar("P")

# Until the person sets their own savings target (Step C4), keep this share of income aside.
DUES_HORIZON_DAYS = 7

BUCKETS: list[tuple[str, str, set[str] | frozenset[str]]] = [
    (
        "essentials",
        "Essentials",
        {
            "rent",
            "utilities",
            "groceries",
            "loan_emi",
            "insurance",
            "transport",
            "fuel",
            "healthcare",
            "education",
            "housing_other",
            "shopping_essentials",
        },
    ),
    (
        "lifestyle",
        "Lifestyle",
        {
            "food_delivery",
            "dining_out",
            "shopping_discretionary",
            "leisure",
            "subscription_entertainment",
            "subscription_productivity",
            "travel_booking",
            "wellness_fitness",
            "electronics",
            "friend_transfer",
            "gifts_charity",
        },
    ),
    ("savings", "Savings and investments", SAVINGS_CATEGORIES),
    ("card_costs", "Card interest and fees", {"card_interest_fees", "fees_charges"}),
]


class SafeToSpend(BaseModel):
    status: Literal["ok", "tight", "over", "no_income_yet"]
    today_paise: int
    rest_of_week_paise: int
    rest_of_month_paise: int
    days_left_in_month: int  # including today
    set_aside_paise: int  # still to keep aside this month
    set_aside_rule: str
    # Flexible money beyond the normal daily pace: on track to be left over at month end.
    left_over_paise: int = 0
    # The month's flexible money spread evenly over its days: the daily allowance on a
    # normal day, and seven of them make the weekly allowance.
    daily_pace_paise: int = 0
    note: str


class Bucket(BaseModel):
    key: str
    label: str
    spent_paise: int
    typical_month_paise: int  # average of the last three complete months


class MonthSoFar(BaseModel):
    label: str
    income_paise: int
    spent_paise: int
    spent_today_paise: int
    buckets: list[Bucket]


class Due(BaseModel):
    kind: Literal["bill", "card"]
    name: str
    amount_paise: int
    due_date: date
    days_until: int  # negative when overdue
    minimum_paise: int | None = None


class GoalCard(BaseModel):
    goal_id: uuid.UUID
    description: str
    target_paise: int | None
    progress_paise: int | None
    target_date: date | None
    needed_per_month_paise: int | None = None
    status: str = "no_target"


class Insight(BaseModel):
    kind: str
    title: str
    detail: str


class Glance(BaseModel):
    as_of: date
    safe_to_spend: SafeToSpend
    month: MonthSoFar
    dues: list[Due]
    goals: list[GoalCard]
    # The month against the budget: the user's own, or Vitta's suggestion until they set one.
    budget: BudgetReport
    # Where savings should go next (app/tools/priorities.py); None when everything's in place.
    next_step: PriorityStep | None
    insight: Insight | None
    savings_paise: int
    card_outstanding_paise: int
    # The chat question behind each card, so a tap continues the conversation.
    asks: dict[str, str]


def _rupees(paise: int) -> str:
    """Whole rupees for headlines: ₹4,813, not ₹4,812.76."""
    return format_inr(round(paise / 100) * 100, compact=True)


def _month_end(day: date) -> date:
    return date(day.year, day.month, calendar.monthrange(day.year, day.month)[1])


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


async def _safe_to_spend(
    user_id: uuid.UUID,
    session: AsyncSession,
    today: date,
    invested: int,
    carrying_card_balance: bool,
) -> SafeToSpend:
    room = await estimate_savings_room(user_id, EmptyInput(), session, as_of=today)
    days_left = (_month_end(today) - today).days + 1
    own_target, source = await monthly_target(user_id, session, today)
    # Saving more than the target doesn't free money to spend: it's already been put away.
    target = max(own_target, room.goal_contributions_due_paise, invested)
    set_aside = max(0, target - invested)
    rule = (
        f"Keeps your savings target of {format_inr_whole(own_target)} a month aside"
        if source == "user"
        else "Keeps a suggested 20% of usual income aside for savings"
    ) + " (SIPs and transfers into savings count), or what your goals need if that's more."
    if room.income_this_month_paise == 0:
        return SafeToSpend(
            status="no_income_yet",
            today_paise=0,
            rest_of_week_paise=0,
            rest_of_month_paise=0,
            days_left_in_month=days_left,
            set_aside_paise=0,
            set_aside_rule=rule,
            note="No income has come in yet this month, so there's nothing to work out from.",
        )
    # Fixed costs are recurring payments (rent, EMIs, subscriptions; SIPs count as savings)
    # plus bills still to come. What's left after them and the savings target is the month's
    # flexible money, and `left` is how much of it hasn't been spent yet.
    month_start = today.replace(day=1)
    recurring = await recurring_spending(user_id, session, month_start, today)
    fixed = (recurring - invested) + room.bills_still_due_paise
    flexible_budget = room.income_this_month_paise - fixed - target
    flexible_spent = room.spent_so_far_paise - recurring
    left = flexible_budget - flexible_spent

    # Spread over the month, not just the days left: otherwise the last days of a careful month
    # would show the whole surplus as "safe to spend today". Anything above the normal pace is
    # money on track to be left over, which is better saved.
    days_in_month = calendar.monthrange(today.year, today.month)[1]
    pace = max(0, flexible_budget) // days_in_month
    per_day = min(max(0, left) // days_left, pace)
    days_to_sunday = 7 - today.weekday()  # today through Sunday
    week = min(max(0, left), per_day * min(days_to_sunday, days_left))
    left_over = max(0, left - pace * days_left)
    if left < 0:
        status: Literal["ok", "tight", "over", "no_income_yet"] = "over"
        note = (
            f"Spending, bills still due and savings come to {_rupees(-left)} "
            "more than this month's income."
        )
    elif left < room.expected_everyday_spending_paise:
        status = "tight"
        note = "Less than you'd usually spend in the rest of the month."
    elif left_over > 0 and carrying_card_balance:
        status = "ok"
        note = (
            f"At this pace about {_rupees(left_over)} will be left over at month end. Your card "
            "balance is charging interest, so that's the first place it could go."
        )
    elif left_over > 0:
        status = "ok"
        note = (
            f"At this pace about {_rupees(left_over)} will be left over at "
            "month end, on top of your savings set-aside."
        )
    else:
        status = "ok"
        note = "After bills still due this month and your savings set-aside."
    return SafeToSpend(
        status=status,
        today_paise=per_day,
        rest_of_week_paise=week,
        rest_of_month_paise=max(0, left),
        days_left_in_month=days_left,
        set_aside_paise=set_aside,
        set_aside_rule=rule,
        left_over_paise=left_over,
        daily_pace_paise=pace,
        note=note,
    )


def _buckets(this_month: dict[str, int], history: dict[str, int], months: int) -> list[Bucket]:
    buckets = []
    for key, label, categories in BUCKETS:
        spent = sum(v for k, v in this_month.items() if k in categories)
        typical = round(sum(v for k, v in history.items() if k in categories) / months)
        if spent or typical:
            buckets.append(
                Bucket(key=key, label=label, spent_paise=spent, typical_month_paise=typical)
            )
    return buckets


async def _insight(
    user_id: uuid.UUID,
    session: AsyncSession,
    today: date,
    last_month: dict[str, int],
    budget: BudgetReport,
) -> tuple[Insight | None, str]:
    """The single most useful thing to notice, and the chat question that goes with it."""
    interest = last_month.get("card_interest_fees", 0)
    if interest > 0:
        return (
            Insight(
                kind="card_interest",
                title=f"{_rupees(interest)} went on card interest last month",
                detail="Interest is charged on whatever card balance is carried from one "
                "statement to the next.",
            ),
            "Why isn't my credit card balance going down?",
        )
    # A warning only counts once the person has set a budget; a suggestion isn't a promise.
    if budget.status == "active":
        flagged = [line for line in budget.lines if line.status != "ok"]
        if flagged and budget.warnings:
            worst = max(flagged, key=lambda line: line.used_pct)
            return (
                Insight(
                    kind="budget_warning",
                    title=budget.warnings[0],
                    detail=f"{len(flagged)} of {len(budget.lines)} budget areas need a look."
                    if len(flagged) > 1
                    else "Everything else is on track.",
                ),
                f"How can I stay within my {worst.label.lower()} budget?",
            )
    analysis = await analyze_spending(
        user_id, AnalyzeSpendingInput(window=SpendingWindow.LAST_3_MONTHS), session, as_of=today
    )

    def first(kind: type[P]) -> P | None:
        return next((p for p in analysis.patterns_detected if isinstance(p, kind)), None)

    if (dormant := first(DormantSubscription)) is not None:
        name = dormant.merchant.title()
        return (
            Insight(
                kind=dormant.kind,
                title=f"{name} is still charging {_rupees(dormant.amount_paise)} a month",
                detail=f"Last used about {dormant.last_used_days_ago} days ago.",
            ),
            f"Should I cancel {name}?",
        )
    if (spike := first(CategoryMoMSpike)) is not None:
        label = category_label(spike.category)
        return (
            Insight(
                kind=spike.kind,
                title=f"{category_title(spike.category)} is up {round(spike.pct_change)}% "
                "on the month before",
                detail=f"{_rupees(spike.previous_amount_paise)} → "
                f"{_rupees(spike.current_amount_paise)}.",
            ),
            f"Why did my {label} go up?",
        )
    spend = {c.category: c.amount_paise for c in analysis.by_category}
    weekends = [p for p in analysis.patterns_detected if isinstance(p, WeekdayVsWeekendSpike)]
    if weekends:
        weekend = max(weekends, key=lambda p: spend.get(p.category, 0))
        label = category_label(weekend.category)
        return (
            Insight(
                kind=weekend.kind,
                title=f"Spending on {label} runs {weekend.weekend_multiplier:g}× higher at "
                "weekends",
                detail="Per day, compared with weekdays, over the last three months.",
            ),
            f"How can I spend less on {label} at weekends?",
        )
    if (big := first(LargeOneTimeSpend)) is not None:
        return (
            Insight(
                kind=big.kind,
                title=f"One big spend: {_rupees(big.amount_paise)} at {big.merchant.title()}",
                detail="A one-off, not part of your usual month.",
            ),
            "How did that big purchase affect my month?",
        )
    return None, "How am I doing this month?"


async def build_glance(
    user_id: uuid.UUID, session: AsyncSession, *, as_of: date | None = None
) -> Glance:
    today = as_of or today_ist()
    month_start = today.replace(day=1)
    history_start = _add_months(month_start, -3)
    last_month_start = _add_months(month_start, -1)

    this_month = await spending_by_category(user_id, session, month_start, today)
    history = await spending_by_category(
        user_id, session, history_start, month_start - timedelta(days=1)
    )
    last_month = await spending_by_category(
        user_id, session, last_month_start, month_start - timedelta(days=1)
    )
    spent_today = sum((await spending_by_category(user_id, session, today, today)).values())
    invested = sum(v for k, v in this_month.items() if k in SAVINGS_CATEGORIES)

    carrying = last_month.get("card_interest_fees", 0) > 0
    safe = await _safe_to_spend(user_id, session, today, invested, carrying)
    room = await estimate_savings_room(user_id, EmptyInput(), session, as_of=today)
    balance = await get_balance(user_id, EmptyInput(), session)

    dues: list[Due] = []
    for bill in await get_upcoming_bills(
        user_id, UpcomingBillsInput(horizon_days=DUES_HORIZON_DAYS), session, as_of=today
    ):
        due_on = bill.next_expected_at.date()
        dues.append(
            Due(
                kind="bill",
                name=bill.name,
                amount_paise=bill.amount_paise,
                due_date=due_on,
                days_until=(due_on - today).days,
            )
        )
    for card in await card_dues(user_id, session, as_of=today):
        if card.status == "paid" or card.due_date > today + timedelta(days=DUES_HORIZON_DAYS):
            continue
        # Past the due date with at least the minimum paid, nothing is overdue: the rest is a
        # carried balance (shown as card debt and in the next step), not a bill.
        if card.due_date < today and card.paid_since_statement_paise >= card.minimum_due_paise:
            continue
        dues.append(
            Due(
                kind="card",
                name=card.card_name,
                amount_paise=card.still_due_paise,
                due_date=card.due_date,
                days_until=(card.due_date - today).days,
                minimum_paise=card.minimum_due_paise,
            )
        )
    dues.sort(key=lambda due: due.due_date)

    goals = [
        GoalCard(
            goal_id=goal.goal_id,
            description=goal.description,
            target_paise=goal.target_amount_paise,
            progress_paise=goal.saved_paise,
            target_date=goal.target_date,
            needed_per_month_paise=goal.needed_per_month_paise,
            status=goal.status,
        )
        for goal in await goal_progress(user_id, session, today)
    ]
    budget = await budget_report(user_id, None, session, as_of=today)
    priorities = await savings_priorities(user_id, None, session, as_of=today)
    next_step = next((s for s in priorities.steps if s.key == priorities.next_step), None)
    insight, insight_ask = await _insight(user_id, session, today, last_month, budget)

    return Glance(
        as_of=today,
        safe_to_spend=safe,
        month=MonthSoFar(
            label=today.strftime("%B"),
            income_paise=room.income_this_month_paise,
            spent_paise=sum(this_month.values()),
            spent_today_paise=spent_today,
            buckets=_buckets(this_month, history, 3),
        ),
        dues=dues,
        goals=goals,
        budget=budget,
        next_step=next_step,
        insight=insight,
        savings_paise=balance.total_savings_paise,
        card_outstanding_paise=balance.total_credit_card_outstanding_paise,
        asks={
            "safe_to_spend": "How much can I safely spend for the rest of this month?",
            "month": "Where has my money gone this month?",
            "next_step": "Where should my savings go next?",
            "budget": "How am I doing on my budget?"
            if budget.status == "active"
            else "Help me set up a budget.",
            "dues": "What do I have to pay in the next week?",
            "goals": "Help me set a savings goal." if not goals else "How are my goals going?",
            "insight": insight_ask,
        },
    )
