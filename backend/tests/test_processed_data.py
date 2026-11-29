"""The processed sample data behaves like real statements, SMS and notifications would."""

import uuid
from datetime import date

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models import CardStatement, Transaction, TransactionSource, User
from app.domain.clock import IST
from app.domain.enums import AccountKind, SourceKind, TransactionChannel
from app.seed.generator import CARD_PAYMENT_CATEGORY, generate_seed
from app.seed.profiles import PROFILES
from app.seed.service import seed_user
from app.tools.finance import analyze_spending, card_dues, upcoming_bills_report
from app.tools.schemas import AnalyzeSpendingInput, SpendingWindow, UpcomingBillsInput

AS_OF = date(2026, 11, 29)
USER = uuid.UUID("33333333-3333-3333-3333-333333333333")


@pytest.mark.parametrize("code", sorted(PROFILES))
def test_card_statements_add_up_and_cards_stay_within_limit(code: str) -> None:
    seed = generate_seed(USER, code, seed="processed", as_of=AS_OF)
    cards = {a.id: a for a in seed.accounts if a.kind == AccountKind.CREDIT_CARD}
    for account in cards.values():
        assert account.current_balance_paise <= (account.credit_limit_paise or 0)

    for statement in seed.card_statements:
        assert statement.total_due_paise > 0
        assert 0 < statement.minimum_due_paise <= statement.total_due_paise
        assert (statement.due_date - statement.period_end).days == 20
        assert statement.period_start <= statement.period_end


@pytest.mark.parametrize("code", sorted(PROFILES))
def test_every_card_payment_appears_on_both_sides(code: str) -> None:
    seed = generate_seed(USER, code, seed="processed", as_of=AS_OF)
    payments = [t for t in seed.transactions if t.category == CARD_PAYMENT_CATEGORY]
    outgoing = sorted(-t.amount_paise for t in payments if t.amount_paise < 0)
    incoming = sorted(t.amount_paise for t in payments if t.amount_paise > 0)
    assert outgoing == incoming and outgoing
    assert all(t.channel == TransactionChannel.INTERNAL for t in payments)


@pytest.mark.parametrize("code", sorted(PROFILES))
def test_sources_match_what_each_channel_would_produce(code: str) -> None:
    seed = generate_seed(USER, code, seed="processed", as_of=AS_OF)
    kinds_by_account = {a.id: a.kind for a in seed.accounts}
    for tx in seed.transactions:
        kinds = [s.kind for s in tx.sources]
        assert kinds, tx
        card = kinds_by_account[tx.account_id] == AccountKind.CREDIT_CARD
        assert (SourceKind.CARD_STATEMENT in kinds or SourceKind.BANK_STATEMENT in kinds) or (
            SourceKind.SMS in kinds
        )
        if card:
            assert SourceKind.BANK_STATEMENT not in kinds
            assert SourceKind.UPI_NOTIFICATION not in kinds
        if tx.channel == TransactionChannel.UPI:
            assert tx.counterparty and "@" in tx.counterparty
            assert SourceKind.UPI_NOTIFICATION in kinds
        for source in tx.sources:
            # Every source states the transaction's amount, as a bank would print it.
            if source.kind == SourceKind.SMS:
                rupees = f"{abs(tx.amount_paise) // 100:,}"
                assert rupees in source.raw_text, source.raw_text


def test_current_month_is_known_only_from_sms_and_notifications() -> None:
    seed = generate_seed(USER, "A", seed="processed", as_of=AS_OF)
    savings = next(a.id for a in seed.accounts if a.kind == AccountKind.SAVINGS)
    this_month = [
        t
        for t in seed.transactions
        if t.account_id == savings and t.occurred_at.astimezone(IST).date() >= date(2026, 11, 1)
    ]
    assert this_month
    assert all(SourceKind.BANK_STATEMENT not in {s.kind for s in t.sources} for t in this_month)


def test_the_card_balance_story_holds_for_the_revolver() -> None:
    seed = generate_seed(USER, "B", seed="processed", as_of=AS_OF)
    charges = [t for t in seed.transactions if t.channel == TransactionChannel.CARD_CHARGES]
    assert len(charges) >= 10  # interest and GST every cycle
    totals = [s.total_due_paise for s in seed.card_statements]
    assert min(totals) > 100_000 * 100 * 0.9  # around ₹1 lakh, month after month


@pytest.fixture
async def seeded_b():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        user = User(auth0_id="auth0|processed", email="processed@example.com")
        session.add(user)
        await session.flush()
        await seed_user(session, user.id, "B", seed="processed", as_of=AS_OF)
        await session.commit()
        yield session, user
    await engine.dispose()


async def test_sources_and_statements_are_stored(seeded_b) -> None:
    session, user = seeded_b
    sources = await session.scalar(
        select(func.count())
        .select_from(TransactionSource)
        .where(TransactionSource.user_id == user.id)
    )
    transactions = await session.scalar(
        select(func.count()).select_from(Transaction).where(Transaction.user_id == user.id)
    )
    statements = await session.scalar(
        select(func.count()).select_from(CardStatement).where(CardStatement.user_id == user.id)
    )
    assert sources and transactions and sources > transactions  # most have more than one
    assert statements and statements >= 5


async def test_card_payments_are_never_counted_as_spending(seeded_b) -> None:
    session, user = seeded_b
    analysis = await analyze_spending(
        user.id, AnalyzeSpendingInput(window=SpendingWindow.LAST_3_MONTHS), session, as_of=AS_OF
    )
    categories = {c.category for c in analysis.by_category}
    assert CARD_PAYMENT_CATEGORY not in categories
    assert "card_interest_fees" in categories  # interest *is* a cost


async def test_card_dues_show_the_latest_statement_and_what_is_left(seeded_b) -> None:
    session, user = seeded_b
    [due] = await card_dues(user.id, session, as_of=AS_OF)
    assert due.statement_period_end == date(2026, 11, 12)
    assert due.due_date == date(2026, 12, 2)
    assert due.status == "unpaid"  # B pays the day before it's due
    assert due.still_due_paise == due.total_due_paise

    report = await upcoming_bills_report(
        user.id, UpcomingBillsInput(horizon_days=7), session, as_of=AS_OF
    )
    assert [d.card_name for d in report.card_dues] == [due.card_name]
