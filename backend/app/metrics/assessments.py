"""Judgements computed in code from the profile: is each area in place, and what's the gap?

The priority ladder, the profile the agent reads and the dashboard all use these, so a
verdict like "term cover is short of about ten years' income" is the same wherever it shows.
"""

from typing import Literal

from pydantic import BaseModel

from app.domain.money import format_inr_whole
from app.metrics.profile import FinancialProfile

INVESTING_SHARE = 0.10


class Assessment(BaseModel):
    area: Literal["protection", "investing"]
    met: bool | None  # None: the data can't say
    summary: str


LIFE_COVER_YEARS = 10  # term cover of about ten years' income is the usual guide


def assess_protection(profile: FinancialProfile) -> tuple[bool | None, str]:
    """Met, not met, or None when the data can't say (no policies and nothing told)."""
    own = profile.get("own_health_cover")
    if own.value is None:
        premiums = profile.coverage.layer("insurance").status == "partial"
        return None, (
            "Insurance premiums show up in your payments, but not what they cover."
            if premiums
            else "No insurance policies or premiums can be seen."
        )
    if profile.coverage.layer("insurance").status == "told":
        return False, "You told Vitta you don't have health insurance of your own."
    employer = profile.get("employer_health_cover").value or 0
    dependents = profile.get("dependents").value or 0
    multiple = profile.get("life_cover_multiple").value
    uncovered = profile.get("dependents_without_health_cover").value or 0
    gaps: list[str] = []
    if not own.value:
        gaps.append(
            f"Health cover is only through your employer ({format_inr_whole(int(employer))}), "
            "which ends with the job."
            if employer
            else "There's no health cover."
        )
    if dependents and (multiple is None or multiple < LIFE_COVER_YEARS):
        gaps.append(
            f"Term cover is about {round(multiple, 1):g} times your yearly income; with people "
            f"depending on you, around {LIFE_COVER_YEARS} times or more is the usual guide."
            if multiple
            else "People depend on your income, and there's no term life cover."
        )
    if uncovered:
        gaps.append(
            f"{int(uncovered)} dependent{'s are' if uncovered != 1 else ' is'} not on any "
            "health policy."
        )
    if gaps:
        return False, " ".join(gaps)
    life = profile.get("life_cover").value
    return True, f"Own health cover of {format_inr_whole(int(own.value))}" + (
        f" and term cover of about {round(multiple or 0, 1):g} times your yearly income."
        if life
        else "."
    )


def assess_investing(
    profile: FinancialProfile, investing: int, income: int
) -> tuple[bool | None, str]:
    layer = profile.coverage.layer("investments")
    value = profile.get("investments_value")
    if layer.status == "missing" and not investing:
        # Not "nothing is invested": we simply can't see investments made elsewhere.
        return None, (
            "No investments can be seen. If you invest outside these accounts, adding your "
            "CAS would show them."
        )
    share = round(investing / income * 100) if income else 0
    held = (
        f" Investments are worth about {format_inr_whole(int(value.value))}"
        + (" (your estimate)." if value.basis.value == "user_stated" else ".")
        if value.value
        else ""
    )
    if not investing:
        return (
            False,
            "Nothing goes into SIPs or savings from your bank accounts in a usual month." + held,
        )
    return (
        income > 0 and investing >= income * INVESTING_SHARE,
        f"About {format_inr_whole(investing)} a month goes into SIPs and savings, {share}% "
        f"of usual income.{held}",
    )


def assessments(profile: FinancialProfile) -> list[Assessment]:
    income = profile.get("monthly_income").value
    investing = profile.get("monthly_investing").value
    protection_met, protection_summary = assess_protection(profile)
    investing_met, investing_summary = assess_investing(
        profile, int(investing or 0), int(income or 0)
    )
    return [
        Assessment(area="protection", met=protection_met, summary=protection_summary),
        Assessment(area="investing", met=investing_met, summary=investing_summary),
    ]
