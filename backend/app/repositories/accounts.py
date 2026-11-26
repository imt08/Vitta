import uuid
from typing import cast

from sqlalchemy import select

from app.db.models import Account
from app.repositories.base import UserScopedRepository


class AccountRepository(UserScopedRepository):
    async def get(self, account_id: uuid.UUID) -> Account | None:
        statement = select(Account).where(
            Account.id == account_id,
            Account.user_id == self.user_id,
        )
        return cast(Account | None, await self.session.scalar(statement))

    async def list(self) -> list[Account]:
        statement = select(Account).where(Account.user_id == self.user_id).order_by(Account.name)
        return list((await self.session.scalars(statement)).all())
