"""GET /v1/analysis: the Analysis page's data (app/services/analysis.py)."""

from typing import Annotated, cast

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db_session
from app.api.errors import APIError
from app.db.models import User
from app.domain.clock import today_ist
from app.services.analysis import Analysis, Period, build_analysis

PERIODS = (3, 6, 12)

router = APIRouter(tags=["analysis"])


@router.get("/analysis", response_model=Analysis)
async def analysis(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    user: Annotated[User, Depends(get_current_user)],
    months: Annotated[int, Query(description="How many months to cover: 3, 6 or 12")] = 12,
) -> Analysis:
    if months not in PERIODS:
        raise APIError(422, "invalid_period", "Choose 3, 6 or 12 months.")
    result = await build_analysis(user.id, session, as_of=today_ist(), period=cast(Period, months))
    await session.commit()  # keeps the monthly snapshots written along the way
    return result
