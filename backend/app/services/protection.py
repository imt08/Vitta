"""Protection: life cover against need, health cover person by person, and what each policy costs.

All computed in code from the policies and the household. The guides are stated, not hidden:
- Life: about ten years of income plus loans still owed, when anyone depends on the income.
  With no dependents, term cover isn't needed yet (loans aside).
- Health: cover of one's own (not only the employer's, which ends with the job) for every
  person, and a separate policy for parents, whose cover costs more and can't be joined late.
- Cost: premium per lakh of cover. Insurance mixed with investment (endowment, money-back,
  ULIP) costs many times what term cover does for the same protection.
Categories only, never a named product or insurer to buy from. A policy is never "stop it":
surrender values and lock-ins need checking first, so the advice is to look before acting.
"""

import uuid
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import HouseholdMember, InsurancePolicy, User
from app.domain.money import format_inr_whole as inr
from app.metrics.assessments import LIFE_COVER_YEARS, assess_protection
from app.metrics.profile import MIXED_POLICIES, financial_profile

RENEWAL_WINDOW_DAYS = 90
HEALTH_GUIDE_PAISE = 50_000_000  # ₹5 lakh of one's own cover per person, as a floor
SENIOR_AGE = 60
PER_LAKH = 10_000_000  # paise in ₹1 lakh
LOAN_COVER_MIN_PAISE = 50_000_000  # loans from ₹5 lakh (home, car) are worth covering

POLICY_LABELS = {
    "term_life": "Term life",
    "health": "Health",
    "personal_accident": "Personal accident",
    "critical_illness": "Critical illness",
    "motor": "Motor",
    "home": "Home",
    "endowment": "Endowment",
    "money_back": "Money-back",
    "ulip": "ULIP",
}
YEARLY = {"monthly": 12, "quarterly": 4, "half_yearly": 2, "yearly": 1, "single": 0}


class LifeCover(BaseModel):
    needed: bool  # anyone depends on the income
    cover_paise: int | None
    yearly_income_paise: int | None
    multiple: float | None
    need_paise: int | None  # LIFE_COVER_YEARS × income + loans still owed
    gap_paise: int | None
    loans_paise: int | None
    dependents: list[str]
    summary: str


class PersonCover(BaseModel):
    name: str
    relation: str
    age: int | None
    dependent: bool
    own_paise: int  # policies of their own or family floaters they're on
    shared: bool  # the own cover is a floater shared with others
    employer_paise: int
    status: Literal["own", "employer_only", "none", "unknown"]  # unknown: policies not shared
    note: str | None


class PolicyCost(BaseModel):
    id: uuid.UUID
    kind: str
    label: str
    insurer: str
    cover_paise: int
    yearly_premium_paise: int | None
    per_lakh_paise: int | None  # yearly premium for each ₹1 lakh of cover
    covers: list[str]
    employer_provided: bool
    mixed: bool  # insurance and investment in one policy
    nominee_set: bool | None
    renewal_date: date | None
    maturity_date: date | None


class Gap(BaseModel):
    key: str
    severity: Literal["high", "medium", "low"]
    title: str
    detail: str


class Protection(BaseModel):
    as_of: date
    status: str  # the insurance coverage layer
    unlock: str | None
    met: bool | None
    summary: str
    life: LifeCover
    people: list[PersonCover]
    policies: list[PolicyCost]
    gaps: list[Gap]
    yearly_premiums_paise: int | None
    renewals: list[PolicyCost]  # in the next 90 days
    told_no_health: bool  # the person told Vitta they have no health insurance
    guides: list[str]


GUIDES = [
    f"Life: about {LIFE_COVER_YEARS} times yearly income, plus loans still owed, when anyone "
    "depends on your income. Term cover is the plain, low-cost kind.",
    f"Health: at least {inr(HEALTH_GUIDE_PAISE)} of your own for each person, beyond any "
    "employer cover, which ends with the job.",
    "Parents: a policy of their own. Cover for people over 60 costs more and has waiting "
    "periods, so it's best bought early.",
]


def _yearly(policy: InsurancePolicy) -> int | None:
    if policy.premium_paise is None:
        return None
    return policy.premium_paise * YEARLY.get(policy.premium_frequency or "yearly", 1)


async def build_protection(user_id: uuid.UUID, session: AsyncSession, *, as_of: date) -> Protection:
    today = as_of
    profile = await financial_profile(user_id, session, as_of=today)
    layer = profile.coverage.layer("insurance")
    met, summary = assess_protection(profile)

    user = await session.get(User, user_id)
    members = (
        list(
            await session.scalars(
                select(HouseholdMember)
                .where(HouseholdMember.household_id == user.household_id)
                .order_by(HouseholdMember.birth_year)
            )
        )
        if user is not None and user.household_id is not None
        else []
    )
    names = {str(m.id): m.name for m in members}
    policies = list(
        await session.scalars(
            select(InsurancePolicy)
            .where(InsurancePolicy.user_id == user_id)
            .order_by(InsurancePolicy.kind, InsurancePolicy.insurer)
        )
    )

    # ---- every policy, with what it costs for the cover it gives
    costs = [
        PolicyCost(
            id=p.id,
            kind=p.kind,
            label=POLICY_LABELS.get(p.kind, p.kind),
            insurer=p.insurer,
            cover_paise=p.cover_paise,
            yearly_premium_paise=_yearly(p),
            per_lakh_paise=round(_yearly(p) * PER_LAKH / p.cover_paise)  # type: ignore[operator]
            if _yearly(p) and p.cover_paise
            else None,
            covers=[names[m] for m in p.insured_member_ids if m in names],
            employer_provided=p.employer_provided,
            mixed=p.kind in MIXED_POLICIES,
            nominee_set=p.nominee_set,
            renewal_date=p.renewal_date,
            maturity_date=p.maturity_date,
        )
        for p in policies
    ]
    premiums = [c.yearly_premium_paise for c in costs if c.yearly_premium_paise]

    # ---- life cover against need
    income = profile.get("monthly_income").value
    yearly_income = round(income * 12) if income else None
    loans = profile.get("loans_outstanding").value
    dependents = [m.name for m in members if m.is_dependent]
    life_value = profile.get("life_cover").value
    cover = round(life_value) if life_value is not None else None
    need = (
        LIFE_COVER_YEARS * yearly_income + round(loans or 0)
        if dependents and yearly_income
        else None
    )
    gap = max(0, need - (cover or 0)) if need is not None else None
    multiple = profile.get("life_cover_multiple").value
    if layer.status == "missing":
        life_summary = "Vitta can't see your policies, so it can't compare your cover with need."
    elif not dependents:
        life_summary = "Nobody depends on your income yet, so term cover isn't needed for now." + (
            " With a loan this size, enough cover to clear it keeps it off your family."
            if (loans or 0) >= LOAN_COVER_MIN_PAISE
            else ""
        )
    elif not cover:
        life_summary = (
            f"{', '.join(dependents)} depend on your income, and there's no term cover. "
            f"About {inr(need or 0)} would be the usual guide."
        )
    elif gap:
        life_summary = (
            f"Term cover of {inr(cover)} is about {round(multiple or 0, 1):g} times your "
            f"yearly income. The usual guide with dependents is about {inr(need or 0)}: "
            f"{inr(gap)} short."
        )
    else:
        life_summary = f"Term cover of {inr(cover)} meets the usual guide of {inr(need or 0)}."
    life = LifeCover(
        needed=bool(dependents),
        cover_paise=cover,
        yearly_income_paise=yearly_income,
        multiple=round(multiple, 1) if multiple is not None else None,
        need_paise=need,
        gap_paise=gap,
        loans_paise=round(loans) if loans is not None else None,
        dependents=dependents,
        summary=life_summary,
    )

    # ---- health cover, person by person
    people: list[PersonCover] = []
    for member in members:
        mine = [
            p for p in policies if p.kind == "health" and str(member.id) in p.insured_member_ids
        ]
        own = [p for p in mine if not p.employer_provided]
        employer = [p for p in mine if p.employer_provided]
        own_paise = max((p.cover_paise for p in own), default=0)
        age = today.year - member.birth_year if member.birth_year else None
        status: Literal["own", "employer_only", "none", "unknown"] = (
            "own"
            if own
            else "employer_only"
            if employer
            # No policies shared and nothing told: unknown, never "no cover".
            else "unknown"
            if layer.status == "missing"
            else "none"
        )
        note = None
        if status == "unknown":
            note = "Not known: Vitta hasn't seen any policies."
        elif status == "none" and member.relation == "parent":
            note = "A policy of their own; cover after 60 costs more, so sooner is better."
        elif status == "none":
            note = "Not on any health policy."
        elif status == "employer_only":
            note = "Only employer cover, which ends with the job."
        elif own_paise < HEALTH_GUIDE_PAISE:
            note = f"Below the {inr(HEALTH_GUIDE_PAISE)} guide."
        elif shared := [p for p in own if len(p.insured_member_ids) > 1]:
            note = (
                f"Shares {inr(own_paise)} with {len(shared[0].insured_member_ids) - 1} others "
                "on a family floater: one big claim can use it up for everyone."
            )
        people.append(
            PersonCover(
                name=member.name,
                relation=member.relation,
                age=age,
                dependent=member.is_dependent,
                own_paise=own_paise,
                shared=any(len(p.insured_member_ids) > 1 for p in own),
                employer_paise=max((p.cover_paise for p in employer), default=0),
                status=status,
                note=note,
            )
        )

    # ---- gaps, most important first
    gaps: list[Gap] = []
    told_no_health = layer.status == "told" and profile.get("own_health_cover").value == 0
    if told_no_health:
        gaps.append(
            Gap(
                key="no_health",
                severity="high",
                title="No health insurance",
                detail="You told Vitta you don't have health insurance. One hospital stay can "
                "undo years of saving; a policy of your own comes before investing.",
            )
        )
    for person in people:
        # What the person told Vitta about themselves is already its own gap.
        if person.status == "none" and not (told_no_health and person.relation == "self"):
            gaps.append(
                Gap(
                    key=f"health_none_{person.name}",
                    severity="high",
                    title=f"{person.name} has no health cover",
                    detail=person.note or "",
                )
            )
        elif person.status == "employer_only":
            gaps.append(
                Gap(
                    key=f"health_employer_{person.name}",
                    severity="medium",
                    title=f"{person.name}'s health cover is only through work",
                    detail=f"{inr(person.employer_paise)} from the employer ends with the job. "
                    "A policy of your own keeps cover between jobs and later in life.",
                )
            )
    if life.needed and life.gap_paise:
        gaps.append(
            Gap(
                key="life_short",
                severity="high" if not life.cover_paise else "medium",
                title="Life cover is short" if life.cover_paise else "No life cover",
                detail=life.summary,
            )
        )
    for cost in costs:
        if cost.mixed and cost.yearly_premium_paise:
            term = [c.per_lakh_paise for c in costs if c.kind == "term_life" and c.per_lakh_paise]
            compare = f", against {inr(min(term))} for your term cover" if term else ""
            gaps.append(
                Gap(
                    key=f"mixed_{cost.id}",
                    severity="medium",
                    title=f"{cost.label} policy costs a lot for its cover",
                    detail=f"{inr(cost.yearly_premium_paise)} a year buys {inr(cost.cover_paise)} "
                    f"of cover: {inr(cost.per_lakh_paise or 0)} per lakh{compare}. Before "
                    "changing anything, check its surrender value and what stopping would cost.",
                )
            )
    missing_nominee = [c for c in costs if c.nominee_set is False]
    if missing_nominee:
        gaps.append(
            Gap(
                key="nominee",
                severity="low",
                title="A nominee is missing",
                detail="No nominee on "
                + ", ".join(f"{c.label.lower()} ({c.insurer})" for c in missing_nominee)
                + ". It's a short form with the insurer, and it makes a claim much simpler.",
            )
        )

    renewals = [
        c
        for c in costs
        if c.renewal_date and today <= c.renewal_date <= today + timedelta(days=RENEWAL_WINDOW_DAYS)
    ]
    return Protection(
        as_of=today,
        status=layer.status,
        unlock=layer.unlock,
        met=met,
        summary=summary,
        life=life,
        people=people,
        policies=costs,
        gaps=gaps,
        yearly_premiums_paise=sum(premiums) if premiums else None,
        renewals=sorted(renewals, key=lambda c: c.renewal_date or today),
        told_no_health=told_no_health,
        guides=GUIDES,
    )
