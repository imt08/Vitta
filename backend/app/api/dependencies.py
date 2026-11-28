from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import APIError
from app.auth.tokens import AuthProviderError, InvalidTokenError, TokenClaims, TokenVerifier
from app.db.models import User


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    async for session in request.app.state.database.session():
        yield session


@dataclass(frozen=True)
class AuthContext:
    claims: TokenClaims
    # The raw access token, kept only to ask Auth0 for the user's email at sync. None on the
    # development path, where there is no token.
    token: str | None


def _bearer(authorization: str | None) -> str | None:
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise APIError(401, "invalid_token", "The Authorization header must be a Bearer token.")
    return token.strip()


async def get_auth_context(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
    x_dev_auth0_id: Annotated[str | None, Header()] = None,
) -> AuthContext:
    """Who is calling: a verified Auth0 token, or (development only) the dev user.

    A request that carries a Bearer token is always verified, in every environment. Without
    one, development resolves to DEV_AUTH0_ID (or the X-Dev-Auth0-Id header) and production
    refuses.
    """
    settings = request.app.state.settings
    token = _bearer(authorization)
    if token is None:
        if settings.env == "development":
            return AuthContext(TokenClaims(sub=x_dev_auth0_id or settings.dev_auth0_id), None)
        raise APIError(401, "missing_token", "Please sign in.")

    verifier: TokenVerifier | None = request.app.state.token_verifier
    if verifier is None:
        raise APIError(501, "auth_not_configured", "Sign-in isn't configured on this server yet.")
    try:
        claims = await verifier.verify(token)
    except InvalidTokenError as exc:
        raise APIError(
            401,
            "invalid_token",
            "Your sign-in has expired or isn't valid. Please sign in again.",
            {"reason": str(exc)},
        ) from exc
    except AuthProviderError as exc:
        raise APIError(
            503, "auth_unavailable", "Sign-in is temporarily unavailable. Please try again."
        ) from exc
    return AuthContext(claims, token)


async def get_current_user(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    auth: Annotated[AuthContext, Depends(get_auth_context)],
) -> User:
    user = await session.scalar(select(User).where(User.auth0_id == auth.claims.sub))
    if user is None:
        raise APIError(
            401,
            "user_not_synced",
            "Your account isn't set up yet. Call POST /v1/auth/sync after signing in.",
        )
    return user


def can_inspect(request: Request, user: User) -> bool:
    """Everyone locally; in production only users matched by DEV_EMAILS."""
    return bool(request.app.state.settings.env == "development" or user.is_dev)


async def require_dev(request: Request, user: Annotated[User, Depends(get_current_user)]) -> User:
    if not can_inspect(request, user):
        raise APIError(403, "dev_only", "The decision-log inspector is for developers only.")
    return user
