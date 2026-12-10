"""GET /v1/protection: the protection section's data (app/services/protection.py)."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db_session
from app.db.models import User
from app.domain.clock import today_ist
from app.services.protection import Protection, build_protection

router = APIRouter(tags=["protection"])


@router.get("/protection", response_model=Protection)
async def protection(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> Protection:
    result = await build_protection(user.id, session, as_of=today_ist())
    await session.commit()  # keeps the monthly snapshots written along the way
    return result
