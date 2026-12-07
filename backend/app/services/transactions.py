"""The Transactions page: list, look at the source, add, edit, exclude and delete.

Every change lands in the same `transactions` table the tools, metrics and dashboard read, so
each page shows it on the next load:
- an excluded transaction is hidden from every figure by app/db/visibility.py;
- a manual entry counts as spending or income but never moves a balance, which comes from
  the bank;
- stored monthly snapshots from the changed month on are cleared, so they're written again.
"""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.presentation import category_label
from app.db.models import Account, CategoryRule, MetricSnapshot, Transaction, TransactionSource
from app.db.visibility import INCLUDE_EXCLUDED
from app.domain.categories import CATEGORIES, CATEGORY_GROUPS
from app.domain.clock import IST
from app.domain.enums import AccountKind, TransactionChannel, TransactionOrigin

SEARCH_LIMIT = 500  # rows across all months when searching everything
# Money moving between the person's own accounts: a card bill paid from savings shows as money
# out of the bank and money into the card. Listed, but not counted as money in or out.
MOVES = frozenset({"credit_card_payment"})
CASH_ACCOUNT_NAME = "Cash"


class TransactionNotFound(Exception):
    pass


class NotAllowed(Exception):
    """A change the transaction's origin doesn't allow (deleting an imported one)."""


# ---- views


class TransactionItem(BaseModel):
    id: uuid.UUID
    occurred_at: datetime
    day: date  # in India time
    name: str
    merchant: str | None
    amount_paise: int  # negative for money out
    category: str
    category_label: str
    account_id: uuid.UUID
    account_name: str
    channel: str | None
    counterparty: str | None
    reference: str | None
    note: str | None
    origin: str
    excluded: bool
    edited: bool
    is_recurring: bool


class SourceView(BaseModel):
    kind: str
    sender: str | None
    raw_text: str
    received_at: datetime


class TransactionDetail(TransactionItem):
    description_raw: str
    sources: list[SourceView]
    rule_category: str | None  # the merchant's "always categorise as" rule, if any


class DayGroup(BaseModel):
    day: date
    in_paise: int
    out_paise: int
    items: list[TransactionItem]


class Totals(BaseModel):
    count: int
    in_paise: int
    out_paise: int  # positive
    excluded_count: int
    moves_count: int  # card bill payments between own accounts, listed but not counted


class AccountOption(BaseModel):
    id: uuid.UUID
    name: str
    kind: str


class CategoryOption(BaseModel):
    key: str
    label: str
    group: str


class TransactionList(BaseModel):
    month: date | None  # first day; None when searching every month
    months: list[date]  # months with transactions, newest first
    totals: Totals
    days: list[DayGroup]  # newest first
    accounts: list[AccountOption]
    categories: list[CategoryOption]
    truncated: bool


Direction = Literal["in", "out"]


class ListQuery(BaseModel):
    month: date | None = None
    q: str | None = None
    category: str | None = None
    account_id: uuid.UUID | None = None
    direction: Direction | None = None


class NewTransaction(BaseModel):
    direction: Direction = "out"
    amount_paise: int = Field(gt=0, le=10_000_000_000)
    name: str = Field(min_length=1, max_length=120)
    category: str
    day: date
    account_id: uuid.UUID | None = None  # None: the person's Cash account
    note: str | None = Field(default=None, max_length=500)

    @field_validator("category")
    @classmethod
    def _known(cls, value: str) -> str:
        if value not in CATEGORIES:
            raise ValueError(f"Unknown category: {value}")
        return value


class TransactionEdit(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    category: str | None = None
    note: str | None = Field(default=None, max_length=500)  # "" clears it
    excluded: bool | None = None
    # With a category: use it for every transaction from this merchant, now and later.
    apply_to_merchant: bool = False
    # Manual entries only: the bank never saw them, so the person owns every field.
    amount_paise: int | None = Field(default=None, gt=0, le=10_000_000_000)
    direction: Direction | None = None
    day: date | None = None

    @field_validator("category")
    @classmethod
    def _known(cls, value: str | None) -> str | None:
        if value is not None and value not in CATEGORIES:
            raise ValueError(f"Unknown category: {value}")
        return value


# ---- helpers


def _utc(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=IST).astimezone(UTC)


def _month_start(day: date) -> date:
    return day.replace(day=1)


def _next_month(day: date) -> date:
    return (day.replace(day=28) + timedelta(days=4)).replace(day=1)


def _ist_day(moment: datetime) -> date:
    aware = moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
    return aware.astimezone(IST).date()


def _item(row: Transaction, accounts: dict[uuid.UUID, Account]) -> TransactionItem:
    category = row.category or "other"
    account = accounts.get(row.account_id)
    return TransactionItem(
        id=row.id,
        occurred_at=row.occurred_at,
        day=_ist_day(row.occurred_at),
        name=row.description_clean or row.merchant or row.description_raw,
        merchant=row.merchant,
        amount_paise=row.amount_paise,
        category=category,
        category_label=category_label(category).capitalize(),
        account_id=row.account_id,
        account_name=account.name if account else "Account",
        channel=row.channel,
        counterparty=row.counterparty,
        reference=row.reference,
        note=row.note,
        origin=row.origin,
        excluded=row.excluded_at is not None,
        edited=row.edited_at is not None,
        is_recurring=row.is_recurring,
    )


async def _accounts(user_id: uuid.UUID, session: AsyncSession) -> dict[uuid.UUID, Account]:
    rows = await session.scalars(
        select(Account).where(Account.user_id == user_id).order_by(Account.created_at)
    )
    return {row.id: row for row in rows}


def _categories() -> list[CategoryOption]:
    return [
        CategoryOption(key=code, label=category_label(code).capitalize(), group=group)
        for group, codes in CATEGORY_GROUPS
        for code in codes
    ]


async def _get(user_id: uuid.UUID, transaction_id: uuid.UUID, session: AsyncSession) -> Transaction:
    row = await session.scalar(
        select(Transaction)
        .where(Transaction.id == transaction_id, Transaction.user_id == user_id)
        .execution_options(**{INCLUDE_EXCLUDED: True})
    )
    if row is None:
        raise TransactionNotFound(transaction_id)
    return row


async def _changed(user_id: uuid.UUID, session: AsyncSession, *days: date) -> None:
    """Clear stored monthly snapshots from the earliest changed month on (net worth carries
    forward), so they're written again from the new data."""
    first = _month_start(min(days))
    await session.execute(
        delete(MetricSnapshot).where(
            MetricSnapshot.user_id == user_id, MetricSnapshot.month >= first
        )
    )


async def _cash_account(user_id: uuid.UUID, session: AsyncSession) -> Account:
    """Where cash spends live. Its balance is never tracked: manual entries don't move one."""
    account = await session.scalar(
        select(Account).where(
            Account.user_id == user_id,
            Account.kind == AccountKind.WALLET,
            Account.name == CASH_ACCOUNT_NAME,
        )
    )
    if account is None:
        account = Account(
            user_id=user_id,
            name=CASH_ACCOUNT_NAME,
            kind=AccountKind.WALLET,
            current_balance_paise=0,
        )
        session.add(account)
        await session.flush()
    return account


# ---- operations


async def list_transactions(
    user_id: uuid.UUID, query: ListQuery, session: AsyncSession, *, today: date
) -> TransactionList:
    searching = bool(query.q and query.q.strip())
    month = (
        _month_start(query.month) if query.month else (None if searching else _month_start(today))
    )
    statement = (
        select(Transaction)
        .where(Transaction.user_id == user_id)
        .order_by(Transaction.occurred_at.desc())
        .execution_options(**{INCLUDE_EXCLUDED: True})
    )
    if month is not None:
        statement = statement.where(
            Transaction.occurred_at >= _utc(month),
            Transaction.occurred_at < _utc(_next_month(month)),
        )
    if searching and query.q:
        pattern = f"%{query.q.strip().lower()}%"
        statement = statement.where(
            or_(
                func.lower(Transaction.description_clean).like(pattern),
                func.lower(Transaction.description_raw).like(pattern),
                func.lower(Transaction.merchant).like(pattern),
                func.lower(Transaction.counterparty).like(pattern),
                func.lower(Transaction.note).like(pattern),
            )
        )
    if query.category:
        statement = statement.where(Transaction.category == query.category)
    if query.account_id:
        statement = statement.where(Transaction.account_id == query.account_id)
    if query.direction == "in":
        statement = statement.where(Transaction.amount_paise > 0)
    elif query.direction == "out":
        statement = statement.where(Transaction.amount_paise < 0)
    if month is None:
        statement = statement.limit(SEARCH_LIMIT + 1)

    rows = list(await session.scalars(statement))
    truncated = month is None and len(rows) > SEARCH_LIMIT
    rows = rows[:SEARCH_LIMIT] if truncated else rows
    accounts = await _accounts(user_id, session)
    items = [_item(row, accounts) for row in rows]

    days: dict[date, DayGroup] = {}
    for item in items:
        group = days.setdefault(item.day, DayGroup(day=item.day, in_paise=0, out_paise=0, items=[]))
        group.items.append(item)
        if item.excluded or item.category in MOVES:
            continue  # shown (an excluded one can be included again), but not counted
        if item.amount_paise > 0:
            group.in_paise += item.amount_paise
        else:
            group.out_paise -= item.amount_paise
    kept = [item for item in items if not item.excluded]
    counted = [item for item in kept if item.category not in MOVES]

    month_rows = await session.execute(
        select(Transaction.occurred_at)
        .where(Transaction.user_id == user_id)
        .execution_options(**{INCLUDE_EXCLUDED: True})
    )
    months = sorted({_month_start(_ist_day(when)) for (when,) in month_rows}, reverse=True)

    return TransactionList(
        month=month,
        months=months,
        totals=Totals(
            count=len(kept),
            in_paise=sum(i.amount_paise for i in counted if i.amount_paise > 0),
            out_paise=-sum(i.amount_paise for i in counted if i.amount_paise < 0),
            excluded_count=len(items) - len(kept),
            moves_count=len(kept) - len(counted),
        ),
        days=list(days.values()),
        accounts=[
            AccountOption(id=a.id, name=a.name, kind=a.kind.value) for a in accounts.values()
        ],
        categories=_categories(),
        truncated=truncated,
    )


async def transaction_detail(
    user_id: uuid.UUID, transaction_id: uuid.UUID, session: AsyncSession
) -> TransactionDetail:
    row = await _get(user_id, transaction_id, session)
    accounts = await _accounts(user_id, session)
    sources = await session.scalars(
        select(TransactionSource)
        .where(TransactionSource.transaction_id == row.id)
        .order_by(TransactionSource.received_at)
    )
    rule = (
        await session.scalar(
            select(CategoryRule.category).where(
                CategoryRule.user_id == user_id, CategoryRule.merchant == row.merchant
            )
        )
        if row.merchant
        else None
    )
    return TransactionDetail(
        **_item(row, accounts).model_dump(),
        description_raw=row.description_raw,
        sources=[
            SourceView(kind=s.kind, sender=s.sender, raw_text=s.raw_text, received_at=s.received_at)
            for s in sources
        ],
        rule_category=rule,
    )


async def add_transaction(
    user_id: uuid.UUID, entry: NewTransaction, session: AsyncSession, *, now: datetime
) -> TransactionDetail:
    if entry.account_id is None:
        account = await _cash_account(user_id, session)
    else:
        accounts = await _accounts(user_id, session)
        if entry.account_id not in accounts:
            raise TransactionNotFound(entry.account_id)
        account = accounts[entry.account_id]
    local_now = now.astimezone(IST)
    # Today's entry gets the current time; an earlier day sits at midday.
    when = (
        local_now if entry.day == local_now.date() else datetime.combine(entry.day, time(12), IST)
    )
    name = entry.name.strip()
    row = Transaction(
        user_id=user_id,
        account_id=account.id,
        amount_paise=entry.amount_paise if entry.direction == "in" else -entry.amount_paise,
        occurred_at=when.astimezone(UTC),
        description_raw=name,
        description_clean=name,
        category=entry.category,
        category_confidence=1.0,
        merchant=name,
        channel=TransactionChannel.CASH.value if account.name == CASH_ACCOUNT_NAME else None,
        note=(entry.note or "").strip() or None,
        origin=TransactionOrigin.MANUAL.value,
    )
    session.add(row)
    await session.flush()
    await _changed(user_id, session, entry.day)
    return await transaction_detail(user_id, row.id, session)


async def edit_transaction(
    user_id: uuid.UUID,
    transaction_id: uuid.UUID,
    edit: TransactionEdit,
    session: AsyncSession,
    *,
    now: datetime,
) -> TransactionDetail:
    row = await _get(user_id, transaction_id, session)
    manual = row.origin == TransactionOrigin.MANUAL.value
    if not manual and (edit.amount_paise is not None or edit.direction or edit.day):
        raise NotAllowed("Amount and date come from the bank; exclude it instead.")
    changed_days = [_ist_day(row.occurred_at)]

    if edit.name is not None:
        row.description_clean = edit.name.strip()
    if edit.note is not None:
        row.note = edit.note.strip() or None
    if edit.excluded is not None:
        if manual and edit.excluded:
            raise NotAllowed("A manual entry can be deleted rather than excluded.")
        row.excluded_at = now if edit.excluded else None
    if edit.category is not None:
        row.category = edit.category
        row.category_confidence = 1.0
        if edit.apply_to_merchant and row.merchant:
            await _apply_rule(user_id, row.merchant, edit.category, session, now=now)
    if manual:
        amount = abs(row.amount_paise) if edit.amount_paise is None else edit.amount_paise
        direction = edit.direction or ("in" if row.amount_paise > 0 else "out")
        row.amount_paise = amount if direction == "in" else -amount
        if edit.day is not None and edit.day != _ist_day(row.occurred_at):
            row.occurred_at = datetime.combine(edit.day, time(12), IST).astimezone(UTC)
            changed_days.append(edit.day)
    row.edited_at = now
    await session.flush()
    await _changed(user_id, session, *changed_days)
    return await transaction_detail(user_id, row.id, session)


async def _apply_rule(
    user_id: uuid.UUID, merchant: str, category: str, session: AsyncSession, *, now: datetime
) -> None:
    rule = await session.scalar(
        select(CategoryRule).where(
            CategoryRule.user_id == user_id, CategoryRule.merchant == merchant
        )
    )
    if rule is None:
        session.add(CategoryRule(user_id=user_id, merchant=merchant, category=category))
    else:
        rule.category = category
    first = await session.scalar(
        select(func.min(Transaction.occurred_at))
        .where(Transaction.user_id == user_id, Transaction.merchant == merchant)
        .execution_options(**{INCLUDE_EXCLUDED: True})
    )
    await session.execute(
        update(Transaction)
        .where(Transaction.user_id == user_id, Transaction.merchant == merchant)
        .values(category=category, category_confidence=1.0, edited_at=now)
        .execution_options(synchronize_session="fetch")
    )
    if first is not None:
        await _changed(user_id, session, _ist_day(first))


async def delete_transaction(
    user_id: uuid.UUID, transaction_id: uuid.UUID, session: AsyncSession
) -> None:
    row = await _get(user_id, transaction_id, session)
    if row.origin != TransactionOrigin.MANUAL.value:
        raise NotAllowed("Imported transactions can be excluded, not deleted.")
    day = _ist_day(row.occurred_at)
    await session.delete(row)
    await session.flush()
    await _changed(user_id, session, day)
