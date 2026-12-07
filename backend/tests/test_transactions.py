import uuid
from datetime import UTC, date, datetime, time

import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import Settings
from app.db.base import Base
from app.db.models import MetricSnapshot, Transaction, User
from app.domain.categories import CATEGORIES
from app.domain.clock import IST
from app.main import create_app
from app.metrics.profile import financial_profile
from app.seed.service import seed_user
from app.services.dashboard import build_dashboard
from app.services.transactions import (
    ListQuery,
    NewTransaction,
    NotAllowed,
    TransactionEdit,
    add_transaction,
    delete_transaction,
    edit_transaction,
    list_transactions,
    transaction_detail,
)
from app.tools.budget import FLEXIBLE_CATEGORIES
from app.tools.finance import get_transactions
from app.tools.schemas import GetTransactionsInput

AS_OF = date(2026, 12, 18)
NOW = datetime.combine(AS_OF, time(19, 30), IST)


@pytest.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _seeded(session, code: str = "A") -> uuid.UUID:  # type: ignore[no-untyped-def]
    user = User(auth0_id=f"auth0|txn-{code}", email=f"txn-{code}@example.com")
    session.add(user)
    await session.flush()
    await seed_user(session, user.id, code, seed="txn", as_of=AS_OF)
    await session.commit()
    return user.id


async def _biggest_flexible_this_month(session, user_id) -> Transaction:  # type: ignore[no-untyped-def]
    rows = await session.scalars(
        select(Transaction)
        .where(
            Transaction.user_id == user_id,
            Transaction.category.in_(FLEXIBLE_CATEGORIES),
            Transaction.occurred_at >= datetime(2026, 12, 1, tzinfo=UTC),
        )
        .order_by(Transaction.amount_paise)
    )
    return next(iter(rows))


@pytest.mark.parametrize("code", list("ABCDE"))
async def test_every_category_in_the_data_can_be_chosen(session_factory, code: str) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session, code)
        used = set(
            await session.scalars(
                select(Transaction.category).where(Transaction.user_id == user_id)
            )
        )
    assert used <= CATEGORIES


async def test_month_list_groups_by_day_with_totals(session_factory) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session)
        page = await list_transactions(user_id, ListQuery(), session, today=AS_OF)
    assert page.month == date(2026, 12, 1)
    assert len(page.months) == 12 and page.months[0] == date(2026, 12, 1)
    assert [g.day for g in page.days] == sorted((g.day for g in page.days), reverse=True)
    assert all(g.day.month == 12 and g.day <= AS_OF for g in page.days)
    items = [item for group in page.days for item in group.items]
    assert page.totals.count == len(items)
    # A card bill paid from savings is out of the bank and into the card: listed, not counted.
    counted = [i for i in items if i.category != "credit_card_payment"]
    assert page.totals.moves_count == len(items) - len(counted) > 0
    assert page.totals.out_paise == -sum(i.amount_paise for i in counted if i.amount_paise < 0)
    assert page.totals.in_paise == sum(i.amount_paise for i in counted if i.amount_paise > 0)
    assert all(
        g.out_paise
        == -sum(
            i.amount_paise
            for i in g.items
            if i.amount_paise < 0 and i.category != "credit_card_payment"
        )
        for g in page.days
    )
    assert {c.key for c in page.categories} == CATEGORIES


async def test_search_looks_across_every_month(session_factory) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session)
        page = await list_transactions(user_id, ListQuery(q="swiggy"), session, today=AS_OF)
    assert page.month is None
    names = {item.name.lower() for group in page.days for item in group.items}
    # The bank description is searched too: "SWIGGY INSTAMART" finds Instamart.
    assert "swiggy" in names
    assert len({group.day.month for group in page.days}) > 1


async def test_an_imported_transaction_shows_its_sources(session_factory) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session)
        row = await _biggest_flexible_this_month(session, user_id)
        detail = await transaction_detail(user_id, row.id, session)
    assert detail.origin == "imported" and detail.sources
    assert all(source.raw_text for source in detail.sources)


async def test_excluding_hides_it_from_every_figure_but_not_from_the_list(session_factory) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session)
        before = await build_dashboard(user_id, session, as_of=AS_OF)
        row = await _biggest_flexible_this_month(session, user_id)
        amount = -row.amount_paise
        await edit_transaction(user_id, row.id, TransactionEdit(excluded=True), session, now=NOW)
        await session.commit()

        after = await build_dashboard(user_id, session, as_of=AS_OF)
        assert after.month_spent_paise == before.month_spent_paise - amount
        # The bank balance and net worth don't change: the money did move.
        assert after.money.savings_paise == before.money.savings_paise
        assert after.money.net_worth_paise == before.money.net_worth_paise
        tool_rows = await get_transactions(
            user_id, GetTransactionsInput(limit=500), session, as_of=AS_OF
        )
        assert row.id not in {t.transaction_id for t in tool_rows}

        page = await list_transactions(user_id, ListQuery(), session, today=AS_OF)
        listed = {i.id: i for g in page.days for i in g.items}
        assert listed[row.id].excluded and page.totals.excluded_count == 1

        await edit_transaction(user_id, row.id, TransactionEdit(excluded=False), session, now=NOW)
        again = await build_dashboard(user_id, session, as_of=AS_OF)
        assert again.month_spent_paise == before.month_spent_paise


async def test_a_cash_entry_counts_as_spending_but_moves_no_balance(session_factory) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session)
        before = await build_dashboard(user_id, session, as_of=AS_OF)
        history_before = [
            p.net_worth_paise
            for p in (await financial_profile(user_id, session, as_of=AS_OF)).history
        ]
        entry = NewTransaction(
            amount_paise=45_000,
            name="Chai and samosa",
            category="dining_out",
            day=date(2026, 12, 10),
        )
        added = await add_transaction(user_id, entry, session, now=NOW)
        assert (
            added.account_name == "Cash"
            and added.origin == "manual"
            and added.amount_paise == -45_000
        )

        after = await build_dashboard(user_id, session, as_of=AS_OF)
        assert after.month_spent_paise == before.month_spent_paise + 45_000
        assert after.money.savings_paise == before.money.savings_paise
        history_after = [
            p.net_worth_paise
            for p in (await financial_profile(user_id, session, as_of=AS_OF)).history
        ]
        assert history_after == history_before

        edited = await edit_transaction(
            user_id,
            added.id,
            TransactionEdit(amount_paise=60_000, day=date(2026, 12, 12)),
            session,
            now=NOW,
        )
        assert edited.amount_paise == -60_000 and edited.day == date(2026, 12, 12)
        with pytest.raises(NotAllowed):
            await edit_transaction(
                user_id, added.id, TransactionEdit(excluded=True), session, now=NOW
            )

        await delete_transaction(user_id, added.id, session)
        gone = await build_dashboard(user_id, session, as_of=AS_OF)
        assert gone.month_spent_paise == before.month_spent_paise


async def test_imported_transactions_keep_the_banks_amount_and_cant_be_deleted(
    session_factory,
) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session)
        row = await _biggest_flexible_this_month(session, user_id)
        with pytest.raises(NotAllowed):
            await edit_transaction(
                user_id, row.id, TransactionEdit(amount_paise=100), session, now=NOW
            )
        with pytest.raises(NotAllowed):
            await delete_transaction(user_id, row.id, session)


async def test_a_merchant_rule_recategorises_every_transaction_from_it(session_factory) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session)
        row = await _biggest_flexible_this_month(session, user_id)
        merchant = row.merchant
        assert merchant
        detail = await edit_transaction(
            user_id,
            row.id,
            TransactionEdit(category="gifts_charity", apply_to_merchant=True, note="Birthday"),
            session,
            now=NOW,
        )
        assert (
            detail.rule_category == "gifts_charity" and detail.note == "Birthday" and detail.edited
        )
        categories = set(
            await session.scalars(
                select(Transaction.category).where(
                    Transaction.user_id == user_id, Transaction.merchant == merchant
                )
            )
        )
        assert categories == {"gifts_charity"}


async def test_an_edit_clears_snapshots_from_its_month_on(session_factory) -> None:
    async with session_factory() as session:
        user_id = await _seeded(session)
        await financial_profile(user_id, session, as_of=AS_OF)  # stores completed months
        months = set(
            await session.scalars(
                select(MetricSnapshot.month).where(MetricSnapshot.user_id == user_id)
            )
        )
        assert date(2026, 9, 1) in months and date(2026, 10, 1) in months
        sept = await session.scalar(
            select(Transaction).where(
                Transaction.user_id == user_id,
                Transaction.occurred_at >= datetime(2026, 9, 10, tzinfo=UTC),
                Transaction.occurred_at < datetime(2026, 9, 20, tzinfo=UTC),
            )
        )
        assert sept is not None
        await edit_transaction(user_id, sept.id, TransactionEdit(note="checked"), session, now=NOW)
        left = set(
            await session.scalars(
                select(MetricSnapshot.month).where(MetricSnapshot.user_id == user_id)
            )
        )
    assert left and max(left) < date(2026, 9, 1)


async def test_transactions_api_for_the_development_user() -> None:
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        qdrant_url="http://127.0.0.1:1",
        dev_auth0_id="dev|txn",
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with app.state.database.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with app.state.database.session_factory() as session:
            user = User(auth0_id="dev|txn", email="txn-api@example.com")
            session.add(user)
            await session.flush()
            await seed_user(session, user.id, "A", seed="txn-api", as_of=date.today())
            await session.commit()
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            listing = await client.get("/v1/transactions")
            assert listing.status_code == 200 and listing.json()["days"]
            imported_id = listing.json()["days"][0]["items"][0]["id"]

            created = await client.post(
                "/v1/transactions",
                json={
                    "amount_paise": 20_000,
                    "name": "Auto",
                    "category": "transport",
                    "day": date.today().isoformat(),
                },
            )
            assert created.status_code == 201
            new_id = created.json()["id"]
            bad = await client.post(
                "/v1/transactions",
                json={
                    "amount_paise": 20_000,
                    "name": "Auto",
                    "category": "nope",
                    "day": date.today().isoformat(),
                },
            )
            assert bad.status_code == 422

            patched = await client.patch(
                f"/v1/transactions/{new_id}", json={"note": "to the station"}
            )
            assert patched.status_code == 200 and patched.json()["note"] == "to the station"
            assert (await client.delete(f"/v1/transactions/{imported_id}")).status_code == 409
            assert (await client.delete(f"/v1/transactions/{new_id}")).status_code == 204
            assert (await client.get(f"/v1/transactions/{uuid.uuid4()}")).status_code == 404
