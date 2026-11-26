import re
import uuid
from dataclasses import dataclass

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.model import AgentModel
from app.db.base import utc_now
from app.db.models import Memory
from app.domain.enums import EmbeddingStatus, MemoryKind, MemoryStatus
from app.memory.vector_store import MemoryVectorStore
from app.repositories.memories import MemoryRepository


@dataclass(frozen=True)
class MemorySearchResult:
    memory: Memory
    score: float


@dataclass(frozen=True)
class MemoryWriteResult:
    memory: Memory
    relation: str


def _tokens(value: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", value.lower()))


def _lexical_score(query: str, content: str) -> float:
    query_tokens = _tokens(query)
    content_tokens = _tokens(content)
    if not query_tokens or not content_tokens:
        return 0.0
    return len(query_tokens & content_tokens) / len(query_tokens | content_tokens)


class MemoryService:
    def __init__(
        self,
        session: AsyncSession,
        user_id: uuid.UUID,
        model: AgentModel,
        vector_store: MemoryVectorStore,
    ) -> None:
        self.session = session
        self.user_id = user_id
        self.model = model
        self.vector_store = vector_store
        self.repository = MemoryRepository(session, user_id)

    async def search(self, query: str, limit: int = 5) -> list[MemorySearchResult]:
        active = await self.repository.list_active()
        if not active:
            return []

        try:
            vector = await self.model.embed(query)
            matches = await self.vector_store.search(self.user_id, vector, limit)
            memories = await self.repository.active_by_ids([match.memory_id for match in matches])
            score_by_id = {match.memory_id: match.score for match in matches}
            results = [
                MemorySearchResult(memory, score_by_id[memory.id])
                for memory in memories
                if memory.id in score_by_id
            ]
        except (httpx.HTTPError, RuntimeError, ValueError):
            scored = [
                MemorySearchResult(memory, _lexical_score(query, memory.content))
                for memory in active
            ]
            results = sorted(scored, key=lambda item: item.score, reverse=True)[:limit]

        if results:
            await self.repository.touch([item.memory.id for item in results], utc_now())
            await self.session.commit()
        return results

    async def write(
        self,
        kind: MemoryKind,
        content: str,
        confidence: float,
        source_message_id: uuid.UUID | None,
    ) -> MemoryWriteResult:
        existing = await self.repository.list_active(kind)
        duplicate = next(
            (
                memory
                for memory in existing
                if memory.content.casefold().strip() == content.casefold().strip()
            ),
            None,
        )
        if duplicate is not None:
            duplicate.last_referenced_at = utc_now()
            await self.session.commit()
            return MemoryWriteResult(duplicate, "duplicate")

        memory = Memory(
            user_id=self.user_id,
            kind=kind,
            content=content.strip(),
            source_message_id=source_message_id,
            confidence=confidence,
            status=MemoryStatus.ACTIVE,
            embedding_status=EmbeddingStatus.PENDING,
        )
        self.session.add(memory)
        await self.session.commit()

        try:
            vector = await self.model.embed(memory.content)
            memory.qdrant_point_id = await self.vector_store.upsert(memory.id, self.user_id, vector)
            memory.embedding_status = EmbeddingStatus.READY
        except (httpx.HTTPError, RuntimeError, ValueError):
            memory.embedding_status = EmbeddingStatus.FAILED
        await self.session.commit()
        return MemoryWriteResult(memory, "new")
