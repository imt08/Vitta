from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import APIError
from app.db.models import User


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    async for session in request.app.state.database.session():
        yield session


async def get_current_user(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    x_dev_auth0_id: Annotated[str | None, Header()] = None,
) -> User:
    settings = request.app.state.settings
    if settings.env != "development":
        raise APIError(
            501,
            "auth_not_configured",
            "Auth0 verification must be configured before using this deployment.",
        )
    auth0_id = x_dev_auth0_id or settings.dev_auth0_id
    user = await session.scalar(select(User).where(User.auth0_id == auth0_id))
    if user is None:
        raise APIError(
            401,
            "user_not_synced",
            "The development user has not been seeded yet.",
            {"auth0_id": auth0_id},
        )
    return user
