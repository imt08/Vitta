import uuid

from sqlalchemy.ext.asyncio import AsyncSession


class UserScopedRepository:
    """Repository base that requires the authenticated tenant at construction time."""

    def __init__(self, session: AsyncSession, user_id: uuid.UUID) -> None:
        self.session = session
        self.user_id = user_id
