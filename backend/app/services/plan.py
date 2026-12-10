"""The Plan page: budget, savings target, goals, protection and where savings go next.

Everything here is the same data the chat reads and changes. Edits go through the very
functions the chat's tools call (`set_budget`, `set_savings_target`, the goal repository), so
a change made on this page and the same change asked for in chat land identically, and each
shows up in the other straight away. Nothing is computed twice.
"""

import uuid
from datetime import date
from typing import cast

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import BudgetLine, HouseholdMember, InsurancePolicy, User
from app.domain.enums import GoalStatus
from app.metrics.assessments import Assessment, assessments
from app.metrics.profile import financial_profile
from app.repositories.goals import GoalRepository
from app.tools.budget import ENVELOPE_BY_KEY, budget_report, set_budget
from app.tools.priorities import savings_priorities
from app.tools.savings import goal_progress, savings_plan, set_savings_target
from app.tools.schemas import (
    BudgetChange,
    BudgetReport,
    Envelope,
    GoalProgressView,
    SavingsPlan,
    SavingsPriorities,
    SetBudgetInput,
    SetSavingsTargetInput,
)

MAX_RUPEES = 10_000_000  # the tools' own ceiling: ₹1 crore a month


class GoalNotFound(Exception):
    pass


# ---- views


class PolicyView(BaseModel):
    id: uuid.UUID
    kind: str
    insurer: str
    cover_paise: int
    premium_paise: int | None
    premium_frequency: str | None
    renewal_date: date | None
    employer_provided: bool
    nominee_set: bool | None
    covers: list[str]  # names of the household members on it


class ProtectionView(BaseModel):
    assessment: Assessment
    policies: list[PolicyView]
    status: str  # the insurance layer's coverage status
    unlock: str | None  # what would fill it in, when it's missing


class Plan(BaseModel):
    as_of: date
    budget: BudgetReport
    savings: SavingsPlan
    goals: list[GoalProgressView]
    finished_goals: list[GoalProgressView]  # reached or set aside, for the record
    priorities: SavingsPriorities
    protection: ProtectionView


# ---- edits


class BudgetLineEdit(BaseModel):
    envelope: str
    amount_paise: int = Field(ge=0, le=MAX_RUPEES * 100)

    @field_validator("envelope")
    @classmethod
    def _known(cls, value: str) -> str:
        if value not in ENVELOPE_BY_KEY:
            raise ValueError(f"Unknown budget envelope: {value}")
        return value


class BudgetEdit(BaseModel):
    lines: list[BudgetLineEdit] = Field(default_factory=list)


class SavingsTargetEdit(BaseModel):
    # None goes back to Vitta's suggestion (20% of usual income).
    amount_paise: int | None = Field(default=None, ge=0, le=MAX_RUPEES * 100)


class NewGoal(BaseModel):
    description: str = Field(min_length=2, max_length=120)
    target_paise: int | None = Field(default=None, gt=0, le=10_000_000_000)
    target_date: date | None = None
    saved_paise: int | None = Field(default=None, ge=0, le=10_000_000_000)


class GoalEdit(BaseModel):
    description: str | None = Field(default=None, min_length=2, max_length=120)
    target_paise: int | None = Field(default=None, gt=0, le=10_000_000_000)
    target_date: date | None = None
    clear_target_date: bool = False
    # The total saved so far, as the person sees it (transfers Vitta matched included).
    saved_paise: int | None = Field(default=None, ge=0, le=10_000_000_000)
    status: GoalStatus | None = None  # completed or abandoned takes it off the plan


# ---- reading


async def build_plan(user_id: uuid.UUID, session: AsyncSession, *, as_of: date) -> Plan:
    today = as_of
    profile = await financial_profile(user_id, session, as_of=today)
    verdict = next(a for a in assessments(profile) if a.area == "protection")
    insurance = next(layer for layer in profile.coverage.layers if layer.key == "insurance")
    members = {
        str(m.id): m.name
        for m in await session.scalars(
            select(HouseholdMember)
            .join(User, User.household_id == HouseholdMember.household_id)
            .where(User.id == user_id)
        )
    }
    policies = [
        PolicyView(
            id=p.id,
            kind=p.kind,
            insurer=p.insurer,
            cover_paise=p.cover_paise,
            premium_paise=p.premium_paise,
            premium_frequency=p.premium_frequency,
            renewal_date=p.renewal_date,
            employer_provided=p.employer_provided,
            nominee_set=p.nominee_set,
            covers=[members[m] for m in p.insured_member_ids if m in members],
        )
        for p in await session.scalars(
            select(InsurancePolicy)
            .where(InsurancePolicy.user_id == user_id)
            .order_by(InsurancePolicy.kind, InsurancePolicy.insurer)
        )
    ]
    finished = [
        *await goal_progress(user_id, session, today, GoalStatus.COMPLETED),
        *await goal_progress(user_id, session, today, GoalStatus.ABANDONED),
    ]
    return Plan(
        as_of=today,
        budget=await budget_report(user_id, None, session, as_of=today),
        savings=await savings_plan(user_id, None, session, as_of=today),
        goals=await goal_progress(user_id, session, today),
        finished_goals=finished,
        priorities=await savings_priorities(user_id, None, session, as_of=today),
        protection=ProtectionView(
            assessment=verdict,
            policies=policies,
            status=insurance.status,
            unlock=insurance.unlock,
        ),
    )


# ---- changing


async def edit_budget(
    user_id: uuid.UUID, edit: BudgetEdit, session: AsyncSession, *, as_of: date
) -> None:
    """Same as asking in chat: the first save keeps the suggestion with these changes."""
    changes = [
        BudgetChange(
            envelope=cast(Envelope, line.envelope), amount_rupees=round(line.amount_paise / 100)
        )
        for line in edit.lines
    ]
    await set_budget(user_id, SetBudgetInput(changes=changes), session, as_of=as_of)


async def reset_budget(user_id: uuid.UUID, session: AsyncSession) -> None:
    """Back to Vitta's suggestion, worked out afresh from recent spending."""
    await session.execute(delete(BudgetLine).where(BudgetLine.user_id == user_id))
    await session.flush()


async def edit_savings_target(
    user_id: uuid.UUID, edit: SavingsTargetEdit, session: AsyncSession, *, as_of: date
) -> None:
    if edit.amount_paise is None:
        user = await session.get(User, user_id)
        if user is not None:
            user.savings_target_paise = None
            await session.flush()
        return
    await set_savings_target(
        user_id,
        SetSavingsTargetInput(amount_rupees=round(edit.amount_paise / 100)),
        session,
        as_of=as_of,
    )


async def add_goal(user_id: uuid.UUID, new: NewGoal, session: AsyncSession) -> uuid.UUID:
    goal = await GoalRepository(session, user_id).create(
        new.description.strip(), new.target_paise, new.target_date
    )
    goal.progress_amount_paise = new.saved_paise
    await session.flush()
    return goal.id


async def edit_goal(
    user_id: uuid.UUID, goal_id: uuid.UUID, edit: GoalEdit, session: AsyncSession, *, as_of: date
) -> None:
    repository = GoalRepository(session, user_id)
    goal = await repository.get(goal_id)
    if goal is None:
        raise GoalNotFound(goal_id)
    # The name decides which transfers count towards the goal, so rename first.
    if edit.description is not None:
        goal.description = edit.description.strip()
        await session.flush()
    if edit.saved_paise is not None:
        # Progress is "had when the goal was set" + matched transfers since; keep the transfers
        # and set the starting amount so the total is what the person says.
        view = next(
            (
                v
                for v in await goal_progress(user_id, session, as_of, goal.status)
                if v.goal_id == goal.id
            ),
            None,
        )
        matched = (view.saved_paise - (goal.progress_amount_paise or 0)) if view else 0
        goal.progress_amount_paise = max(0, edit.saved_paise - matched)
    await repository.update(goal, edit.target_paise, edit.target_date)
    if edit.clear_target_date:
        goal.target_date = None
    if edit.status is not None:
        goal.status = edit.status
    await session.flush()
