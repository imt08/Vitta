import calendar
import hashlib
import random
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from app.domain.clock import today_ist
from app.domain.enums import AccountKind, BillFrequency
from app.seed.catalog import load_merchant_catalog
from app.seed.profiles import PROFILES, ProfileDefinition


@dataclass(frozen=True)
class GeneratedAccount:
    id: uuid.UUID
    name: str
    kind: AccountKind
    current_balance_paise: int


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
class GeneratedSeed:
    profile_code: str
    profile_name: str
    accounts: tuple[GeneratedAccount, ...]
    transactions: tuple[GeneratedTransaction, ...]
    bills: tuple[GeneratedBill, ...]


def _add_months(value: date, months: int) -> date:
    month_index = value.year * 12 + value.month - 1 + months
    year, zero_based_month = divmod(month_index, 12)
    return date(year, zero_based_month + 1, 1)


def _date_in_month(month: date, day_of_month: int) -> date:
    final_day = calendar.monthrange(month.year, month.month)[1]
    return date(month.year, month.month, min(day_of_month, final_day))


def _at_random_time(value: date, rng: random.Random) -> datetime:
    return datetime(
        value.year,
        value.month,
        value.day,
        rng.randint(6, 21),
        rng.randint(0, 59),
        tzinfo=UTC,
    )


def _stable_random(seed: str, profile_code: str, as_of: date) -> random.Random:
    digest = hashlib.sha256(f"{seed}:{profile_code}:{as_of.isoformat()}".encode()).digest()
    return random.Random(int.from_bytes(digest[:8]))


def _allocate_amounts(total: int, count: int, rng: random.Random) -> list[int]:
    weights = [rng.uniform(0.55, 1.45) for _ in range(count)]
    allocated = [max(1, round(total * weight / sum(weights))) for weight in weights]
    allocated[-1] += total - sum(allocated)
    return allocated


def _pick_dates(
    month: date,
    as_of: date,
    count: int,
    weekend_multiplier: float,
    rng: random.Random,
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

    effective_as_of = as_of or today_ist()
    effective_seed = seed or str(user_id)
    rng = _stable_random(effective_seed, normalized_code, effective_as_of)
    catalog = load_merchant_catalog()

    account_ids = {
        spec.key: uuid.uuid5(user_id, f"account:{profile.code}:{spec.key}")
        for spec in profile.accounts
    }
    accounts = tuple(
        GeneratedAccount(
            id=account_ids[spec.key],
            name=spec.name,
            kind=spec.kind,
            current_balance_paise=spec.balance_paise,
        )
        for spec in profile.accounts
    )

    transaction_rows: list[GeneratedTransaction] = []
    first_month = _add_months(date(effective_as_of.year, effective_as_of.month, 1), -5)
    months = [_add_months(first_month, offset) for offset in range(6)]

    for month_index, month in enumerate(months):
        for recurring_index, recurring_spec in enumerate(profile.recurring):
            occurred_on = _date_in_month(month, recurring_spec.day_of_month)
            if occurred_on > effective_as_of:
                continue
            merchant = catalog[recurring_spec.merchant_key]
            transaction_rows.append(
                GeneratedTransaction(
                    id=uuid.uuid5(
                        user_id,
                        f"tx:{effective_seed}:recurring:{month.isoformat()}:{recurring_index}",
                    ),
                    account_id=account_ids[recurring_spec.account_key],
                    amount_paise=recurring_spec.amount_paise,
                    occurred_at=_at_random_time(occurred_on, rng),
                    description_raw=rng.choice(merchant.descriptions),
                    description_clean=merchant.merchant,
                    category=merchant.category,
                    merchant=merchant.merchant.lower(),
                    is_recurring=True,
                    metadata=dict(recurring_spec.metadata),
                )
            )

        for variable_index, variable_spec in enumerate(profile.variable_spend):
            month_days = calendar.monthrange(month.year, month.month)[1]
            elapsed_fraction = (
                effective_as_of.day / month_days
                if (month.year, month.month) == (effective_as_of.year, effective_as_of.month)
                else 1.0
            )
            count = max(1, round(variable_spec.transactions_per_month * elapsed_fraction))
            variation = (
                rng.uniform(0.55, 1.75) if variable_spec.is_credit else rng.uniform(0.85, 1.15)
            )
            target = max(
                1, round(variable_spec.monthly_target_paise * elapsed_fraction * variation)
            )
            amounts = _allocate_amounts(target, count, rng)
            dates = _pick_dates(
                month, effective_as_of, count, variable_spec.weekend_multiplier, rng
            )

            for transaction_index, (amount, occurred_on) in enumerate(
                zip(amounts, dates, strict=True)
            ):
                merchant = catalog[rng.choice(variable_spec.merchant_keys)]
                transaction_rows.append(
                    GeneratedTransaction(
                        id=uuid.uuid5(
                            user_id,
                            "tx:"
                            f"{effective_seed}:variable:{month_index}:{variable_index}:"
                            f"{transaction_index}",
                        ),
                        account_id=account_ids[variable_spec.account_key],
                        amount_paise=amount if variable_spec.is_credit else -amount,
                        occurred_at=_at_random_time(occurred_on, rng),
                        description_raw=rng.choice(merchant.descriptions),
                        description_clean=merchant.merchant,
                        category=variable_spec.category,
                        merchant=merchant.merchant.lower(),
                        is_recurring=False,
                    )
                )

    for one_off_index, one_off_spec in enumerate(profile.one_offs):
        month = _add_months(
            date(effective_as_of.year, effective_as_of.month, 1), -one_off_spec.months_ago
        )
        occurred_on = _date_in_month(month, one_off_spec.day_of_month)
        merchant = catalog[one_off_spec.merchant_key]
        transaction_rows.append(
            GeneratedTransaction(
                id=uuid.uuid5(user_id, f"tx:{effective_seed}:one-off:{one_off_index}"),
                account_id=account_ids[one_off_spec.account_key],
                amount_paise=one_off_spec.amount_paise,
                occurred_at=_at_random_time(occurred_on, rng),
                description_raw=rng.choice(merchant.descriptions),
                description_clean=merchant.merchant,
                category=merchant.category,
                merchant=merchant.merchant.lower(),
                is_recurring=False,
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
                _next_bill_date(effective_as_of, spec.day_of_month, spec.frequency),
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
        transactions=tuple(sorted(transaction_rows, key=lambda row: row.occurred_at)),
        bills=bills,
    )
