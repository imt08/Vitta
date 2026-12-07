import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.streaming import StreamEvent
from app.api.dependencies import get_current_user, get_db_session, require_dev
from app.api.errors import APIError
from app.db.models import Message, User
from app.repositories.agent_turns import AgentTurnRepository
from app.repositories.conversations import ConversationRepository
from app.repositories.decision_logs import DecisionLogRepository
from app.services.conversations import (
    AgentUnavailableError,
    ConversationNotFoundError,
    ConversationService,
    TurnConflictError,
    TurnResult,
    TurnTimeoutError,
)
from app.services.inspector import turn_summaries

router = APIRouter(tags=["conversations"])
logger = logging.getLogger(__name__)


class APIModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class MessageResponse(APIModel):
    id: uuid.UUID
    role: str
    content: str
    created_at: datetime
    metadata: dict[str, Any]

    @classmethod
    def from_row(cls, row: Message) -> "MessageResponse":
        return cls(
            id=row.id,
            role=row.role.value,
            content=row.content,
            created_at=row.created_at,
            metadata=row.message_metadata,
        )


class CreateConversationResponse(APIModel):
    conversation_id: uuid.UUID
    opener_message: MessageResponse | None
    status: str


class ConversationSummary(APIModel):
    conversation_id: uuid.UUID
    title: str | None
    last_message_at: datetime
    message_count: int


class ConversationListResponse(APIModel):
    conversations: list[ConversationSummary]


class ConversationDetailResponse(APIModel):
    conversation_id: uuid.UUID
    messages: list[MessageResponse]
    has_more: bool


class TurnRequest(APIModel):
    content: str = Field(min_length=1, max_length=5000)


class TurnResponse(APIModel):
    user_message: MessageResponse
    assistant_message: MessageResponse
    turn_id: uuid.UUID
    replayed: bool = False


class DecisionLogEvent(APIModel):
    id: uuid.UUID
    node: str
    event_kind: str
    payload: dict[str, Any]
    duration_ms: int | None
    created_at: datetime


class DecisionLogResponse(APIModel):
    turn_id: uuid.UUID
    events: list[DecisionLogEvent]


class DecisionLogGroup(APIModel):
    turn_id: uuid.UUID
    started_at: datetime
    status: str
    cold_start: bool
    message_preview: str | None
    response_preview: str | None
    duration_ms: int | None
    total_tokens: int
    has_errors: bool
    warnings: list[str]


class DecisionLogGroupsResponse(APIModel):
    groups: list[DecisionLogGroup]


def _service(request: Request, session: AsyncSession, user: User) -> ConversationService:
    return ConversationService(
        session,
        user.id,
        request.app.state.agent_runner,
        request.app.state.tuning.turn_timeout_seconds,
    )


# Shown to the user as-is (03_agent.md: be honest, don't pretend the system is fine).
AGENT_UNAVAILABLE_MESSAGE = "I'm having trouble thinking right now. Give me a moment and try again."
TURN_TIMEOUT_MESSAGE = (
    "That took me too long to work out. Please try again, or ask something a little narrower."
)


@router.post("/conversations", response_model=CreateConversationResponse)
async def create_conversation(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> CreateConversationResponse:
    conversation_id, opener = await _service(request, session, user).create_with_opener()
    return CreateConversationResponse(
        conversation_id=conversation_id,
        opener_message=(MessageResponse.from_row(opener.assistant_message) if opener else None),
        status="ready" if opener else "opener_failed",
    )


@router.get("/conversations", response_model=ConversationListResponse)
async def list_conversations(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> ConversationListResponse:
    rows = await ConversationRepository(session, user.id).list_summaries()
    return ConversationListResponse(
        conversations=[
            ConversationSummary(
                conversation_id=conversation.id,
                title=conversation.title,
                last_message_at=conversation.last_message_at,
                message_count=count,
            )
            for conversation, count in rows
        ]
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailResponse)
async def get_conversation(
    conversation_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> ConversationDetailResponse:
    repository = ConversationRepository(session, user.id)
    conversation = await repository.get(conversation_id)
    if conversation is None:
        raise APIError(404, "conversation_not_found", "Conversation not found.")
    rows = await repository.messages(conversation_id, limit=limit + 1)
    has_more = len(rows) > limit
    rows = rows[-limit:]
    return ConversationDetailResponse(
        conversation_id=conversation.id,
        messages=[MessageResponse.from_row(row) for row in rows],
        has_more=has_more,
    )


def _turn_error(exc: Exception) -> APIError | None:
    """The honest API error for a failed turn, or None if it's an unexpected bug."""
    if isinstance(exc, ConversationNotFoundError):
        return APIError(404, "conversation_not_found", "Conversation not found.")
    if isinstance(exc, TurnConflictError):
        return APIError(409, "turn_conflict", str(exc))
    if isinstance(exc, AgentUnavailableError):
        return APIError(503, "agent_unavailable", AGENT_UNAVAILABLE_MESSAGE)
    if isinstance(exc, TurnTimeoutError):
        return APIError(504, "turn_timeout", TURN_TIMEOUT_MESSAGE)
    return None


def _turn_response(result: TurnResult) -> TurnResponse:
    if result.user_message is None:
        raise RuntimeError("A regular turn is missing its user message")
    return TurnResponse(
        user_message=MessageResponse.from_row(result.user_message),
        assistant_message=MessageResponse.from_row(result.assistant_message),
        turn_id=result.turn.id,
        replayed=result.replayed,
    )


@router.post("/conversations/{conversation_id}/turn", response_model=TurnResponse)
async def create_turn(
    conversation_id: uuid.UUID,
    body: TurnRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
    idempotency_key: Annotated[uuid.UUID, Header(alias="Idempotency-Key")],
) -> TurnResponse:
    try:
        result = await _service(request, session, user).run_turn(
            conversation_id,
            body.content,
            idempotency_key=idempotency_key,
        )
    except Exception as exc:
        if (error := _turn_error(exc)) is not None:
            raise error from exc
        raise
    return _turn_response(result)


def _sse(event: StreamEvent) -> str:
    return f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"


@router.post("/conversations/{conversation_id}/turn/stream")
async def stream_turn(
    conversation_id: uuid.UUID,
    body: TurnRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
    idempotency_key: Annotated[uuid.UUID, Header(alias="Idempotency-Key")],
) -> StreamingResponse:
    """The same turn as POST .../turn, as server-sent events.

    Events: `status` (what Vitta is doing), `delta` (reply text as it's written), `chart`,
    then exactly one of `done` (the saved turn, same shape as the non-streaming response) or
    `error` ({code, message, status}). The turn runs in its own task with its own database
    session, so if the browser goes away mid-turn the turn still finishes and is saved.
    """
    if await ConversationRepository(session, user.id).get(conversation_id) is None:
        raise APIError(404, "conversation_not_found", "Conversation not found.")
    app = request.app
    user_id = user.id
    queue: asyncio.Queue[StreamEvent | None] = asyncio.Queue()

    async def run() -> None:
        try:
            async with app.state.database.session_factory() as turn_session:
                service = ConversationService(
                    turn_session,
                    user_id,
                    app.state.agent_runner,
                    app.state.tuning.turn_timeout_seconds,
                )
                result = await service.run_turn(
                    conversation_id,
                    body.content,
                    idempotency_key=idempotency_key,
                    on_event=queue.put,
                )
                done = _turn_response(result).model_dump(mode="json")
                await queue.put({"type": "done", **done})
        except Exception as exc:
            error = _turn_error(exc)
            if error is None:
                logger.exception("streamed turn failed")
                error = APIError(500, "internal_error", "Something went wrong on our side.")
            await queue.put(
                {
                    "type": "error",
                    "code": error.code,
                    "message": error.message,
                    "status": error.status_code,
                }
            )
        finally:
            await queue.put(None)

    task = asyncio.create_task(run())
    # Keep a reference so the task isn't garbage-collected if the client disconnects.
    tasks: set[asyncio.Task[None]] = app.state.turn_tasks
    tasks.add(task)
    task.add_done_callback(tasks.discard)

    async def events() -> AsyncIterator[str]:
        while (event := await queue.get()) is not None:
            yield _sse(event)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/decision-logs", response_model=DecisionLogGroupsResponse)
async def list_decision_log_groups(
    conversation_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(require_dev)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> DecisionLogGroupsResponse:
    """One summary per turn, newest first, for the inspector's turn list."""
    if await ConversationRepository(session, user.id).get(conversation_id) is None:
        raise APIError(404, "conversation_not_found", "Conversation not found.")
    summaries = await turn_summaries(session, user.id, conversation_id, limit)
    return DecisionLogGroupsResponse(
        groups=[
            DecisionLogGroup.model_validate(summary, from_attributes=True) for summary in summaries
        ]
    )


@router.get("/decision-logs/{turn_id}", response_model=DecisionLogResponse)
async def get_decision_logs(
    turn_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(require_dev)],
) -> DecisionLogResponse:
    turn = await AgentTurnRepository(session, user.id).get(turn_id)
    if turn is None:
        raise APIError(404, "turn_not_found", "Turn not found.")
    events = await DecisionLogRepository(session, user.id).for_turn(turn_id)
    return DecisionLogResponse(
        turn_id=turn_id,
        events=[
            DecisionLogEvent(
                id=event.id,
                node=event.node,
                event_kind=event.event_kind,
                payload=event.payload,
                duration_ms=event.duration_ms,
                created_at=event.created_at,
            )
            for event in events
        ],
    )
