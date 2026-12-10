"""GET /v1/wealth: the Wealth page's data (app/services/wealth.py)."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db_session
from app.db.models import User
from app.domain.clock import today_ist
from app.services.wealth import Wealth, build_wealth

router = APIRouter(tags=["wealth"])


@router.get("/wealth", response_model=Wealth)
async def wealth(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> Wealth:
    result = await build_wealth(user.id, session, as_of=today_ist())
    await session.commit()  # keeps the monthly snapshots written along the way
    return result
