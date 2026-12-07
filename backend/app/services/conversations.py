import asyncio
import uuid
from dataclasses import dataclass
from time import perf_counter

import openai
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.graph import AgentGraphRunner, AgentState
from app.agent.streaming import EventSink
from app.db.base import utc_now
from app.db.models import AgentTurn, Message
from app.domain.enums import AgentTurnStatus, MessageRole
from app.repositories.agent_turns import AgentTurnRepository
from app.repositories.conversations import ConversationRepository
from app.repositories.decision_logs import DecisionLogRepository


class ConversationNotFoundError(Exception):
    pass


class TurnConflictError(Exception):
    pass


class AgentUnavailableError(Exception):
    """The model provider stayed unreachable (timeouts, rate limits, 5xx) after retrying."""


class TurnTimeoutError(Exception):
    """The whole turn ran past turn_timeout_seconds."""


# Provider failures that are outages, not bugs. A 400 (bad request, bad schema) is a bug and
# stays a 500 so it's noticed.
PROVIDER_OUTAGES = (openai.APIConnectionError, openai.RateLimitError, openai.InternalServerError)


@dataclass(frozen=True)
class TurnResult:
    turn: AgentTurn
    user_message: Message | None
    assistant_message: Message
    replayed: bool = False


class ConversationService:
    def __init__(
        self,
        session: AsyncSession,
        user_id: uuid.UUID,
        runner: AgentGraphRunner,
        turn_timeout_seconds: float = 60.0,
    ) -> None:
        self.session = session
        self.user_id = user_id
        self.runner = runner
        self.turn_timeout_seconds = turn_timeout_seconds
        self.conversations = ConversationRepository(session, user_id)
        self.turns = AgentTurnRepository(session, user_id)
        self.logs = DecisionLogRepository(session, user_id)

    async def create_with_opener(self) -> tuple[uuid.UUID, TurnResult | None]:
        """The new conversation's id, and its opener (None if the opener failed).

        The id is read before the opener runs: a failed or timed-out turn rolls back, which
        expires loaded rows, and reading one afterwards would need database IO.
        """
        conversation = await self.conversations.create()
        await self.session.commit()
        conversation_id = conversation.id
        try:
            opener = await self.run_turn(conversation_id, None, cold_start=True)
        except Exception:
            opener = None
        return conversation_id, opener

    async def run_turn(
        self,
        conversation_id: uuid.UUID,
        content: str | None,
        *,
        idempotency_key: uuid.UUID | None = None,
        cold_start: bool = False,
        on_event: EventSink | None = None,
    ) -> TurnResult:
        started = perf_counter()
        conversation = await self.conversations.get(conversation_id)
        if conversation is None:
            raise ConversationNotFoundError

        if idempotency_key is not None:
            existing = await self.turns.by_idempotency_key(conversation_id, idempotency_key)
            if existing is not None:
                if (
                    existing.status == AgentTurnStatus.COMPLETED
                    and existing.response_message_id is not None
                ):
                    response = await self.session.get(Message, existing.response_message_id)
                    existing_trigger = (
                        await self.session.get(Message, existing.trigger_message_id)
                        if existing.trigger_message_id
                        else None
                    )
                    if response is None:
                        raise RuntimeError("Completed turn is missing its response message")
                    return TurnResult(existing, existing_trigger, response, replayed=True)
                raise TurnConflictError("This idempotency key is already in flight or failed")

        if await self.turns.in_flight(conversation_id) is not None:
            raise TurnConflictError("A turn is already in flight for this conversation")

        trigger: Message | None = None
        if not cold_start:
            if content is None or not content.strip():
                raise ValueError("A non-empty user message is required")
            trigger = await self.conversations.add_message(
                conversation, MessageRole.USER, content.strip()
            )

        turn = AgentTurn(
            user_id=self.user_id,
            conversation_id=conversation.id,
            idempotency_key=idempotency_key,
            trigger_message_id=trigger.id if trigger else None,
            cold_start=cold_start,
            status=AgentTurnStatus.RUNNING,
        )
        self.session.add(turn)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise TurnConflictError("A conflicting turn already exists") from exc

        # Plain values, read now: after a rollback the ORM objects are expired, and reloading an
        # attribute outside an awaited call fails (MissingGreenlet) on the error path.
        turn_id = turn.id
        conversation_id = conversation.id
        trigger_id = trigger.id if trigger else None
        initial: AgentState = {
            "user_id": self.user_id,
            "conversation_id": conversation_id,
            "turn_id": turn_id,
            "trigger_message_id": trigger_id,
            "message": content.strip() if content else "",
            "cold_start": cold_start,
            "total_tokens": 0,
        }
        try:
            final = await asyncio.wait_for(
                self.runner.run(initial, self.session, on_event), timeout=self.turn_timeout_seconds
            )
            response = await self.conversations.add_message(
                conversation,
                MessageRole.ASSISTANT,
                final["response"],
                {
                    "cold_start": cold_start,
                    "turn_id": str(turn.id),
                    **({"chart": final["chart"]} if final.get("chart") else {}),
                },
            )
            turn.response_message_id = response.id
            turn.status = AgentTurnStatus.COMPLETED
            turn.completed_at = utc_now()
            await self.logs.append(
                turn.id,
                conversation.id,
                trigger.id if trigger else None,
                "turn",
                "turn_end",
                {
                    "total_duration_ms": round((perf_counter() - started) * 1000),
                    "total_llm_tokens": final.get("total_tokens", 0),
                    "error": None,
                },
            )
            await self.session.commit()
            return TurnResult(turn, trigger, response)
        except Exception as exc:
            await self.session.rollback()
            persisted_turn = await self.turns.get(turn_id)
            if persisted_turn is not None:
                persisted_turn.status = AgentTurnStatus.FAILED
                persisted_turn.completed_at = utc_now()
                persisted_turn.error_code = type(exc).__name__
                persisted_turn.error_message = str(exc)[:1000]
                await self.logs.append(
                    turn_id,
                    conversation_id,
                    trigger_id,
                    "turn",
                    "turn_end",
                    {
                        "total_duration_ms": round((perf_counter() - started) * 1000),
                        "total_llm_tokens": 0,
                        "error": f"{type(exc).__name__}: {str(exc)[:300]}",
                    },
                )
                await self.session.commit()
            if isinstance(exc, TimeoutError):
                raise TurnTimeoutError(
                    f"The turn took longer than {self.turn_timeout_seconds:.0f}s"
                ) from exc
            if isinstance(exc, PROVIDER_OUTAGES):
                raise AgentUnavailableError(str(exc)) from exc
            raise
