import uuid
from datetime import date
from typing import cast

from sqlalchemy import select

from app.db.models import Goal
from app.domain.enums import DataSource, GoalStatus
from app.repositories.base import UserScopedRepository


class GoalRepository(UserScopedRepository):
    async def get(self, goal_id: uuid.UUID) -> Goal | None:
        statement = select(Goal).where(Goal.id == goal_id, Goal.user_id == self.user_id)
        return cast(Goal | None, await self.session.scalar(statement))

    async def list_active(self) -> list[Goal]:
        statement = (
            select(Goal)
            .where(Goal.user_id == self.user_id, Goal.status == GoalStatus.ACTIVE)
            .order_by(Goal.created_at)
        )
        return list((await self.session.scalars(statement)).all())

    async def create(
        self,
        description: str,
        target_amount_paise: int | None,
        target_date: date | None,
    ) -> Goal:
        goal = Goal(
            user_id=self.user_id,
            description=description,
            target_amount_paise=target_amount_paise,
            target_date=target_date,
            status=GoalStatus.ACTIVE,
            source=DataSource.USER_STATED,
        )
        self.session.add(goal)
        await self.session.flush()
        return goal

    async def update(
        self,
        goal: Goal,
        target_amount_paise: int | None,
        target_date: date | None,
    ) -> Goal:
        """Apply only the fields the user actually stated; leave the rest as they were."""
        if goal.user_id != self.user_id:
            raise ValueError("goal belongs to another user")
        if target_amount_paise is not None:
            goal.target_amount_paise = target_amount_paise
        if target_date is not None:
            goal.target_date = target_date
        await self.session.flush()
        return goal
