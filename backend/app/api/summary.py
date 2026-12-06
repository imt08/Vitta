"""GET /v1/summary: the end-of-day note (app/services/daily_summary.py)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db_session
from app.db.models import User
from app.services.daily_summary import DaySummary, daily_summary

router = APIRouter(tags=["summary"])


@router.get("/summary", response_model=DaySummary)
async def summary(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> DaySummary:
    """Today's note after 6pm India time, yesterday's before. Loaded separately from the
    glance so the home screen never waits on the model."""
    return await daily_summary(user.id, session, request.app.state.agent_model)
