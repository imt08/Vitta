import uuid

from sqlalchemy import select

from app.db.models import AgentDecisionLog
from app.repositories.base import UserScopedRepository


class DecisionLogRepository(UserScopedRepository):
    async def append(
        self,
        turn_id: uuid.UUID,
        conversation_id: uuid.UUID,
        message_id: uuid.UUID | None,
        node: str,
        event_kind: str,
        payload: dict[str, object],
        duration_ms: int | None = None,
    ) -> AgentDecisionLog:
        event = AgentDecisionLog(
            turn_id=turn_id,
            user_id=self.user_id,
            conversation_id=conversation_id,
            message_id=message_id,
            node=node,
            event_kind=event_kind,
            payload=payload,
            duration_ms=duration_ms,
        )
        self.session.add(event)
        await self.session.flush()
        return event

    async def for_turn(self, turn_id: uuid.UUID) -> list[AgentDecisionLog]:
        statement = (
            select(AgentDecisionLog)
            .where(
                AgentDecisionLog.turn_id == turn_id,
                AgentDecisionLog.user_id == self.user_id,
            )
            .order_by(AgentDecisionLog.created_at, AgentDecisionLog.id)
        )
        return list((await self.session.scalars(statement)).all())
