import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Account, Bill, CardStatement, Goal, Transaction
from app.domain.clock import IST, today_ist
from app.domain.enums import AccountKind, GoalStatus
from app.domain.money import format_inr
from app.tools.schemas import (
    AffordabilityCheck,
    AnalyzeSpendingInput,
    BalanceAccount,
    BalanceReport,
    BillView,
    CardDueView,
    CategoryDifference,
    CategoryMoMSpike,
    CategorySpend,
    ComparePeriodsInput,
    DormantSubscription,
    EmptyInput,
    GetGoalsInput,
    GetTransactionsInput,
    GoalView,
    LargeOneTimeSpend,
    MerchantSpend,
    NewMerchantHighSpend,
    PeriodComparison,
    RecurringCharge,
    SavingsRoom,
    SimulatePurchaseInput,
    SmallRecurringDrainTotal,
    SpendingAnalysis,
    SpendingPattern,
    SpendingWindow,
    TransactionOrder,
    TransactionView,
    UpcomingBillsInput,
    UpcomingBillsReport,
    WeekdayVsWeekendSpike,
)

# Paying a card bill moves money between the user's own accounts; it is not spending.
CARD_PAYMENT_CATEGORY = "credit_card_payment"
# Interest, late fees and their GST, charged on a card statement.
CARD_CHARGES_CATEGORY = "card_interest_fees"
NOT_SPENDING_CATEGORIES = (CARD_PAYMENT_CATEGORY,)


def _start_of_month(value: date) -> date:
    return date(value.year, value.month, 1)


def _add_months(value: date, months: int) -> date:
    month_index = value.year * 12 + value.month - 1 + months
    year, zero_based_month = divmod(month_index, 12)
    return date(year, zero_based_month + 1, 1)


def _window_dates(window: SpendingWindow, as_of: date) -> tuple[date, date]:
    this_month = _start_of_month(as_of)
    if window == SpendingWindow.THIS_MONTH_SO_FAR:
        return this_month, as_of
    if window == SpendingWindow.LAST_MONTH:
        previous_month = _add_months(this_month, -1)
        return previous_month, this_month - timedelta(days=1)
    if window == SpendingWindow.LAST_3_MONTHS:
        return _add_months(this_month, -2), as_of
    return _add_months(this_month, -5), as_of


def _utc_bounds(date_from: date, date_to: date) -> tuple[datetime, datetime]:
    start = datetime.combine(date_from, time.min, tzinfo=UTC)
    end_exclusive = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=UTC)
    return start, end_exclusive


def _percent_change(current: int, previous: int) -> float | None:
    if previous == 0:
        return None
    return round((current - previous) * 100 / previous, 1)


def _transaction_statement(
    user_id: uuid.UUID,
    query: GetTransactionsInput,
    as_of: date,
) -> Select[tuple[Transaction]]:
    date_from = query.date_from or as_of - timedelta(days=90)
    date_to = query.date_to or as_of
    start, end_exclusive = _utc_bounds(date_from, date_to)
    statement = select(Transaction).where(
        Transaction.user_id == user_id,
        Transaction.occurred_at >= start,
        Transaction.occurred_at < end_exclusive,
    )
    if query.category is not None:
        statement = statement.where(Transaction.category == query.category)
    if query.merchant is not None:
        statement = statement.where(func.lower(Transaction.merchant) == query.merchant.lower())
    if query.account_id is not None:
        statement = statement.where(Transaction.account_id == query.account_id)
    if query.min_amount_paise is not None:
        statement = statement.where(Transaction.amount_paise >= query.min_amount_paise)
    if query.max_amount_paise is not None:
        statement = statement.where(Transaction.amount_paise <= query.max_amount_paise)
    order_column = (
        Transaction.occurred_at.asc()
        if query.order == TransactionOrder.ASC
        else Transaction.occurred_at.desc()
    )
    return statement.order_by(order_column).limit(query.limit)


async def get_balance(
    user_id: uuid.UUID,
    _input: EmptyInput,
    session: AsyncSession,
) -> BalanceReport:
    accounts = list(
        (await session.scalars(select(Account).where(Account.user_id == user_id))).all()
    )
    savings_kinds = {AccountKind.SAVINGS, AccountKind.CURRENT, AccountKind.WALLET}
    total_savings = sum(
        account.current_balance_paise for account in accounts if account.kind in savings_kinds
    )
    total_credit = sum(
        account.current_balance_paise
        for account in accounts
        if account.kind == AccountKind.CREDIT_CARD
    )
    return BalanceReport(
        accounts=[
            BalanceAccount(
                account_id=account.id,
                name=account.name,
                kind=account.kind.value,
                current_balance_paise=account.current_balance_paise,
                institution=account.institution,
                account_mask=account.account_mask,
                credit_limit_paise=account.credit_limit_paise,
                available_credit_paise=(
                    max(0, account.credit_limit_paise - account.current_balance_paise)
                    if account.credit_limit_paise is not None
                    else None
                ),
            )
            for account in sorted(accounts, key=lambda item: item.name)
        ],
        total_savings_paise=total_savings,
        total_credit_card_outstanding_paise=total_credit,
        net_position_paise=total_savings - total_credit,
    )


async def get_transactions(
    user_id: uuid.UUID,
    query: GetTransactionsInput,
    session: AsyncSession,
    *,
    as_of: date | None = None,
) -> list[TransactionView]:
    rows = list(
        (await session.scalars(_transaction_statement(user_id, query, as_of or today_ist()))).all()
    )
    return [
        TransactionView(
            transaction_id=row.id,
            account_id=row.account_id,
            amount_paise=row.amount_paise,
            occurred_at=row.occurred_at,
            description=row.description_clean or row.description_raw,
            category=row.category,
            merchant=row.merchant,
            is_recurring=row.is_recurring,
            channel=row.channel,
            counterparty=row.counterparty,
        )
        for row in rows
    ]


async def get_upcoming_bills(
    user_id: uuid.UUID,
    query: UpcomingBillsInput,
    session: AsyncSession,
    *,
    as_of: date | None = None,
) -> list[BillView]:
    effective_date = as_of or today_ist()
    start, end_exclusive = _utc_bounds(
        effective_date, effective_date + timedelta(days=query.horizon_days)
    )
    statement = (
        select(Bill)
        .where(
            Bill.user_id == user_id,
            Bill.next_expected_at >= start,
            Bill.next_expected_at < end_exclusive,
        )
        .order_by(Bill.next_expected_at)
    )
    rows = list((await session.scalars(statement)).all())
    return [
        BillView(
            bill_id=row.id,
            name=row.name,
            amount_paise=row.amount_paise,
            next_expected_at=row.next_expected_at,
            frequency=row.frequency.value,
        )
        for row in rows
    ]


async def upcoming_bills_report(
    user_id: uuid.UUID,
    query: UpcomingBillsInput,
    session: AsyncSession,
    *,
    as_of: date | None = None,
) -> UpcomingBillsReport:
    """The agent-facing bills tool: the bills plus a code-computed total."""
    today = as_of or today_ist()
    bills = await get_upcoming_bills(user_id, query, session, as_of=today)
    this_month = sum(
        bill.amount_paise
        for bill in bills
        if _as_ist_date(bill.next_expected_at).replace(day=1) == today.replace(day=1)
    )
    total = sum(bill.amount_paise for bill in bills)
    return UpcomingBillsReport(
        horizon_days=query.horizon_days,
        bills=bills,
        total_paise=total,
        due_this_month_paise=this_month,
        due_after_this_month_paise=total - this_month,
        card_dues=[
            due
            for due in await card_dues(user_id, session, as_of=today)
            if due.status != "paid" and due.due_date <= today + timedelta(days=query.horizon_days)
        ],
    )


async def card_dues(
    user_id: uuid.UUID, session: AsyncSession, *, as_of: date | None = None
) -> list[CardDueView]:
    """Each card's latest statement, with payments made since it was generated."""
    today = as_of or today_ist()
    cards = list(
        await session.scalars(
            select(Account).where(
                Account.user_id == user_id, Account.kind == AccountKind.CREDIT_CARD
            )
        )
    )
    dues: list[CardDueView] = []
    for account in cards:
        latest = await session.scalar(
            select(CardStatement)
            .where(
                CardStatement.user_id == user_id,
                CardStatement.account_id == account.id,
                CardStatement.period_end <= today,
            )
            .order_by(CardStatement.period_end.desc())
            .limit(1)
        )
        if latest is None:
            continue
        after, until = _utc_bounds(latest.period_end + timedelta(days=1), today)
        paid = sum(
            row.amount_paise
            for row in await session.scalars(
                select(Transaction).where(
                    Transaction.user_id == user_id,
                    Transaction.account_id == account.id,
                    Transaction.category == CARD_PAYMENT_CATEGORY,
                    Transaction.amount_paise > 0,
                    Transaction.occurred_at >= after,
                    Transaction.occurred_at < until,
                )
            )
        )
        still_due = max(0, latest.total_due_paise - paid)
        dues.append(
            CardDueView(
                account_id=account.id,
                card_name=account.name,
                statement_period_end=latest.period_end,
                due_date=latest.due_date,
                total_due_paise=latest.total_due_paise,
                minimum_due_paise=latest.minimum_due_paise,
                paid_since_statement_paise=paid,
                still_due_paise=still_due,
                status="paid" if still_due == 0 else "part_paid" if paid else "unpaid",
            )
        )
    return sorted(dues, key=lambda due: due.due_date)


def _as_ist_date(moment: datetime) -> date:
    aware = moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
    return aware.astimezone(IST).date()


async def get_goals(
    user_id: uuid.UUID,
    query: GetGoalsInput,
    session: AsyncSession,
) -> list[GoalView]:
    status = GoalStatus(query.status)
    statement = (
        select(Goal).where(Goal.user_id == user_id, Goal.status == status).order_by(Goal.created_at)
    )
    rows = list((await session.scalars(statement)).all())
    return [
        GoalView(
            goal_id=row.id,
            description=row.description,
            target_amount_paise=row.target_amount_paise,
            target_date=row.target_date,
            progress_amount_paise=row.progress_amount_paise,
            status=row.status.value,
        )
        for row in rows
    ]


async def _spending_rows(
    user_id: uuid.UUID,
    session: AsyncSession,
    date_from: date,
    date_to: date,
) -> list[Transaction]:
    start, end_exclusive = _utc_bounds(date_from, date_to)
    statement = select(Transaction).where(
        Transaction.user_id == user_id,
        Transaction.amount_paise < 0,
        # Paying a card bill moves money; the spending was counted when the card was used.
        Transaction.category.not_in(NOT_SPENDING_CATEGORIES),
        Transaction.occurred_at >= start,
        Transaction.occurred_at < end_exclusive,
    )
    return list((await session.scalars(statement)).all())


def _category_totals(rows: list[Transaction]) -> dict[str, int]:
    totals: dict[str, int] = defaultdict(int)
    for row in rows:
        totals[row.category or "other"] += -row.amount_paise
    return dict(totals)


def _merchant_totals(rows: list[Transaction]) -> tuple[dict[str, int], dict[str, int]]:
    totals: dict[str, int] = defaultdict(int)
    counts: dict[str, int] = defaultdict(int)
    for row in rows:
        merchant = row.merchant or row.description_clean or "unknown"
        totals[merchant] += -row.amount_paise
        counts[merchant] += 1
    return dict(totals), dict(counts)


def _calendar_day_counts(date_from: date, date_to: date) -> tuple[int, int]:
    weekend = 0
    weekday = 0
    current = date_from
    while current <= date_to:
        if current.weekday() >= 5:
            weekend += 1
        else:
            weekday += 1
        current += timedelta(days=1)
    return weekend, weekday


async def _detect_patterns(
    user_id: uuid.UUID,
    rows: list[Transaction],
    session: AsyncSession,
    date_from: date,
    date_to: date,
    previous_month_rows: list[Transaction],
    current_month_rows: list[Transaction],
) -> list[SpendingPattern]:
    patterns: list[SpendingPattern] = []
    weekend_days, weekday_days = _calendar_day_counts(date_from, date_to)
    by_category: dict[str, list[Transaction]] = defaultdict(list)
    for row in rows:
        if not row.is_recurring:
            by_category[row.category or "other"].append(row)

    for category, category_rows in by_category.items():
        if len(category_rows) < 4 or not weekend_days or not weekday_days:
            continue
        weekend_total = sum(
            -row.amount_paise for row in category_rows if row.occurred_at.weekday() >= 5
        )
        weekday_total = sum(
            -row.amount_paise for row in category_rows if row.occurred_at.weekday() < 5
        )
        weekend_daily = weekend_total / weekend_days
        weekday_daily = weekday_total / weekday_days
        if weekend_daily > 0 and weekday_daily == 0:
            multiplier = 10.0
        elif weekday_daily > 0:
            multiplier = weekend_daily / weekday_daily
        else:
            continue
        if multiplier >= 1.8:
            patterns.append(
                WeekdayVsWeekendSpike(
                    category=category,
                    weekend_multiplier=round(multiplier, 1),
                    sample_size=len(category_rows),
                )
            )

    latest_by_merchant: dict[str, Transaction] = {}
    for row in rows:
        if row.is_recurring and row.merchant:
            latest = latest_by_merchant.get(row.merchant)
            if latest is None or row.occurred_at > latest.occurred_at:
                latest_by_merchant[row.merchant] = row
    for merchant, row in latest_by_merchant.items():
        last_used = row.transaction_metadata.get("last_used_days_ago")
        if last_used is not None and int(last_used) >= 60:
            patterns.append(
                DormantSubscription(
                    merchant=merchant,
                    amount_paise=-row.amount_paise,
                    last_used_days_ago=int(last_used),
                )
            )

    previous_totals = _category_totals(previous_month_rows)
    current_totals = _category_totals(current_month_rows)
    for category, current_amount in current_totals.items():
        previous_amount = previous_totals.get(category, 0)
        change = _percent_change(current_amount, previous_amount)
        if previous_amount >= 50_000 and change is not None and change >= 50:
            patterns.append(
                CategoryMoMSpike(
                    category=category,
                    previous_amount_paise=previous_amount,
                    current_amount_paise=current_amount,
                    pct_change=change,
                )
            )

    subscription_categories = {"subscription_entertainment", "subscription_productivity"}
    subscription_rows = [
        row for row in rows if row.is_recurring and row.category in subscription_categories
    ]
    subscriptions_by_merchant: dict[str, list[Transaction]] = defaultdict(list)
    for row in subscription_rows:
        subscriptions_by_merchant[row.merchant or "unknown"].append(row)
    subscription_merchants = sorted(subscriptions_by_merchant)
    if len(subscription_merchants) >= 3:
        monthly_total = sum(
            round(
                sum(-row.amount_paise for row in merchant_rows)
                / len({(row.occurred_at.year, row.occurred_at.month) for row in merchant_rows})
            )
            for merchant_rows in subscriptions_by_merchant.values()
        )
        patterns.append(
            SmallRecurringDrainTotal(
                count=len(subscription_merchants),
                monthly_total_paise=monthly_total,
                examples=subscription_merchants[:3],
            )
        )

    total_spend = sum(-row.amount_paise for row in rows)
    large_threshold = max(1_000_000, round(total_spend * 0.2))
    for row in sorted(rows, key=lambda item: item.amount_paise):
        if row.is_recurring or -row.amount_paise < large_threshold:
            continue
        patterns.append(
            LargeOneTimeSpend(
                amount_paise=-row.amount_paise,
                occurred_at=row.occurred_at,
                merchant=row.merchant or row.description_clean or "unknown",
                category=row.category or "other",
            )
        )
        break

    window_merchants, _ = _merchant_totals(rows)
    if window_merchants:
        data_started_at = await session.scalar(
            select(func.min(Transaction.occurred_at)).where(Transaction.user_id == user_id)
        )
        earliest_statement = (
            select(Transaction.merchant, func.min(Transaction.occurred_at))
            .where(Transaction.user_id == user_id, Transaction.merchant.in_(window_merchants))
            .group_by(Transaction.merchant)
        )
        earliest = {
            merchant: first_seen
            for merchant, first_seen in await session.execute(earliest_statement)
        }
        for merchant, amount in sorted(
            window_merchants.items(), key=lambda item: item[1], reverse=True
        ):
            first_seen = earliest.get(merchant)
            has_prior_history = (
                data_started_at is not None
                and first_seen is not None
                and first_seen.date() >= data_started_at.date() + timedelta(days=30)
            )
            if (
                first_seen is not None
                and has_prior_history
                and first_seen.date() >= date_from
                and amount >= 500_000
            ):
                patterns.append(
                    NewMerchantHighSpend(
                        merchant=merchant,
                        total_paise=amount,
                        first_seen_at=first_seen,
                    )
                )
                break

    return patterns[:8]


async def analyze_spending(
    user_id: uuid.UUID,
    query: AnalyzeSpendingInput,
    session: AsyncSession,
    *,
    as_of: date | None = None,
) -> SpendingAnalysis:
    effective_date = as_of or today_ist()
    date_from, date_to = _window_dates(query.window, effective_date)
    rows = await _spending_rows(user_id, session, date_from, date_to)

    this_month = _start_of_month(effective_date)
    previous_month_start = _add_months(this_month, -2)
    previous_month_end = _add_months(this_month, -1) - timedelta(days=1)
    current_month_start = _add_months(this_month, -1)
    current_month_end = this_month - timedelta(days=1)
    previous_month_rows = await _spending_rows(
        user_id, session, previous_month_start, previous_month_end
    )
    current_month_rows = await _spending_rows(
        user_id, session, current_month_start, current_month_end
    )
    previous_categories = _category_totals(previous_month_rows)
    current_categories = _category_totals(current_month_rows)
    previous_merchants, _ = _merchant_totals(previous_month_rows)
    current_merchants, _ = _merchant_totals(current_month_rows)

    total_spend = sum(-row.amount_paise for row in rows)
    categories = _category_totals(rows)
    by_category = [
        CategorySpend(
            category=category,
            amount_paise=amount,
            share_pct=round(amount * 100 / total_spend, 1) if total_spend else 0.0,
            mom_change_pct=_percent_change(
                current_categories.get(category, 0), previous_categories.get(category, 0)
            ),
        )
        for category, amount in sorted(categories.items(), key=lambda item: item[1], reverse=True)
    ]

    merchant_totals, merchant_counts = _merchant_totals(rows)
    by_merchant = [
        MerchantSpend(
            merchant=merchant,
            count=merchant_counts[merchant],
            amount_paise=amount,
            mom_change_pct=_percent_change(
                current_merchants.get(merchant, 0), previous_merchants.get(merchant, 0)
            ),
        )
        for merchant, amount in sorted(
            merchant_totals.items(), key=lambda item: item[1], reverse=True
        )[:10]
    ]

    recurring_groups: dict[str, list[Transaction]] = defaultdict(list)
    for row in rows:
        if row.is_recurring:
            recurring_groups[row.merchant or row.description_clean or "unknown"].append(row)
    recurring = [
        RecurringCharge(
            merchant=merchant,
            monthly_amount_paise=round(
                sum(-row.amount_paise for row in merchant_rows)
                / max(
                    1, len({(row.occurred_at.year, row.occurred_at.month) for row in merchant_rows})
                )
            ),
            last_charged_at=max(row.occurred_at for row in merchant_rows),
            dormant_days=(
                effective_date - max(row.occurred_at.date() for row in merchant_rows)
            ).days,
        )
        for merchant, merchant_rows in recurring_groups.items()
    ]
    recurring.sort(key=lambda charge: charge.monthly_amount_paise, reverse=True)

    patterns = await _detect_patterns(
        user_id,
        rows,
        session,
        date_from,
        date_to,
        previous_month_rows,
        current_month_rows,
    )
    return SpendingAnalysis(
        window=query.window,
        date_from=date_from,
        date_to=date_to,
        total_spend_paise=total_spend,
        by_category=by_category,
        by_merchant_top_10=by_merchant,
        recurring_charges=recurring,
        patterns_detected=patterns,
    )


async def compare_periods(
    user_id: uuid.UUID,
    query: ComparePeriodsInput,
    session: AsyncSession,
    *,
    as_of: date | None = None,
) -> PeriodComparison:
    first = await analyze_spending(
        user_id, AnalyzeSpendingInput(window=query.period_a), session, as_of=as_of
    )
    second = await analyze_spending(
        user_id, AnalyzeSpendingInput(window=query.period_b), session, as_of=as_of
    )
    first_totals = {row.category: row.amount_paise for row in first.by_category}
    second_totals = {row.category: row.amount_paise for row in second.by_category}
    differences = [
        CategoryDifference(
            category=category,
            amount_diff_paise=first_totals.get(category, 0) - second_totals.get(category, 0),
            pct_change=_percent_change(
                first_totals.get(category, 0), second_totals.get(category, 0)
            ),
        )
        for category in first_totals.keys() | second_totals.keys()
    ]
    differences.sort(key=lambda item: abs(item.amount_diff_paise), reverse=True)
    notable = [
        f"{item.category}: {format_inr(abs(item.amount_diff_paise))} "
        f"{'more' if item.amount_diff_paise > 0 else 'less'} in period A"
        for item in differences[:3]
        if item.amount_diff_paise != 0
    ]
    return PeriodComparison(
        period_a=first,
        period_b=second,
        diff_by_category=differences,
        notable_changes=notable,
    )


async def _goal_buffer(
    user_id: uuid.UUID,
    session: AsyncSession,
    as_of: date,
) -> int:
    """What active goals need this month: for each, what's left spread over the months left.
    Progress includes transfers into savings matched to the goal (app/tools/savings.py)."""
    from app.tools.savings import goal_progress  # savings builds on this module

    return sum(
        goal.needed_per_month_paise or 0
        for goal in await goal_progress(user_id, session, as_of)
        if goal.status != "done"
    )


async def simulate_purchase(
    user_id: uuid.UUID,
    query: SimulatePurchaseInput,
    session: AsyncSession,
    *,
    as_of: date | None = None,
) -> AffordabilityCheck:
    effective_date = query.purchase_date or as_of or today_ist()
    balance = await get_balance(user_id, EmptyInput(), session)
    bills = await get_upcoming_bills(
        user_id, UpcomingBillsInput(horizon_days=30), session, as_of=effective_date
    )
    committed = sum(bill.amount_paise for bill in bills)
    goal_buffer = await _goal_buffer(user_id, session, effective_date)
    available_after_debt = balance.total_savings_paise - balance.total_credit_card_outstanding_paise
    headroom = available_after_debt - committed - goal_buffer - query.amount_paise

    trailing = await analyze_spending(
        user_id,
        AnalyzeSpendingInput(window=SpendingWindow.LAST_3_MONTHS),
        session,
        as_of=effective_date,
    )
    average_monthly_spend = round(trailing.total_spend_paise / 3)
    comfortable_buffer = round(average_monthly_spend * 0.3)
    small_shortfall = round(committed * 0.2)

    if query.amount_paise > available_after_debt or headroom < -small_shortfall:
        verdict = "blocked"
    elif headroom < 0:
        verdict = "risky"
    elif headroom < comfortable_buffer:
        verdict = "tight"
    else:
        verdict = "comfortable"

    reasoning = [
        f"Liquid savings after card balances: {format_inr(available_after_debt)}",
        f"Bills due in the next 30 days: {format_inr(committed)}",
    ]
    if goal_buffer:
        reasoning.append(f"Near-term goal contribution: {format_inr(goal_buffer)}")
    reasoning.append(f"Headroom after this purchase: {format_inr(headroom)}")

    return AffordabilityCheck(
        purchase_amount_paise=query.amount_paise,
        current_balance_paise=balance.total_savings_paise,
        available_after_card_balances_paise=available_after_debt,
        committed_outflows_paise=committed,
        goal_buffer_needed_paise=goal_buffer,
        headroom_after_purchase_paise=headroom,
        verdict=verdict,
        reasoning_blocks=reasoning,
    )


# A student's family support is their income, as a stipend or salary is later.
INCOME_CATEGORIES = ("salary", "freelance_income", "family_support")


async def estimate_savings_room(
    user_id: uuid.UUID,
    _input: EmptyInput,
    session: AsyncSession,
    *,
    as_of: date | None = None,
) -> SavingsRoom:
    """How much of this month's money can realistically be saved, computed entirely in code.

    income credited this month - spent so far - bills still due before month end
    - expected everyday (non-recurring) spending for the remaining days = room before goals;
    minus this month's goal contributions = room after goals.
    """
    today = as_of or today_ist()
    month_start = _start_of_month(today)
    month_end = _add_months(today, 1) - timedelta(days=1)
    days_left = (month_end - today).days

    start, end_exclusive = _utc_bounds(month_start, today)
    income_rows = (
        await session.scalars(
            select(Transaction).where(
                Transaction.user_id == user_id,
                Transaction.amount_paise > 0,
                Transaction.category.in_(INCOME_CATEGORIES),
                Transaction.occurred_at >= start,
                Transaction.occurred_at < end_exclusive,
            )
        )
    ).all()
    income = sum(row.amount_paise for row in income_rows)
    spent = sum(
        -row.amount_paise for row in await _spending_rows(user_id, session, month_start, today)
    )

    # Bills still to come this month: tomorrow through the last day (today's may have gone out).
    bills_due = 0
    if days_left > 0:
        bills_start, bills_end = _utc_bounds(today + timedelta(days=1), month_end)
        due_rows = await session.scalars(
            select(Bill).where(
                Bill.user_id == user_id,
                Bill.next_expected_at >= bills_start,
                Bill.next_expected_at < bills_end,
            )
        )
        bills_due = sum(bill.amount_paise for bill in due_rows.all())

    # Everyday spending: the last three complete months' non-recurring spend, per day.
    history_start = _add_months(month_start, -3)
    history = await _spending_rows(user_id, session, history_start, month_start - timedelta(days=1))
    everyday_total = sum(-row.amount_paise for row in history if not row.is_recurring)
    history_days = (month_start - history_start).days
    expected_everyday = round(everyday_total / history_days * days_left) if history_days else 0

    room = income - spent - bills_due - expected_everyday
    goals = await _goal_buffer(user_id, session, today)
    notes: list[str] = []
    if income == 0:
        notes.append("No salary or freelance income has been credited yet this month.")
    if room < 0:
        notes.append("This month's committed and expected spending is more than its income.")
    return SavingsRoom(
        month=month_start.strftime("%Y-%m"),
        days_left_in_month=days_left,
        income_this_month_paise=income,
        spent_so_far_paise=spent,
        bills_still_due_paise=bills_due,
        expected_everyday_spending_paise=expected_everyday,
        room_before_goals_paise=room,
        goal_contributions_due_paise=goals,
        room_after_goals_paise=room - goals,
        notes=notes,
    )


async def spending_by_category(
    user_id: uuid.UUID, session: AsyncSession, date_from: date, date_to: date
) -> dict[str, int]:
    """Spending (positive paise) per category between two India dates, inclusive."""
    return _category_totals(await _spending_rows(user_id, session, date_from, date_to))


async def recurring_spending(
    user_id: uuid.UUID, session: AsyncSession, date_from: date, date_to: date
) -> int:
    """Recurring spending (rent, EMIs, SIPs, subscriptions) between two dates, positive paise."""
    rows = await _spending_rows(user_id, session, date_from, date_to)
    return sum(-row.amount_paise for row in rows if row.is_recurring)


async def income_by_category(
    user_id: uuid.UUID, session: AsyncSession, date_from: date, date_to: date
) -> dict[str, int]:
    """Money in (positive paise) per category between two India dates, inclusive. Card bill
    payments arriving on a card are moves between the user's own accounts, not income."""
    start, end_exclusive = _utc_bounds(date_from, date_to)
    rows = await session.scalars(
        select(Transaction).where(
            Transaction.user_id == user_id,
            Transaction.amount_paise > 0,
            Transaction.category.not_in(NOT_SPENDING_CATEGORIES),
            Transaction.occurred_at >= start,
            Transaction.occurred_at < end_exclusive,
        )
    )
    totals: dict[str, int] = defaultdict(int)
    for row in rows:
        totals[row.category or "other"] += row.amount_paise
    return dict(totals)


async def spending_split_by_category(
    user_id: uuid.UUID, session: AsyncSession, date_from: date, date_to: date
) -> tuple[dict[str, int], dict[str, int]]:
    """(recurring, day-to-day) spending per category, positive paise. Recurring charges land
    once a month, so only the day-to-day part can be projected forward."""
    recurring: dict[str, int] = defaultdict(int)
    everyday: dict[str, int] = defaultdict(int)
    for row in await _spending_rows(user_id, session, date_from, date_to):
        target = recurring if row.is_recurring else everyday
        target[row.category or "other"] += -row.amount_paise
    return dict(recurring), dict(everyday)
