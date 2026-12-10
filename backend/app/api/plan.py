"""The Plan page (app/services/plan.py). Every change returns the whole plan again, so the
page shows its knock-on effects (a new target changes the priorities and the budget's room).

GET    /v1/plan
PUT    /v1/plan/budget              set envelope amounts (the first save keeps the suggestion)
DELETE /v1/plan/budget              back to Vitta's suggestion
PUT    /v1/plan/savings-target      a monthly amount, or null for Vitta's suggestion
POST   /v1/plan/goals               a new goal
PATCH  /v1/plan/goals/{goal_id}     rename, retarget, "saved so far", reached or set aside
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db_session
from app.api.errors import APIError
from app.db.models import User
from app.domain.clock import today_ist
from app.services.plan import (
    BudgetEdit,
    GoalEdit,
    GoalNotFound,
    NewGoal,
    Plan,
    SavingsTargetEdit,
    add_goal,
    build_plan,
    edit_budget,
    edit_goal,
    edit_savings_target,
    reset_budget,
)

router = APIRouter(tags=["plan"])

Session = Annotated[AsyncSession, Depends(get_db_session)]
CurrentUser = Annotated[User, Depends(get_current_user)]


async def _saved(session: AsyncSession, user: User) -> Plan:
    await session.commit()
    plan = await build_plan(user.id, session, as_of=today_ist())
    await session.commit()  # keeps the monthly snapshots written along the way
    return plan


@router.get("/plan", response_model=Plan)
async def plan(session: Session, user: CurrentUser) -> Plan:
    result = await build_plan(user.id, session, as_of=today_ist())
    await session.commit()
    return result


@router.put("/plan/budget", response_model=Plan)
async def put_budget(edit: BudgetEdit, session: Session, user: CurrentUser) -> Plan:
    await edit_budget(user.id, edit, session, as_of=today_ist())
    return await _saved(session, user)


@router.delete("/plan/budget", response_model=Plan)
async def delete_budget(session: Session, user: CurrentUser) -> Plan:
    await reset_budget(user.id, session)
    return await _saved(session, user)


@router.put("/plan/savings-target", response_model=Plan)
async def put_savings_target(edit: SavingsTargetEdit, session: Session, user: CurrentUser) -> Plan:
    await edit_savings_target(user.id, edit, session, as_of=today_ist())
    return await _saved(session, user)


@router.post("/plan/goals", response_model=Plan, status_code=201)
async def post_goal(new: NewGoal, session: Session, user: CurrentUser) -> Plan:
    await add_goal(user.id, new, session)
    return await _saved(session, user)


@router.patch("/plan/goals/{goal_id}", response_model=Plan)
async def patch_goal(
    goal_id: uuid.UUID, edit: GoalEdit, session: Session, user: CurrentUser
) -> Plan:
    try:
        await edit_goal(user.id, goal_id, edit, session, as_of=today_ist())
    except GoalNotFound as exc:
        raise APIError(404, "goal_not_found", "Goal not found.") from exc
    return await _saved(session, user)
