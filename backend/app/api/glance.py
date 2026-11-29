"""GET /v1/glance: the home screen's numbers (app/services/glance.py)."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db_session
from app.db.models import User
from app.services.glance import Glance, build_glance

router = APIRouter(tags=["glance"])


@router.get("/glance", response_model=Glance)
async def glance(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> Glance:
    return await build_glance(user.id, session)
