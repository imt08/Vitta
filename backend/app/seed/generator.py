"""Deterministic sample data in the *processed* shape: what a pipeline would store after
reading a person's bank statements, card statements, SMS and UPI notifications.

Each transaction carries the fields those sources really give (channel, counterparty,
reference, the account it hit) plus the raw source texts it was merged from (formats.py).
Credit cards run in proper cycles: purchases, a statement, then a bill payment from savings
(in full, or just the minimum, which leaves a balance that attracts interest next cycle).
Card bill payments appear on both sides, so they must never be counted as spending.
"""

import bisect
import calendar
import hashlib
import random
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from app.domain.clock import IST, today_ist
from app.domain.enums import AccountKind, BillFrequency, SourceKind, TransactionChannel
from app.seed.catalog import MerchantEntry, load_merchant_catalog
from app.seed.formats import (
    CARD_ISSUERS,
    ISSUER_NAMES,
    TxContext,
    bank_statement_line,
    card_statement_line,
    sources_for,
)
from app.seed.profiles import OLDEST_MONTH, PROFILES, AccountSpec, ProfileDefinition

CARD_PAYMENT_CATEGORY = "credit_card_payment"
CARD_CHARGES_CATEGORY = "card_interest_fees"
MONTHLY_FINANCE_CHARGE = 0.0375  # about 45% a year, typical for Indian cards
GST_ON_CHARGES = 0.18
MINIMUM_DUE_SHARE = 0.05
MINIMUM_DUE_FLOOR_PAISE = 20_000
DAYS_TO_PAY = 20
BALANCE_FLOOR_PAISE = 500_000  # ₹5,000: no sample account ever dips below this


@dataclass(frozen=True)
class GeneratedAccount:
    id: uuid.UUID
    name: str
    kind: AccountKind
    current_balance_paise: int
    institution: str
    account_mask: str
    credit_limit_paise: int | None = None
    statement_day: int | None = None


@dataclass(frozen=True)
class GeneratedSource:
    kind: SourceKind
    sender: str | None
    raw_text: str
    received_at: datetime


@dataclass(frozen=True)
class GeneratedTransaction:
    id: uuid.UUID
    account_id: uuid.UUID
    amount_paise: int
    occurred_at: datetime
    description_raw: str
    description_clean: str
    category: str
    merchant: str
    is_recurring: bool
    channel: TransactionChannel
    counterparty: str | None
    reference: str
    sources: tuple[GeneratedSource, ...]
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GeneratedBill:
    id: uuid.UUID
    account_id: uuid.UUID | None
    name: str
    amount_paise: int
    frequency: BillFrequency
    next_expected_at: datetime


@dataclass(frozen=True)
class GeneratedCardStatement:
    id: uuid.UUID
    account_id: uuid.UUID
    period_start: date
    period_end: date
    total_due_paise: int
    minimum_due_paise: int
    due_date: date


@dataclass(frozen=True)
class GeneratedGoal:
    id: uuid.UUID
    description: str
    target_amount_paise: int
    target_date: date
    progress_amount_paise: int  # what they said they had when they set it
    set_at: datetime


@dataclass(frozen=True)
class GeneratedSeed:
    profile_code: str
    profile_name: str
    accounts: tuple[GeneratedAccount, ...]
    transactions: tuple[GeneratedTransaction, ...]
    bills: tuple[GeneratedBill, ...]
    card_statements: tuple[GeneratedCardStatement, ...] = ()
    goals: tuple[GeneratedGoal, ...] = ()


@dataclass
class _Draft:
    """A transaction before its references and source texts are rendered."""

    key: str
    account_key: str
    amount_paise: int
    occurred_at: datetime
    category: str
    is_recurring: bool
    merchant: MerchantEntry | None = None
    channel: TransactionChannel = TransactionChannel.UPI
    note: str | None = None
    paid_card: tuple[str, str] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


def _add_months(value: date, months: int) -> date:
    month_index = value.year * 12 + value.month - 1 + months
    year, zero_based_month = divmod(month_index, 12)
    return date(year, zero_based_month + 1, 1)


def _date_in_month(month: date, day_of_month: int) -> date:
    final_day = calendar.monthrange(month.year, month.month)[1]
    return date(month.year, month.month, min(day_of_month, final_day))


def _at_random_time(value: date, rng: random.Random) -> datetime:
    """A daytime moment in India (08:00-22:59), stored in UTC on the same calendar date."""
    local = datetime(value.year, value.month, value.day, rng.randint(8, 22), rng.randint(0, 59))
    return local.replace(tzinfo=IST).astimezone(UTC)


def _morning(value: date) -> datetime:
    return datetime.combine(value, time(9, 0), tzinfo=IST).astimezone(UTC)


def _stable_random(seed: str, profile_code: str, as_of: date) -> random.Random:
    digest = hashlib.sha256(f"{seed}:{profile_code}:{as_of.isoformat()}".encode()).digest()
    return random.Random(int.from_bytes(digest[:8]))


def _allocate_amounts(total: int, count: int, rng: random.Random) -> list[int]:
    weights = [rng.uniform(0.55, 1.45) for _ in range(count)]
    allocated = [max(1, round(total * weight / sum(weights))) for weight in weights]
    allocated[-1] += total - sum(allocated)
    return allocated


def _pick_dates(
    month: date, as_of: date, count: int, weekend_multiplier: float, rng: random.Random
) -> list[date]:
    month_days = calendar.monthrange(month.year, month.month)[1]
    upper_day = as_of.day if (month.year, month.month) == (as_of.year, as_of.month) else month_days
    candidates = [date(month.year, month.month, day) for day in range(1, upper_day + 1)]
    weights = [weekend_multiplier if candidate.weekday() >= 5 else 1.0 for candidate in candidates]
    return rng.choices(candidates, weights=weights, k=count)


def _next_bill_date(as_of: date, day_of_month: int, frequency: BillFrequency) -> date:
    interval_months = {
        BillFrequency.WEEKLY: 0,
        BillFrequency.MONTHLY: 1,
        BillFrequency.QUARTERLY: 3,
        BillFrequency.YEARLY: 12,
    }[frequency]
    if frequency == BillFrequency.WEEKLY:
        days_ahead = 7 - as_of.weekday()
        return date.fromordinal(as_of.toordinal() + (days_ahead or 7))
    current_month = date(as_of.year, as_of.month, 1)
    candidate = _date_in_month(current_month, day_of_month)
    if candidate <= as_of:
        candidate = _date_in_month(_add_months(current_month, interval_months), day_of_month)
    return candidate


def _reference(channel: TransactionChannel, when: datetime, rng: random.Random) -> str:
    digits = "".join(str(rng.randint(0, 9)) for _ in range(11))
    if channel == TransactionChannel.NEFT:
        local = when.astimezone(IST)
        return f"CITIN{local.strftime('%y')}{local.timetuple().tm_yday:03d}{digits[:7]}"
    if channel == TransactionChannel.NACH:
        return f"{rng.randint(1, 9)}{digits[:9]}"
    return f"{rng.randint(5, 6)}{digits}"  # 12-digit UPI / IMPS / card refs


def _active(spec_from: int, spec_until: int, months_ago: int) -> bool:
    return spec_until <= months_ago <= spec_from


def _card_open_date(spec: AccountSpec, months: list[date]) -> date | None:
    if spec.opened_months_ago is None:
        return None
    return months[OLDEST_MONTH - spec.opened_months_ago]


def generate_seed(
    user_id: uuid.UUID,
    profile_code: str,
    *,
    seed: str | None = None,
    as_of: date | None = None,
) -> GeneratedSeed:
    """Generate deterministic financial rows without touching the database."""
    normalized_code = profile_code.upper()
    try:
        profile: ProfileDefinition = PROFILES[normalized_code]
    except KeyError as exc:
        raise ValueError(f"unknown profile code: {profile_code}") from exc

    as_of = as_of or today_ist()
    effective_seed = seed or str(user_id)
    rng = _stable_random(effective_seed, normalized_code, as_of)
    catalog = load_merchant_catalog()
    specs = {spec.key: spec for spec in profile.accounts}
    account_ids = {key: uuid.uuid5(user_id, f"account:{profile.code}:{key}") for key in specs}
    first_month = _add_months(date(as_of.year, as_of.month, 1), -OLDEST_MONTH)
    months = [_add_months(first_month, offset) for offset in range(OLDEST_MONTH + 1)]

    def is_card(account_key: str) -> bool:
        return specs[account_key].kind == AccountKind.CREDIT_CARD

    def usable(account_key: str, on: date) -> bool:
        opened = _card_open_date(specs[account_key], months)
        return on <= as_of and (opened is None or on >= opened)

    def channel_for(
        account_key: str, merchant: MerchantEntry, recurring: bool
    ) -> TransactionChannel:
        if is_card(account_key):
            return TransactionChannel.STANDING_INSTRUCTION if recurring else TransactionChannel.CARD
        return TransactionChannel(merchant.bank_channel)

    drafts: list[_Draft] = []

    for month_index, month in enumerate(months):
        months_ago = OLDEST_MONTH - month_index
        for index, recurring in enumerate(profile.recurring):
            if not _active(
                recurring.active_from_months_ago, recurring.active_until_months_ago, months_ago
            ):
                continue
            occurred_on = _date_in_month(month, recurring.day_of_month)
            if not usable(recurring.account_key, occurred_on):
                continue
            merchant = catalog[recurring.merchant_key]
            drafts.append(
                _Draft(
                    key=f"recurring:{month.isoformat()}:{index}",
                    account_key=recurring.account_key,
                    amount_paise=recurring.amount_paise,
                    occurred_at=_at_random_time(occurred_on, rng),
                    category=merchant.category,
                    is_recurring=True,
                    merchant=merchant,
                    channel=channel_for(recurring.account_key, merchant, True),
                    metadata=dict(recurring.metadata),
                )
            )

        for index, variable in enumerate(profile.variable_spend):
            if not _active(
                variable.active_from_months_ago, variable.active_until_months_ago, months_ago
            ):
                continue
            month_days = calendar.monthrange(month.year, month.month)[1]
            current = (month.year, month.month) == (as_of.year, as_of.month)
            elapsed = as_of.day / month_days if current else 1.0
            growth = (1 + variable.growth_per_month) ** (
                variable.active_from_months_ago - months_ago
            )
            count = max(1, round(variable.transactions_per_month * elapsed))
            variation = rng.uniform(0.55, 1.75) if variable.is_credit else rng.uniform(0.85, 1.15)
            target = max(1, round(variable.monthly_target_paise * elapsed * variation * growth))
            amounts = _allocate_amounts(target, count, rng)
            dates = _pick_dates(month, as_of, count, variable.weekend_multiplier, rng)
            for tx_index, (amount, occurred_on) in enumerate(zip(amounts, dates, strict=True)):
                if not usable(variable.account_key, occurred_on):
                    continue
                merchant = catalog[rng.choice(variable.merchant_keys)]
                drafts.append(
                    _Draft(
                        key=f"variable:{month_index}:{index}:{tx_index}",
                        account_key=variable.account_key,
                        amount_paise=amount if variable.is_credit else -amount,
                        occurred_at=_at_random_time(occurred_on, rng),
                        category=variable.category,
                        is_recurring=False,
                        merchant=merchant,
                        channel=channel_for(variable.account_key, merchant, False),
                    )
                )

    for index, one_off in enumerate(profile.one_offs):
        month = _add_months(date(as_of.year, as_of.month, 1), -one_off.months_ago)
        occurred_on = _date_in_month(month, one_off.day_of_month)
        if not usable(one_off.account_key, occurred_on):
            continue
        merchant = catalog[one_off.merchant_key]
        drafts.append(
            _Draft(
                key=f"one-off:{index}",
                account_key=one_off.account_key,
                amount_paise=one_off.amount_paise,
                occurred_at=_at_random_time(occurred_on, rng),
                category=merchant.category,
                is_recurring=False,
                merchant=merchant,
                channel=channel_for(one_off.account_key, merchant, False),
            )
        )

    statements, statement_dates = _run_card_cycles(
        user_id, profile, specs, account_ids, months, as_of, drafts, rng
    )

    balances = {key: spec.balance_paise for key, spec in specs.items()}
    for draft in drafts:
        if is_card(draft.account_key):
            balances[draft.account_key] -= draft.amount_paise  # spending raises what's owed
    # A bank balance is the result of its history. The profile's balance is today's figure,
    # but if the person's money flows would ever take the account below a small floor in the
    # past, start it higher by just enough, so every month-end balance is one a real account
    # could have had. Net worth history is worked back from these, so this keeps it honest.
    for key, spec in specs.items():
        if spec.kind == AccountKind.CREDIT_CARD:
            continue
        flows = sorted((d for d in drafts if d.account_key == key), key=lambda d: d.occurred_at)
        running = balances[key] - sum(d.amount_paise for d in flows)  # the opening balance
        lowest = running
        for draft in flows:
            running += draft.amount_paise
            lowest = min(lowest, running)
        if lowest < BALANCE_FLOOR_PAISE:
            balances[key] += BALANCE_FLOOR_PAISE - lowest
    accounts = tuple(
        GeneratedAccount(
            id=account_ids[key],
            name=spec.name,
            kind=spec.kind,
            current_balance_paise=max(0, balances[key]),
            institution=spec.institution,
            account_mask=spec.mask,
            credit_limit_paise=spec.credit_limit_paise,
            statement_day=spec.statement_day,
        )
        for key, spec in specs.items()
    )

    # Bank statements are uploaded once a month, so the current month is only known from SMS
    # and app notifications so far. Card purchases are on a statement once a cycle closes.
    bank_statement_through = date(as_of.year, as_of.month, 1) - timedelta(days=1)
    transactions = []
    for draft in sorted(drafts, key=lambda d: d.occurred_at):
        transactions.append(
            _render(
                user_id,
                effective_seed,
                draft,
                specs[draft.account_key],
                account_ids[draft.account_key],
                statement_dates.get(draft.account_key, []),
                bank_statement_through,
                rng,
            )
        )

    bills = tuple(
        GeneratedBill(
            id=uuid.uuid5(user_id, f"bill:{profile.code}:{index}:{spec.name}"),
            account_id=account_ids[spec.account_key] if spec.account_key else None,
            name=spec.name,
            amount_paise=spec.amount_paise,
            frequency=spec.frequency,
            next_expected_at=datetime.combine(
                _next_bill_date(as_of, spec.day_of_month, spec.frequency),
                datetime.min.time(),
                tzinfo=UTC,
            ),
        )
        for index, spec in enumerate(profile.bills)
    )

    return GeneratedSeed(
        profile_code=profile.code,
        profile_name=profile.name,
        accounts=accounts,
        transactions=tuple(transactions),
        bills=bills,
        card_statements=tuple(statements),
        goals=tuple(
            GeneratedGoal(
                id=uuid.uuid5(user_id, f"goal:{profile.code}:{index}"),
                description=spec.description,
                target_amount_paise=spec.target_paise,
                target_date=_add_months(date(as_of.year, as_of.month, 1), spec.target_months_ahead)
                - timedelta(days=1),
                progress_amount_paise=spec.already_saved_paise,
                set_at=_morning(
                    _add_months(date(as_of.year, as_of.month, 1), -spec.set_months_ago)
                ),
            )
            for index, spec in enumerate(profile.goals)
        ),
    )


def _run_card_cycles(
    user_id: uuid.UUID,
    profile: ProfileDefinition,
    specs: dict[str, AccountSpec],
    account_ids: dict[str, uuid.UUID],
    months: list[date],
    as_of: date,
    drafts: list[_Draft],
    rng: random.Random,
) -> tuple[list[GeneratedCardStatement], dict[str, list[date]]]:
    """Close each card's cycles in order: statement, interest on any carried balance, and the
    bill payment from savings (which lands in the next cycle as a credit)."""
    statements: list[GeneratedCardStatement] = []
    statement_dates: dict[str, list[date]] = {}
    for key, spec in specs.items():
        if spec.kind != AccountKind.CREDIT_CARD or spec.statement_day is None:
            continue
        opened = _card_open_date(spec, months) or months[0]
        cycle_start = opened
        previous_total = spec.balance_paise
        dates: list[date] = []
        for month in months:
            closing = _date_in_month(month, spec.statement_day)
            if closing < opened + timedelta(days=7) or closing > as_of:
                continue
            on_card = [
                d
                for d in drafts
                if d.account_key == key
                and cycle_start <= d.occurred_at.astimezone(IST).date() <= closing
            ]
            spent = -sum(d.amount_paise for d in on_card if d.amount_paise < 0)
            paid = sum(d.amount_paise for d in on_card if d.amount_paise > 0)
            carried = max(0, previous_total - paid)

            charges = 0
            if carried > 0:
                interest = round(carried * MONTHLY_FINANCE_CHARGE)
                gst = round(interest * GST_ON_CHARGES)
                charges = interest + gst
                for suffix, amount, note in (
                    ("interest", interest, "FINANCE CHARGES"),
                    ("gst", gst, "IGST @18% ON FINANCE CHARGES"),
                ):
                    drafts.append(
                        _Draft(
                            key=f"card:{key}:{closing.isoformat()}:{suffix}",
                            account_key=key,
                            amount_paise=-amount,
                            occurred_at=_morning(closing),
                            category=CARD_CHARGES_CATEGORY,
                            is_recurring=False,
                            channel=TransactionChannel.CARD_CHARGES,
                            note=note,
                        )
                    )

            total = carried + spent + charges
            minimum = min(
                total,
                max(
                    round((total - charges) * MINIMUM_DUE_SHARE) + charges, MINIMUM_DUE_FLOOR_PAISE
                ),
            )
            due = closing + timedelta(days=DAYS_TO_PAY)
            if total == 0:  # banks don't issue a statement for a cycle with nothing in it
                cycle_start = closing + timedelta(days=1)
                continue
            statements.append(
                GeneratedCardStatement(
                    id=uuid.uuid5(user_id, f"statement:{profile.code}:{key}:{closing.isoformat()}"),
                    account_id=account_ids[key],
                    period_start=cycle_start,
                    period_end=closing,
                    total_due_paise=total,
                    minimum_due_paise=minimum,
                    due_date=due,
                )
            )
            dates.append(closing)

            if spec.pays == "full":
                payment = total
            elif spec.pays == "minimum":
                payment = minimum
            else:  # a fixed amount each month, never less than the minimum or more than owed
                payment = min(total, max(minimum, spec.fixed_payment_paise or 0))
            pay_on = due - timedelta(days=2 if spec.pays == "full" else 1)
            if payment > 0 and pay_on <= as_of and spec.paid_from:
                when = _at_random_time(pay_on, rng)
                paid_card = (spec.institution, spec.mask)
                drafts.append(
                    _Draft(
                        key=f"card:{key}:{closing.isoformat()}:payment-out",
                        account_key=spec.paid_from,
                        amount_paise=-payment,
                        occurred_at=when,
                        category=CARD_PAYMENT_CATEGORY,
                        is_recurring=True,
                        channel=TransactionChannel.INTERNAL,
                        paid_card=paid_card,
                    )
                )
                drafts.append(
                    _Draft(
                        key=f"card:{key}:{closing.isoformat()}:payment-in",
                        account_key=key,
                        amount_paise=payment,
                        occurred_at=when + timedelta(minutes=rng.randint(1, 40)),
                        category=CARD_PAYMENT_CATEGORY,
                        is_recurring=True,
                        channel=TransactionChannel.INTERNAL,
                        paid_card=paid_card,
                    )
                )
            previous_total = total
            cycle_start = closing + timedelta(days=1)
        statement_dates[key] = dates
    return statements, statement_dates


def _render(
    user_id: uuid.UUID,
    seed: str,
    draft: _Draft,
    spec: AccountSpec,
    account_id: uuid.UUID,
    card_statement_dates: list[date],
    bank_statement_through: date,
    rng: random.Random,
) -> GeneratedTransaction:
    card = spec.kind == AccountKind.CREDIT_CARD
    reference = _reference(draft.channel, draft.occurred_at, rng)
    context = TxContext(
        institution=spec.institution,
        account_mask=spec.mask,
        amount_paise=abs(draft.amount_paise),
        is_credit=draft.amount_paise > 0,
        occurred_at=draft.occurred_at,
        channel=draft.channel,
        merchant=draft.merchant,
        reference=reference,
        note=draft.note,
        paid_card=draft.paid_card,
        upi_app=spec.upi_app,
    )
    occurred_on = draft.occurred_at.astimezone(IST).date()
    if card:
        position = bisect.bisect_left(card_statement_dates, occurred_on)
        statement_date = (
            card_statement_dates[position] if position < len(card_statement_dates) else None
        )
        on_statement = statement_date is not None
        statement_received = _morning(statement_date) if statement_date else None
    else:
        on_statement = occurred_on <= bank_statement_through
        statement_received = (
            _morning(date(occurred_on.year, occurred_on.month, 1) + timedelta(days=32))
            if on_statement
            else None
        )

    rendered = sources_for(context, on_statement=on_statement, is_card=card)
    sources = []
    for item in rendered:
        if item.kind in (SourceKind.BANK_STATEMENT, SourceKind.CARD_STATEMENT):
            received = statement_received or draft.occurred_at
        elif item.kind == SourceKind.SMS:
            received = draft.occurred_at + timedelta(seconds=rng.randint(4, 90))
        else:
            received = draft.occurred_at
        sources.append(GeneratedSource(item.kind, item.sender, item.text, received))

    description = card_statement_line(context) if card else bank_statement_line(context)
    merchant = draft.merchant
    if draft.channel == TransactionChannel.INTERNAL and draft.paid_card:
        issuer, mask = draft.paid_card
        clean = f"{ISSUER_NAMES[issuer]} credit card bill"
        counterparty: str | None = (
            "Payment received" if card else f"{CARD_ISSUERS[issuer]} card XX{mask}"
        )
    elif draft.channel == TransactionChannel.CARD_CHARGES:
        clean = "Card interest and GST" if draft.note and "GST" in draft.note else "Card interest"
        counterparty = None
    else:
        assert merchant is not None
        clean = merchant.merchant
        if card:
            counterparty = merchant.card_descriptor or merchant.display_name
        elif draft.channel == TransactionChannel.UPI:
            counterparty = merchant.vpa
        else:
            counterparty = merchant.payee or merchant.display_name
    return GeneratedTransaction(
        id=uuid.uuid5(user_id, f"tx:{seed}:{draft.key}"),
        account_id=account_id,
        amount_paise=draft.amount_paise,
        occurred_at=draft.occurred_at,
        description_raw=description,
        description_clean=clean,
        category=draft.category,
        merchant=clean.lower(),
        is_recurring=draft.is_recurring,
        channel=draft.channel,
        counterparty=counterparty,
        reference=reference,
        sources=tuple(sources),
        metadata=dict(draft.metadata),
    )
