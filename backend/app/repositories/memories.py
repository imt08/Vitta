import uuid
from datetime import date, datetime
from typing import cast

from sqlalchemy import select

from app.db.models import Memory
from app.domain.enums import MemoryKind, MemoryStatus
from app.repositories.base import UserScopedRepository


class MemoryRepository(UserScopedRepository):
    async def get(self, memory_id: uuid.UUID) -> Memory | None:
        statement = select(Memory).where(Memory.id == memory_id, Memory.user_id == self.user_id)
        return cast(Memory | None, await self.session.scalar(statement))

    async def list_active(self, kind: MemoryKind | None = None) -> list[Memory]:
        statement = select(Memory).where(
            Memory.user_id == self.user_id,
            Memory.status == MemoryStatus.ACTIVE,
        )
        if kind is not None:
            statement = statement.where(Memory.kind == kind)
        statement = statement.order_by(Memory.created_at.desc())
        return list((await self.session.scalars(statement)).all())

    async def commitments_due(self, start: date, end: date) -> list[Memory]:
        """Active commitments due between start and end (inclusive), soonest first."""
        statement = (
            select(Memory)
            .where(
                Memory.user_id == self.user_id,
                Memory.kind == MemoryKind.COMMITMENT,
                Memory.status == MemoryStatus.ACTIVE,
                Memory.due_on >= start,
                Memory.due_on <= end,
            )
            .order_by(Memory.due_on)
        )
        return list((await self.session.scalars(statement)).all())

    async def active_by_ids(self, memory_ids: list[uuid.UUID]) -> list[Memory]:
        if not memory_ids:
            return []
        statement = select(Memory).where(
            Memory.user_id == self.user_id,
            Memory.id.in_(memory_ids),
            Memory.status == MemoryStatus.ACTIVE,
        )
        found = {memory.id: memory for memory in (await self.session.scalars(statement)).all()}
        return [found[memory_id] for memory_id in memory_ids if memory_id in found]

    async def touch(self, memory_ids: list[uuid.UUID], referenced_at: datetime) -> None:
        for memory in await self.active_by_ids(memory_ids):
            memory.last_referenced_at = referenced_at

    async def supersede(self, memory_id: uuid.UUID, by_memory_id: uuid.UUID) -> bool:
        memory = await self.get(memory_id)
        replacement = await self.get(by_memory_id)
        if memory is None or replacement is None or memory.status != MemoryStatus.ACTIVE:
            return False
        memory.status = MemoryStatus.SUPERSEDED
        memory.superseded_by_id = replacement.id
        return True

    async def archive(self, memory_id: uuid.UUID) -> bool:
        memory = await self.get(memory_id)
        if memory is None or memory.status != MemoryStatus.ACTIVE:
            return False
        memory.status = MemoryStatus.ARCHIVED
        return True
