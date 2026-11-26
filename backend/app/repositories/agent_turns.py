import uuid
from typing import cast

from sqlalchemy import select

from app.db.models import AgentTurn
from app.domain.enums import AgentTurnStatus
from app.repositories.base import UserScopedRepository


class AgentTurnRepository(UserScopedRepository):
    async def get(self, turn_id: uuid.UUID) -> AgentTurn | None:
        statement = select(AgentTurn).where(
            AgentTurn.id == turn_id,
            AgentTurn.user_id == self.user_id,
        )
        return cast(AgentTurn | None, await self.session.scalar(statement))

    async def by_idempotency_key(
        self, conversation_id: uuid.UUID, key: uuid.UUID
    ) -> AgentTurn | None:
        statement = select(AgentTurn).where(
            AgentTurn.user_id == self.user_id,
            AgentTurn.conversation_id == conversation_id,
            AgentTurn.idempotency_key == key,
        )
        return cast(AgentTurn | None, await self.session.scalar(statement))

    async def in_flight(self, conversation_id: uuid.UUID) -> AgentTurn | None:
        statement = select(AgentTurn).where(
            AgentTurn.user_id == self.user_id,
            AgentTurn.conversation_id == conversation_id,
            AgentTurn.status.in_([AgentTurnStatus.PENDING, AgentTurnStatus.RUNNING]),
        )
        return cast(AgentTurn | None, await self.session.scalar(statement))
