import uuid

from sqlalchemy import func, select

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
        # One turn runs at a time per conversation, so max+1 is race-free for a turn's events.
        last = await self.session.scalar(
            select(func.max(AgentDecisionLog.sequence)).where(
                AgentDecisionLog.turn_id == turn_id,
                AgentDecisionLog.user_id == self.user_id,
            )
        )
        event = AgentDecisionLog(
            turn_id=turn_id,
            user_id=self.user_id,
            conversation_id=conversation_id,
            message_id=message_id,
            node=node,
            event_kind=event_kind,
            payload=payload,
            duration_ms=duration_ms,
            sequence=(last or 0) + 1,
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
            .order_by(AgentDecisionLog.sequence)
        )
        return list((await self.session.scalars(statement)).all())
