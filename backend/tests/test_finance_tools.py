from datetime import date

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models import Goal, User
from app.domain.enums import DataSource, GoalStatus
from app.domain.money import rupees_to_paise
from app.seed.service import seed_user
from app.tools.finance import (
    analyze_spending,
    compare_periods,
    estimate_savings_room,
    get_balance,
    get_transactions,
    get_upcoming_bills,
    simulate_purchase,
    upcoming_bills_report,
)
from app.tools.registry import FINANCE_TOOLS
from app.tools.schemas import (
    AnalyzeSpendingInput,
    ComparePeriodsInput,
    EmptyInput,
    GetTransactionsInput,
    SimulatePurchaseInput,
    SpendingWindow,
    UpcomingBillsInput,
)

AS_OF = date(2026, 9, 15)


@pytest.fixture
async def seeded_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        user = User(auth0_id="auth0|tools", email="tools@example.com")
        other = User(auth0_id="auth0|other-tools", email="other-tools@example.com")
        session.add_all([user, other])
        await session.flush()
        result = await seed_user(session, user.id, "A", seed="tools", as_of=AS_OF)
        await session.commit()
        yield session, user, other, result
    await engine.dispose()


async def test_seed_service_is_idempotent(seeded_session) -> None:
    session, user, _, original = seeded_session

    repeated = await seed_user(session, user.id, "B", as_of=AS_OF)

    assert original.already_seeded is False
    assert repeated.already_seeded is True
    assert repeated.account_count == 0


async def test_balance_report_uses_account_kind_semantics(seeded_session) -> None:
    session, user, _, _ = seeded_session

    report = await get_balance(user.id, EmptyInput(), session)

    savings = [a for a in report.accounts if a.kind == "savings"]
    assert report.total_savings_paise == sum(a.current_balance_paise for a in savings) > 0
    cards = [a for a in report.accounts if a.kind == "credit_card"]
    assert report.total_credit_card_outstanding_paise == sum(c.current_balance_paise for c in cards)
    assert report.total_credit_card_outstanding_paise > 0
    assert report.net_position_paise == (
        report.total_savings_paise - report.total_credit_card_outstanding_paise
    )
    for card in cards:
        assert card.credit_limit_paise is not None and card.account_mask
        assert card.available_credit_paise == card.credit_limit_paise - card.current_balance_paise


async def test_transaction_queries_are_filtered_and_tenant_scoped(seeded_session) -> None:
    session, user, other, _ = seeded_session
    query = GetTransactionsInput(
        date_from=date(2026, 8, 1),
        date_to=AS_OF,
        category="food_delivery",
        limit=500,
    )

    own_rows = await get_transactions(user.id, query, session, as_of=AS_OF)
    other_rows = await get_transactions(other.id, query, session, as_of=AS_OF)

    assert own_rows
    assert all(row.category == "food_delivery" for row in own_rows)
    assert other_rows == []


async def test_upcoming_bills_are_bounded_by_horizon(seeded_session) -> None:
    session, user, _, _ = seeded_session

    bills = await get_upcoming_bills(
        user.id, UpcomingBillsInput(horizon_days=30), session, as_of=AS_OF
    )

    assert bills
    assert all(AS_OF <= bill.next_expected_at.date() <= date(2026, 10, 15) for bill in bills)


async def test_spending_analysis_finds_profile_wrinkles(seeded_session) -> None:
    session, user, _, _ = seeded_session

    analysis = await analyze_spending(
        user.id,
        AnalyzeSpendingInput(window=SpendingWindow.LAST_6_MONTHS),
        session,
        as_of=AS_OF,
    )
    pattern_kinds = {pattern.kind for pattern in analysis.patterns_detected}

    assert analysis.total_spend_paise > 0
    assert analysis.date_from == date(2026, 4, 1)
    assert analysis.date_to == AS_OF
    assert analysis.by_category[0].amount_paise >= analysis.by_category[-1].amount_paise
    assert "weekday_vs_weekend_spike" in pattern_kinds
    assert "dormant_subscription" in pattern_kinds
    assert "small_recurring_drain_total" in pattern_kinds
    assert not any(
        pattern.kind == "new_merchant_high_spend" and pattern.merchant == "rent"
        for pattern in analysis.patterns_detected
    )
    assert not any(
        pattern.kind == "weekday_vs_weekend_spike" and pattern.category == "rent"
        for pattern in analysis.patterns_detected
    )


async def test_spending_analysis_handles_a_user_with_no_transactions(seeded_session) -> None:
    session, _, other, _ = seeded_session

    analysis = await analyze_spending(
        other.id,
        AnalyzeSpendingInput(window=SpendingWindow.LAST_MONTH),
        session,
        as_of=AS_OF,
    )

    assert analysis.total_spend_paise == 0
    assert analysis.by_category == []
    assert analysis.patterns_detected == []


async def test_compare_periods_returns_deterministic_category_differences(seeded_session) -> None:
    session, user, _, _ = seeded_session

    comparison = await compare_periods(
        user.id,
        ComparePeriodsInput(
            period_a=SpendingWindow.THIS_MONTH_SO_FAR,
            period_b=SpendingWindow.LAST_MONTH,
        ),
        session,
        as_of=AS_OF,
    )

    assert comparison.period_a.window == SpendingWindow.THIS_MONTH_SO_FAR
    assert comparison.period_b.window == SpendingWindow.LAST_MONTH
    assert comparison.diff_by_category


async def test_purchase_simulation_accounts_for_goals(seeded_session) -> None:
    session, user, _, _ = seeded_session
    session.add(
        Goal(
            user_id=user.id,
            description="Save for a Europe trip",
            target_amount_paise=rupees_to_paise(150000),
            progress_amount_paise=rupees_to_paise(50000),
            target_date=date(2027, 9, 15),
            status=GoalStatus.ACTIVE,
            source=DataSource.USER_STATED,
        )
    )
    await session.commit()

    result = await simulate_purchase(
        user.id,
        SimulatePurchaseInput(amount_paise=rupees_to_paise(25000)),
        session,
        as_of=AS_OF,
    )

    assert result.goal_buffer_needed_paise > 0
    assert result.committed_outflows_paise > 0
    assert result.headroom_after_purchase_paise > 0
    assert result.verdict in {"comfortable", "tight"}

    blocked = await simulate_purchase(
        user.id,
        SimulatePurchaseInput(amount_paise=rupees_to_paise(200000)),
        session,
        as_of=AS_OF,
    )
    assert blocked.verdict == "blocked"


def test_tool_registry_exposes_strict_input_schemas() -> None:
    assert set(FINANCE_TOOLS) == {
        "get_balance",
        "get_transactions",
        "get_upcoming_bills",
        "get_goals",
        "analyze_spending",
        "compare_periods",
        "estimate_savings_room",
        "simulate_purchase",
        "get_budget",
        "set_budget",
        "get_savings_plan",
        "set_savings_target",
        "get_savings_priorities",
        "get_financial_profile",
        "get_investments",
        "prepay_or_invest",
        "get_protection",
    }
    schema = FINANCE_TOOLS["simulate_purchase"].openai_schema()
    assert schema["function"]["parameters"]["additionalProperties"] is False

    with pytest.raises(ValidationError):
        GetTransactionsInput(limit=501)


async def test_agent_facing_bills_tool_includes_a_code_computed_total(seeded_session) -> None:
    session, user, _, _ = seeded_session
    query = UpcomingBillsInput(horizon_days=30)
    bills = await get_upcoming_bills(user.id, query, session, as_of=AS_OF)
    report = await upcoming_bills_report(user.id, query, session, as_of=AS_OF)
    assert report.bills == bills
    assert report.total_paise == sum(bill.amount_paise for bill in bills) > 0
    this_month = sum(b.amount_paise for b in bills if b.next_expected_at.month == AS_OF.month)
    assert report.due_this_month_paise == this_month
    assert report.due_this_month_paise + report.due_after_this_month_paise == report.total_paise
    assert FINANCE_TOOLS["get_upcoming_bills"].handler is upcoming_bills_report


async def test_savings_room_adds_up_and_counts_only_this_months_bills(seeded_session) -> None:
    session, user, _, _ = seeded_session
    room = await estimate_savings_room(user.id, EmptyInput(), session, as_of=AS_OF)

    assert room.month == "2026-09"
    assert room.days_left_in_month == 15
    assert room.income_this_month_paise == rupees_to_paise(140000)  # persona A's salary on the 1st
    assert room.room_before_goals_paise == (
        room.income_this_month_paise
        - room.spent_so_far_paise
        - room.bills_still_due_paise
        - room.expected_everyday_spending_paise
    )
    assert room.room_after_goals_paise == (
        room.room_before_goals_paise - room.goal_contributions_due_paise
    )
    # Only bills between tomorrow and the 30th; next month's rent on the 5th is not this month's.
    upcoming = await get_upcoming_bills(
        user.id, UpcomingBillsInput(horizon_days=30), session, as_of=AS_OF
    )
    this_month = [b for b in upcoming if AS_OF < b.next_expected_at.date() <= date(2026, 9, 30)]
    assert room.bills_still_due_paise == sum(b.amount_paise for b in this_month)
    assert FINANCE_TOOLS["estimate_savings_room"].handler is estimate_savings_room


async def test_savings_room_on_the_last_day_expects_nothing_more(seeded_session) -> None:
    session, user, _, _ = seeded_session
    room = await estimate_savings_room(user.id, EmptyInput(), session, as_of=date(2026, 9, 30))
    assert room.days_left_in_month == 0
    assert room.bills_still_due_paise == 0
    assert room.expected_everyday_spending_paise == 0
