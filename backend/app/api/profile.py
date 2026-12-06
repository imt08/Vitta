"""GET /v1/profile: the financial profile and coverage map (app/metrics)."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db_session
from app.db.models import User
from app.domain.clock import today_ist
from app.metrics.profile import FinancialProfile, financial_profile

router = APIRouter(tags=["profile"])


@router.get("/profile", response_model=FinancialProfile)
async def profile(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> FinancialProfile:
    """Every metric with its basis, the data coverage map and twelve months of history."""
    result = await financial_profile(user.id, session, as_of=today_ist())
    await session.commit()  # keeps the monthly snapshots written along the way
    return result
