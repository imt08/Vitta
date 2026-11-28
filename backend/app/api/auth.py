"""Account endpoints: POST /auth/sync after sign-in, and GET /me (08_api.md)."""

import hashlib
from datetime import datetime
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    AuthContext,
    can_inspect,
    get_auth_context,
    get_current_user,
    get_db_session,
)
from app.api.errors import APIError
from app.auth.tokens import AuthProviderError, TokenVerifier
from app.db.models import User
from app.seed.profiles import PROFILES
from app.seed.service import seed_user

router = APIRouter(tags=["auth"])


class AccountResponse(BaseModel):
    user_id: str
    email: str
    name: str | None
    seeded: bool
    seeded_at: datetime | None
    # Whether the frontend should show the decision-log inspector.
    is_dev: bool


def persona_for(auth0_id: str) -> str:
    """A stable persona per account: looks random across users, same on every sync."""
    codes = sorted(PROFILES)
    digest = hashlib.sha256(auth0_id.encode("utf-8")).digest()
    return codes[int.from_bytes(digest[:4], "big") % len(codes)]


def _account(request: Request, user: User) -> AccountResponse:
    return AccountResponse(
        user_id=str(user.id),
        email=user.email,
        name=user.name,
        seeded=user.seeded_at is not None,
        seeded_at=user.seeded_at,
        is_dev=can_inspect(request, user),
    )


async def _identity(request: Request, auth: AuthContext) -> tuple[str, str | None]:
    """Email and name for a new account: from the token if present, else Auth0 /userinfo."""
    email, name = auth.claims.email, auth.claims.name
    if auth.token is None:
        # Development path: no token, so make up a stable local identity.
        slug = "".join(c if c.isalnum() else "-" for c in auth.claims.sub).strip("-")
        return email or f"{slug}@dev.local", name or "Local developer"
    if email is None:
        verifier: TokenVerifier = request.app.state.token_verifier
        try:
            info = await verifier.userinfo(auth.token)
        except AuthProviderError as exc:
            raise APIError(
                503, "auth_unavailable", "Sign-in is temporarily unavailable. Please try again."
            ) from exc
        found_email, found_name = info.get("email"), info.get("name")
        email = found_email if isinstance(found_email, str) else None
        name = name or (found_name if isinstance(found_name, str) else None)
    if not email:
        raise APIError(
            400, "email_required", "Your sign-in didn't share an email address, which we need."
        )
    return email, name


async def _find(session: AsyncSession, auth0_id: str) -> User | None:
    return cast(User | None, await session.scalar(select(User).where(User.auth0_id == auth0_id)))


@router.post("/auth/sync", response_model=AccountResponse)
async def sync_account(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    auth: Annotated[AuthContext, Depends(get_auth_context)],
) -> AccountResponse:
    """Idempotent: creates the account on first sign-in and seeds its demo finances."""
    dev_emails = request.app.state.settings.dev_emails
    user = await _find(session, auth.claims.sub)
    if user is None:
        email, name = await _identity(request, auth)
        email = email.strip().lower()
        user = User(auth0_id=auth.claims.sub, email=email, name=name, is_dev=email in dev_emails)
        session.add(user)
        try:
            await session.flush()
        except IntegrityError:
            # Either a concurrent sync for the same account won the race, or this email
            # already belongs to another sign-in method.
            await session.rollback()
            user = await _find(session, auth.claims.sub)
            if user is None:
                raise APIError(
                    409,
                    "email_in_use",
                    "This email is already linked to a different sign-in. Use that one.",
                ) from None
    else:
        # DEV_EMAILS changes take effect at the next sign-in.
        user.is_dev = user.email in dev_emails

    if user.seeded_at is None:
        await seed_user(session, user.id, persona_for(user.auth0_id), seed=user.auth0_id)
    await session.commit()
    await session.refresh(user)
    return _account(request, user)


@router.get("/me", response_model=AccountResponse)
async def me(request: Request, user: Annotated[User, Depends(get_current_user)]) -> AccountResponse:
    return _account(request, user)
