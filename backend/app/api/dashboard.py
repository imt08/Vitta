"""GET /v1/dashboard: the Home dashboard's data (app/services/dashboard.py)."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db_session
from app.db.models import User
from app.domain.clock import today_ist
from app.services.dashboard import Dashboard, build_dashboard

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard", response_model=Dashboard)
async def dashboard(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> Dashboard:
    result = await build_dashboard(user.id, session, as_of=today_ist())
    await session.commit()  # keeps the monthly snapshots written along the way
    return result
