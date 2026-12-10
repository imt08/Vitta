"""The Analysis page: the last few months, every view computed in code.

Month totals, savings rate and net worth come from the financial profile's history, so they
match the dashboard and the chat. Everything else (categories over time, fixed against
flexible, merchants, recurring payments, the calendar, weekdays, the credit card, goals and
the month-end review) is computed here from one read of the period's transactions. Excluded
transactions are already hidden (app/db/visibility.py). There is no model call.
"""

import statistics
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.presentation import category_title
from app.db.models import Account, CardStatement, Transaction
from app.domain.clock import IST
from app.domain.enums import AccountKind
from app.domain.money import format_inr_whole as inr
from app.metrics.profile import MonthPoint, financial_profile
from app.tools.budget import ENVELOPES, FLEXIBLE_CATEGORIES
from app.tools.finance import CARD_CHARGES_CATEGORY, CARD_PAYMENT_CATEGORY
from app.tools.savings import SAVINGS_CATEGORIES, goal_progress

Period = Literal[3, 6, 12]
TOP_MERCHANTS = 10
MATERIAL_CHANGE_PAISE = 50_000  # ₹500: smaller month-on-month moves are noise
USUAL_MONTHS = 6  # months behind "usual" in the review


# ---- views


class MonthRow(BaseModel):
    month: date  # first day
    partial: bool  # the current month, still in progress
    income_paise: int | None
    spending_paise: int | None  # excludes saving and investing, and card bill payments
    invested_paise: int | None  # SIPs and transfers into savings
    savings_rate: float | None  # None for the month in progress
    fixed_paise: int | None  # rent, bills, EMIs, insurance, family: spending outside the budget
    flexible_paise: int | None  # the budget's everyday categories
    net_worth_paise: int | None
    net_worth_covers: list[str]


class CategorySeries(BaseModel):
    key: str
    label: str
    group: str  # the budget envelope's label, or "Fixed costs"
    by_month: list[int]  # aligned with `months`
    total_paise: int
    last_month_paise: int  # the last complete month
    previous_month_paise: int  # the month before it
    change_paise: int  # last - previous


class MerchantRow(BaseModel):
    name: str
    category_label: str
    total_paise: int
    count: int
    average_paise: int


class RecurringRow(BaseModel):
    name: str
    category_label: str
    typical_paise: int  # the median charge
    count: int
    last_day: date
    yearly_paise: int  # typical × 12, for a sense of scale


class DayCell(BaseModel):
    day: date
    spent_paise: int  # everyday (budgeted) spending


class WeekdayRow(BaseModel):
    weekday: int  # 0 = Monday
    label: str
    average_paise: int  # everyday spending on an average such day


class CardMonth(BaseModel):
    statement_date: date
    card_name: str
    statement_paise: int
    paid_paise: int  # paid between this statement and the next (or today)
    paid_status: Literal["full", "part", "minimum", "unpaid", "pending"]
    utilisation: float | None
    interest_paise: int  # card interest and fees charged in the cycle that followed


class GoalRow(BaseModel):
    description: str
    target_paise: int | None
    saved_paise: int
    needed_per_month_paise: int | None
    recent_monthly_paise: int
    target_date: date | None
    status: str


class ReviewChange(BaseModel):
    label: str
    from_paise: int
    to_paise: int


class MonthReview(BaseModel):
    month: date
    income_paise: int
    spending_paise: int
    invested_paise: int
    savings_rate: float | None
    usual_savings_rate: float | None  # median of the complete months before it
    usual_spending_paise: int | None
    top_categories: list[ReviewChange]  # to_paise is the month's amount; from_paise unused (0)
    biggest_rise: ReviewChange | None
    biggest_fall: ReviewChange | None
    card_interest_paise: int
    net_worth_change_paise: int | None
    highlights: list[str]


class Analysis(BaseModel):
    as_of: date
    period: int
    months: list[MonthRow]
    categories: list[CategorySeries]
    merchants: list[MerchantRow]
    recurring: list[RecurringRow]
    calendar: list[DayCell]
    weekdays: list[WeekdayRow]
    weekend_ratio: float | None  # weekend day ÷ weekday, everyday spending
    card: list[CardMonth]
    card_limit_paise: int | None
    goals: list[GoalRow]
    net_worth_parts: list[tuple[str, int | None]]
    review: MonthReview | None
    bank_missing: bool


# ---- helpers


def _utc(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=IST).astimezone(UTC)


def _ist_day(moment: datetime) -> date:
    aware = moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
    return aware.astimezone(IST).date()


def _month(day: date) -> date:
    return day.replace(day=1)


GROUP_BY_CATEGORY = {code: spec.label for spec in ENVELOPES for code in spec.categories}
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _label(code: str) -> str:
    return category_title(code)


def _name(row: Transaction) -> str:
    return row.description_clean or row.merchant or row.description_raw


# ---- the page


async def build_analysis(
    user_id: uuid.UUID, session: AsyncSession, *, as_of: date, period: Period = 12
) -> Analysis:
    today = as_of
    profile = await financial_profile(user_id, session, as_of=today)
    history = profile.history[-period:]
    months = [point.month for point in history]
    start = months[0]
    bank_missing = next(
        (layer.status == "missing" for layer in profile.coverage.layers if layer.key == "bank"),
        False,
    )

    rows = list(
        await session.scalars(
            select(Transaction)
            .where(
                Transaction.user_id == user_id,
                Transaction.occurred_at >= _utc(start),
                Transaction.occurred_at < _utc(today + timedelta(days=1)),
            )
            .order_by(Transaction.occurred_at)
        )
    )
    spending = [
        r for r in rows if r.amount_paise < 0 and r.category != CARD_PAYMENT_CATEGORY
    ]  # money out that is spending or saving
    month_index = {m: i for i, m in enumerate(months)}

    # ---- months: totals from the profile, split into fixed and flexible here
    flexible = [0] * len(months)
    fixed = [0] * len(months)
    by_category: dict[str, list[int]] = defaultdict(lambda: [0] * len(months))
    for row in spending:
        category = row.category or "other"
        if category in SAVINGS_CATEGORIES:
            continue
        i = month_index[_month(_ist_day(row.occurred_at))]
        amount = -row.amount_paise
        by_category[category][i] += amount
        if category in FLEXIBLE_CATEGORIES:
            flexible[i] += amount
        else:
            fixed[i] += amount
    month_rows = [
        MonthRow(
            month=point.month,
            partial=point.partial,
            income_paise=point.income_paise,
            spending_paise=point.spending_paise,
            invested_paise=point.invested_paise,
            savings_rate=point.savings_rate,
            fixed_paise=fixed[i] if point.spending_paise is not None else None,
            flexible_paise=flexible[i] if point.spending_paise is not None else None,
            net_worth_paise=point.net_worth_paise,
            net_worth_covers=point.net_worth_covers,
        )
        for i, point in enumerate(history)
    ]

    # ---- categories over time, and last complete month against the one before
    complete = [i for i, point in enumerate(history) if not point.partial]
    last_i = complete[-1] if complete else None
    prev_i = complete[-2] if len(complete) > 1 else None
    categories = sorted(
        (
            CategorySeries(
                key=code,
                label=_label(code),
                group=GROUP_BY_CATEGORY.get(code, "Fixed costs"),
                by_month=series,
                total_paise=sum(series),
                last_month_paise=series[last_i] if last_i is not None else 0,
                previous_month_paise=series[prev_i] if prev_i is not None else 0,
                change_paise=(series[last_i] if last_i is not None else 0)
                - (series[prev_i] if prev_i is not None else 0),
            )
            for code, series in by_category.items()
        ),
        key=lambda c: c.total_paise,
        reverse=True,
    )

    # ---- merchants (where the money goes) and recurring payments
    merchant_totals: dict[str, list[Transaction]] = defaultdict(list)
    for row in spending:
        if (row.category or "other") not in SAVINGS_CATEGORIES:
            merchant_totals[row.merchant or _name(row)].append(row)
    merchants = sorted(
        (
            MerchantRow(
                name=_name(group[-1]),
                category_label=_label(group[-1].category or "other"),
                total_paise=-sum(r.amount_paise for r in group),
                count=len(group),
                average_paise=round(-sum(r.amount_paise for r in group) / len(group)),
            )
            for group in merchant_totals.values()
        ),
        key=lambda m: m.total_paise,
        reverse=True,
    )[:TOP_MERCHANTS]

    recurring_groups: dict[str, list[Transaction]] = defaultdict(list)
    for row in spending:
        if row.is_recurring:
            recurring_groups[row.merchant or _name(row)].append(row)
    recurring = sorted(
        (
            RecurringRow(
                name=_name(group[-1]),
                category_label=_label(group[-1].category or "other"),
                typical_paise=round(statistics.median(-r.amount_paise for r in group)),
                count=len(group),
                last_day=_ist_day(group[-1].occurred_at),
                yearly_paise=round(statistics.median(-r.amount_paise for r in group)) * 12,
            )
            for group in recurring_groups.values()
        ),
        key=lambda r: r.typical_paise,
        reverse=True,
    )

    # ---- calendar and weekdays: everyday (budgeted) spending, day by day
    daily: dict[date, int] = defaultdict(int)
    for row in spending:
        if (row.category or "other") in FLEXIBLE_CATEGORIES:
            daily[_ist_day(row.occurred_at)] += -row.amount_paise
    days = [start + timedelta(days=n) for n in range((today - start).days + 1)]
    calendar = [DayCell(day=d, spent_paise=daily.get(d, 0)) for d in days]
    weekday_sum = [0] * 7
    weekday_count = [0] * 7
    for d in days[:-1]:  # today is still going
        weekday_sum[d.weekday()] += daily.get(d, 0)
        weekday_count[d.weekday()] += 1
    weekdays = [
        WeekdayRow(
            weekday=w,
            label=WEEKDAYS[w],
            average_paise=round(weekday_sum[w] / weekday_count[w]) if weekday_count[w] else 0,
        )
        for w in range(7)
    ]
    weekday_avg = sum(weekday_sum[:5]) / max(1, sum(weekday_count[:5]))
    weekend_avg = sum(weekday_sum[5:]) / max(1, sum(weekday_count[5:]))
    weekend_ratio = round(weekend_avg / weekday_avg, 1) if weekday_avg else None

    # ---- credit card: each statement, what was paid against it, and the interest after
    cards = {
        a.id: a
        for a in await session.scalars(
            select(Account).where(
                Account.user_id == user_id, Account.kind == AccountKind.CREDIT_CARD
            )
        )
    }
    card_months: list[CardMonth] = []
    if cards:
        statements = list(
            await session.scalars(
                select(CardStatement)
                .where(CardStatement.user_id == user_id, CardStatement.period_end >= start)
                .order_by(CardStatement.period_end)
            )
        )
        for statement in statements:
            account = cards.get(statement.account_id)
            if account is None:
                continue
            following = [
                s
                for s in statements
                if s.account_id == statement.account_id and s.period_end > statement.period_end
            ]
            until = following[0].period_end if following else today
            in_cycle = [
                r
                for r in rows
                if r.account_id == statement.account_id
                and statement.period_end < _ist_day(r.occurred_at) <= until
            ]
            paid = sum(
                r.amount_paise
                for r in in_cycle
                if r.amount_paise > 0 and r.category == CARD_PAYMENT_CATEGORY
            )
            interest = -sum(r.amount_paise for r in in_cycle if r.category == CARD_CHARGES_CATEGORY)
            due = statement.total_due_paise
            status: Literal["full", "part", "minimum", "unpaid", "pending"]
            if paid >= due:
                status = "full"
            elif statement.due_date >= today and not following:
                status = "pending"
            elif paid == 0:
                status = "unpaid"
            elif paid <= statement.minimum_due_paise:
                status = "minimum"
            else:
                status = "part"
            card_months.append(
                CardMonth(
                    statement_date=statement.period_end,
                    card_name=account.name,
                    statement_paise=due,
                    paid_paise=paid,
                    paid_status=status,
                    utilisation=round(due / account.credit_limit_paise, 3)
                    if account.credit_limit_paise
                    else None,
                    interest_paise=interest,
                )
            )
    limits = [a.credit_limit_paise for a in cards.values() if a.credit_limit_paise]
    card_limit = sum(limits) if limits else None

    # ---- goals
    goals = [
        GoalRow(
            description=g.description,
            target_paise=g.target_amount_paise,
            saved_paise=g.saved_paise,
            needed_per_month_paise=g.needed_per_month_paise,
            recent_monthly_paise=g.recent_monthly_paise,
            target_date=g.target_date,
            status=g.status,
        )
        for g in await goal_progress(user_id, session, today)
    ]

    # ---- net worth, now, by part (None where unknown)
    def value(key: str) -> int | None:
        metric = profile.get(key)
        return round(metric.value) if metric.value is not None else None

    card_owed = value("card_outstanding")
    loans = value("loans_outstanding")
    parts: list[tuple[str, int | None]] = [
        ("Bank accounts", value("liquid_savings")),
        ("Investments", value("investments_value")),
        ("Credit cards", -card_owed if card_owed is not None else None),
        ("Loans", -loans if loans is not None else None),
    ]

    review = _review(history, categories, last_i, prev_i) if not bank_missing else None

    return Analysis(
        as_of=today,
        period=period,
        months=month_rows,
        categories=categories,
        merchants=merchants,
        recurring=recurring,
        calendar=calendar,
        weekdays=weekdays,
        weekend_ratio=weekend_ratio,
        card=card_months,
        card_limit_paise=card_limit,
        goals=goals,
        net_worth_parts=parts,
        review=review,
        bank_missing=bank_missing,
    )


def _review(
    history: list[MonthPoint],
    categories: list[CategorySeries],
    last_i: int | None,
    prev_i: int | None,
) -> MonthReview | None:
    """The last complete month, against the months before it. Facts first, then a few plain
    sentences built from them."""
    if last_i is None:
        return None
    point = history[last_i]
    if point.income_paise is None or point.spending_paise is None:
        return None
    earlier = [p for p in history[:last_i] if not p.partial][-USUAL_MONTHS:]
    rates = [p.savings_rate for p in earlier if p.savings_rate is not None]
    spends = [p.spending_paise for p in earlier if p.spending_paise is not None]
    usual_rate = round(statistics.median(rates), 3) if rates else None
    usual_spending = round(statistics.median(spends)) if spends else None

    top = sorted(categories, key=lambda c: c.last_month_paise, reverse=True)[:3]
    # Card interest gets its own line, so it isn't also reported as a rise.
    moves = [
        c
        for c in categories
        if prev_i is not None
        and abs(c.change_paise) >= MATERIAL_CHANGE_PAISE
        and c.key != CARD_CHARGES_CATEGORY
    ]
    rise = max(moves, key=lambda c: c.change_paise, default=None)
    fall = min(moves, key=lambda c: c.change_paise, default=None)
    rise = rise if rise and rise.change_paise > 0 else None
    fall = fall if fall and fall.change_paise < 0 else None

    interest = next((c.last_month_paise for c in categories if c.key == CARD_CHARGES_CATEGORY), 0)
    previous = history[prev_i] if prev_i is not None else None
    net_change = (
        point.net_worth_paise - previous.net_worth_paise
        if previous is not None
        and point.net_worth_paise is not None
        and previous.net_worth_paise is not None
        and point.net_worth_covers == previous.net_worth_covers
        else None
    )

    highlights: list[str] = []
    if point.savings_rate is not None and point.savings_rate < 0:
        highlights.append(
            f"You spent {inr(point.spending_paise - point.income_paise)} more than came in."
        )
    elif point.savings_rate is not None:
        line = f"You kept {round(point.savings_rate * 100)}% of your income"
        # "Usual" is only a fair yardstick once there's been a habit of keeping money.
        if usual_rate is not None and usual_rate > 0:
            diff = round((point.savings_rate - usual_rate) * 100)
            line += (
                f", {diff} points above your usual {round(usual_rate * 100)}%"
                if diff >= 3
                else f", {-diff} points below your usual {round(usual_rate * 100)}%"
                if diff <= -3
                else f", close to your usual {round(usual_rate * 100)}%"
            )
        highlights.append(line + ".")
    if point.invested_paise:
        highlights.append(f"{inr(point.invested_paise)} went into savings and investments.")
    if rise is not None:
        highlights.append(
            f"{rise.label} rose to {inr(rise.last_month_paise)}, from "
            f"{inr(rise.previous_month_paise)} the month before."
        )
    if fall is not None:
        highlights.append(
            f"{fall.label} fell to {inr(fall.last_month_paise)}, from "
            f"{inr(fall.previous_month_paise)}."
        )
    if interest:
        highlights.append(f"Card interest and fees cost {inr(interest)}.")
    if net_change is not None:
        highlights.append(
            f"Net worth {'grew' if net_change >= 0 else 'fell'} by {inr(abs(net_change))}."
        )

    return MonthReview(
        month=point.month,
        income_paise=point.income_paise,
        spending_paise=point.spending_paise,
        invested_paise=point.invested_paise or 0,
        savings_rate=point.savings_rate,
        usual_savings_rate=usual_rate,
        usual_spending_paise=usual_spending,
        top_categories=[
            ReviewChange(label=c.label, from_paise=0, to_paise=c.last_month_paise) for c in top
        ],
        biggest_rise=ReviewChange(
            label=rise.label, from_paise=rise.previous_month_paise, to_paise=rise.last_month_paise
        )
        if rise
        else None,
        biggest_fall=ReviewChange(
            label=fall.label, from_paise=fall.previous_month_paise, to_paise=fall.last_month_paise
        )
        if fall
        else None,
        card_interest_paise=interest,
        net_worth_change_paise=net_change,
        highlights=highlights,
    )
