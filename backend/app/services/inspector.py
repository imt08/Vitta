"""Turn-by-turn summaries for the developer inspector (08_api.md, decision logs)."""

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AgentDecisionLog, AgentTurn, Message
from app.domain.enums import AgentTurnStatus

PREVIEW_CHARS = 120


@dataclass
class TurnSummary:
    turn_id: uuid.UUID
    started_at: datetime
    status: str
    cold_start: bool
    message_preview: str | None
    response_preview: str | None
    duration_ms: int | None
    total_tokens: int
    has_errors: bool
    # Not errors, but worth a look: amounts the reply quoted that weren't in the data, a planner
    # that hit the tool-call cap, markdown the model added anyway.
    warnings: list[str] = field(default_factory=list)


def preview(text: str | None) -> str | None:
    if text is None:
        return None
    flat = " ".join(text.split())
    return flat if len(flat) <= PREVIEW_CHARS else flat[: PREVIEW_CHARS - 1].rstrip() + "…"


def _flags(events: list[AgentDecisionLog]) -> tuple[bool, list[str]]:
    has_errors = False
    warnings: list[str] = []
    for event in events:
        payload = event.payload or {}
        if payload.get("error"):
            has_errors = True
        if event.event_kind == "tool_limit_reached":
            warnings.append("tool_limit_reached")
        if payload.get("ungrounded_amounts"):
            warnings.append("ungrounded_amounts")
        if payload.get("markdown_removed"):
            warnings.append("markdown_removed")
        if payload.get("chooser_error"):
            warnings.append("chart_chooser_failed")
    return has_errors, sorted(set(warnings))


async def turn_summaries(
    session: AsyncSession, user_id: uuid.UUID, conversation_id: uuid.UUID, limit: int
) -> list[TurnSummary]:
    """The conversation's most recent turns, newest first. Three queries, whatever the limit."""
    turns = list(
        (
            await session.scalars(
                select(AgentTurn)
                .where(AgentTurn.user_id == user_id, AgentTurn.conversation_id == conversation_id)
                .order_by(AgentTurn.started_at.desc())
                .limit(limit)
            )
        ).all()
    )
    if not turns:
        return []

    message_ids = {
        message_id
        for turn in turns
        for message_id in (turn.trigger_message_id, turn.response_message_id)
        if message_id is not None
    }
    contents: dict[uuid.UUID, str] = {}
    if message_ids:
        rows = await session.execute(
            select(Message.id, Message.content).where(
                Message.user_id == user_id, Message.id.in_(message_ids)
            )
        )
        contents = {row.id: row.content for row in rows}

    events_by_turn: dict[uuid.UUID, list[AgentDecisionLog]] = {turn.id: [] for turn in turns}
    events = await session.scalars(
        select(AgentDecisionLog)
        .where(
            AgentDecisionLog.user_id == user_id,
            AgentDecisionLog.turn_id.in_(events_by_turn),
        )
        .order_by(AgentDecisionLog.sequence)
    )
    for event in events:
        events_by_turn[event.turn_id].append(event)

    summaries = []
    for turn in turns:
        turn_events = events_by_turn[turn.id]
        end = next((e for e in reversed(turn_events) if e.event_kind == "turn_end"), None)
        end_payload = end.payload if end is not None else {}
        has_errors, warnings = _flags(turn_events)
        duration = end_payload.get("total_duration_ms")
        tokens = end_payload.get("total_llm_tokens")
        summaries.append(
            TurnSummary(
                turn_id=turn.id,
                started_at=turn.started_at,
                status=turn.status.value,
                cold_start=turn.cold_start,
                message_preview=preview(contents.get(turn.trigger_message_id))
                if turn.trigger_message_id
                else None,
                response_preview=preview(contents.get(turn.response_message_id))
                if turn.response_message_id
                else None,
                duration_ms=duration if isinstance(duration, int) else None,
                total_tokens=tokens if isinstance(tokens, int) else 0,
                has_errors=has_errors or turn.status == AgentTurnStatus.FAILED,
                warnings=warnings,
            )
        )
    return summaries
