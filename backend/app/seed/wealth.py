"""The whole-picture part of a sample person: household, holdings, loans, policies, facts.

Kept apart from generator.py (transactions and cards) because it's a different kind of data:
balances and documents valued at a date, not a stream of payments. Values are deterministic
for a given seed, person and as-of date.
"""

import calendar
import hashlib
import math
import random
import uuid
from dataclasses import dataclass
from datetime import date

from app.seed.profiles import OLDEST_MONTH, HoldingSpec, LoanSpec, ProfileDefinition


@dataclass(frozen=True)
class GeneratedMember:
    id: uuid.UUID
    name: str
    relation: str
    birth_year: int
    is_dependent: bool
    earns: bool
    is_self: bool


@dataclass(frozen=True)
class GeneratedHoldingValue:
    as_of: date
    value_paise: int
    invested_paise: int


@dataclass(frozen=True)
class GeneratedHolding:
    id: uuid.UUID
    asset_class: str
    name: str
    identifier: str | None
    source: str
    goal_index: int | None
    opened_on: date
    values: tuple[GeneratedHoldingValue, ...]


@dataclass(frozen=True)
class GeneratedLoan:
    id: uuid.UUID
    kind: str
    lender: str
    principal_paise: int
    interest_rate_bps: int
    tenure_months: int
    emi_paise: int
    start_date: date
    outstanding_paise: int
    as_of: date
    source: str


@dataclass(frozen=True)
class GeneratedPolicy:
    id: uuid.UUID
    kind: str
    insurer: str
    cover_paise: int
    premium_paise: int | None
    premium_frequency: str | None
    start_date: date
    renewal_date: date | None
    maturity_date: date | None
    insured_member_ids: tuple[str, ...]
    employer_provided: bool
    nominee_set: bool | None
    as_of: date
    source: str


@dataclass(frozen=True)
class GeneratedWealth:
    household_id: uuid.UUID | None
    household_name: str | None
    members: tuple[GeneratedMember, ...]
    holdings: tuple[GeneratedHolding, ...]
    loans: tuple[GeneratedLoan, ...]
    policies: tuple[GeneratedPolicy, ...]
    facts: tuple[tuple[str, object], ...]


def _month_end(month: date) -> date:
    return date(month.year, month.month, calendar.monthrange(month.year, month.month)[1])


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def _add_years(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 Feb
        return day.replace(year=day.year + years, day=28)


def emi(principal: int, annual_rate: float, months: int) -> int:
    if annual_rate == 0:
        return math.ceil(principal / months)
    r = annual_rate / 12
    return round(principal * r * (1 + r) ** months / ((1 + r) ** months - 1))


def outstanding(principal: int, annual_rate: float, months: int, paid: int) -> int:
    """What's still owed after `paid` EMIs, from the amortisation schedule."""
    if paid >= months:
        return 0
    if annual_rate == 0:
        return principal - math.ceil(principal / months) * paid
    r = annual_rate / 12
    payment = emi(principal, annual_rate, months)
    return max(0, round(principal * (1 + r) ** paid - payment * ((1 + r) ** paid - 1) / r))


def _values(
    spec: HoldingSpec, months: list[date], as_of: date, rng: random.Random
) -> tuple[GeneratedHoldingValue, ...]:
    value = float(spec.start_value_paise)
    # Cost isn't on every statement; for the opening balance assume about a year's growth.
    invested = float(spec.start_value_paise / (1 + spec.annual_return))
    values = []
    for index, month in enumerate(months):
        months_ago = OLDEST_MONTH - index
        # Markets move, but a sample year shouldn't be a freak one: cap any month at ±6%.
        shock = max(-0.06, min(0.06, rng.gauss(0, spec.monthly_volatility)))
        monthly = spec.annual_return / 12 + shock
        value *= 1 + monthly
        if months_ago <= spec.contributes_from_months_ago and spec.monthly_contribution_paise:
            value += spec.monthly_contribution_paise
            invested += spec.monthly_contribution_paise
        as_of_day = as_of if index == len(months) - 1 else _month_end(month)
        if value > 0:
            values.append(GeneratedHoldingValue(as_of_day, round(value), round(invested)))
    return tuple(values)


def _loan(user_id: uuid.UUID, code: str, index: int, spec: LoanSpec, as_of: date) -> GeneratedLoan:
    start = _add_months(as_of.replace(day=1), -spec.started_months_ago)
    return GeneratedLoan(
        id=uuid.uuid5(user_id, f"loan:{code}:{index}"),
        kind=spec.kind,
        lender=spec.lender,
        principal_paise=spec.principal_paise,
        interest_rate_bps=round(spec.annual_rate * 10_000),
        tenure_months=spec.tenure_months,
        emi_paise=emi(spec.principal_paise, spec.annual_rate, spec.tenure_months),
        start_date=start,
        outstanding_paise=outstanding(
            spec.principal_paise, spec.annual_rate, spec.tenure_months, spec.started_months_ago
        ),
        as_of=as_of,
        source=spec.source,
    )


def generate_wealth(
    user_id: uuid.UUID, profile: ProfileDefinition, *, seed: str, as_of: date
) -> GeneratedWealth:
    digest = hashlib.sha256(f"{seed}:{profile.code}:wealth:{as_of.isoformat()}".encode()).digest()
    rng = random.Random(int.from_bytes(digest[:8]))
    first = _add_months(as_of.replace(day=1), -OLDEST_MONTH)
    months = [_add_months(first, offset) for offset in range(OLDEST_MONTH + 1)]

    members = tuple(
        GeneratedMember(
            id=uuid.uuid5(user_id, f"member:{profile.code}:{index}"),
            name=spec.name,
            relation=spec.relation,
            birth_year=spec.birth_year,
            is_dependent=spec.is_dependent,
            earns=spec.earns,
            is_self=spec.relation == "self",
        )
        for index, spec in enumerate(profile.members)
    )
    member_ids = {member.name: str(member.id) for member in members}

    holdings = tuple(
        GeneratedHolding(
            id=uuid.uuid5(user_id, f"holding:{profile.code}:{index}"),
            asset_class=spec.asset_class,
            name=spec.name,
            identifier=spec.identifier,
            source=spec.source,
            goal_index=spec.goal_index,
            opened_on=months[OLDEST_MONTH - min(spec.contributes_from_months_ago, OLDEST_MONTH)],
            values=_values(spec, months, as_of, rng),
        )
        for index, spec in enumerate(profile.holdings)
    )

    policies = []
    for index, spec in enumerate(profile.policies):
        # Spread start months across the year, so renewals don't all fall on one day.
        start = _add_months(
            _add_years(as_of, -spec.started_years_ago).replace(day=1), -((index * 5 + 2) % 12)
        )
        renewal = None
        if spec.premium_frequency and spec.premium_frequency != "single":
            renewal = start
            while renewal <= as_of:
                renewal = _add_years(renewal, 1)
        policies.append(
            GeneratedPolicy(
                id=uuid.uuid5(user_id, f"policy:{profile.code}:{index}"),
                kind=spec.kind,
                insurer=spec.insurer,
                cover_paise=spec.cover_paise,
                premium_paise=spec.premium_paise,
                premium_frequency=spec.premium_frequency,
                start_date=start,
                renewal_date=renewal,
                maturity_date=_add_years(start, spec.term_years) if spec.term_years else None,
                insured_member_ids=tuple(member_ids[name] for name in spec.insured),
                employer_provided=spec.employer_provided,
                nominee_set=spec.nominee_set,
                as_of=as_of,
                source=spec.source,
            )
        )

    self_name = next((m.name for m in members if m.is_self), None)
    return GeneratedWealth(
        household_id=uuid.uuid5(user_id, f"household:{profile.code}") if members else None,
        household_name=f"{self_name}'s household" if self_name else None,
        members=members,
        holdings=holdings,
        loans=tuple(
            _loan(user_id, profile.code, index, spec, as_of)
            for index, spec in enumerate(profile.loans)
        ),
        policies=tuple(policies),
        facts=profile.facts,
    )
