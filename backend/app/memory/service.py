import re
import uuid
from dataclasses import dataclass
from datetime import date

import httpx
import openai
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.grounding import amounts_in_text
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


# Embedding or vector-store failures: fall back instead of failing the turn.
EMBEDDING_ERRORS = (httpx.HTTPError, openai.OpenAIError, RuntimeError, ValueError)


@dataclass(frozen=True)
class MemoryWriteResult:
    memory: Memory
    relation: str  # "new" | "duplicate" | "supersede"
    superseded_id: uuid.UUID | None = None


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
        duplicate_threshold: float = 0.85,
    ) -> None:
        self.session = session
        self.user_id = user_id
        self.model = model
        self.vector_store = vector_store
        self.duplicate_threshold = duplicate_threshold
        self.repository = MemoryRepository(session, user_id)

    async def search(self, query: str, limit: int = 5) -> list[MemorySearchResult]:
        active = await self.repository.list_active()
        if not active:
            return []

        try:
            vector = await self.model.embed(query)
            # Superseded and archived memories keep their vectors, so over-fetch, then keep
            # only active ones.
            matches = await self.vector_store.search(self.user_id, vector, limit * 3)
            memories = await self.repository.active_by_ids([match.memory_id for match in matches])
            score_by_id = {match.memory_id: match.score for match in matches}
            results = [
                MemorySearchResult(memory, score_by_id[memory.id])
                for memory in memories
                if memory.id in score_by_id
            ][:limit]
        except EMBEDDING_ERRORS:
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
        supersedes: uuid.UUID | None = None,
        due_on: date | None = None,
    ) -> MemoryWriteResult:
        """Write a memory, unless it repeats one the user already has.

        `supersedes` names an existing memory this one replaces (the user changed their mind).
        It's honoured only if that memory is this user's and still active.
        """
        content = content.strip()
        replaced = await self.repository.get(supersedes) if supersedes else None
        if replaced is not None and replaced.status != MemoryStatus.ACTIVE:
            replaced = None

        if replaced is None:
            exact = next(
                (
                    memory
                    for memory in await self.repository.list_active(kind)
                    if memory.content.casefold() == content.casefold()
                ),
                None,
            )
            if exact is not None:
                return await self._touch_duplicate(exact, due_on)

        vector: list[float] | None
        try:
            vector = await self.model.embed(content)
        except EMBEDDING_ERRORS:
            vector = None

        if vector is not None:
            similar = await self._similar_memory(kind, content, vector)
            # A "replacement" that says the same thing as the memory it replaces (same
            # meaning, amounts and dates) is a repeat, not a change of mind.
            if similar is not None and (replaced is None or similar.id == replaced.id):
                return await self._touch_duplicate(similar, due_on)

        memory = Memory(
            user_id=self.user_id,
            kind=kind,
            content=content,
            source_message_id=source_message_id,
            confidence=confidence,
            status=MemoryStatus.ACTIVE,
            embedding_status=EmbeddingStatus.PENDING,
            due_on=due_on,
        )
        self.session.add(memory)
        await self.session.flush()
        if replaced is not None:
            await self.repository.supersede(replaced.id, memory.id)
        await self.session.commit()

        if vector is None:
            memory.embedding_status = EmbeddingStatus.FAILED
        else:
            try:
                memory.qdrant_point_id = await self.vector_store.upsert(
                    memory.id, self.user_id, vector
                )
                memory.embedding_status = EmbeddingStatus.READY
            except EMBEDDING_ERRORS:
                memory.embedding_status = EmbeddingStatus.FAILED
        await self.session.commit()
        if replaced is not None:
            return MemoryWriteResult(memory, "supersede", replaced.id)
        return MemoryWriteResult(memory, "new")

    async def complete(self, memory_id: uuid.UUID) -> Memory | None:
        """Archive a commitment the user says is done. None if it isn't theirs or not active."""
        memory = await self.repository.get(memory_id)
        if memory is None or memory.kind != MemoryKind.COMMITMENT:
            return None
        if not await self.repository.archive(memory_id):
            return None
        await self.session.commit()
        return memory

    async def _touch_duplicate(self, memory: Memory, due_on: date | None) -> MemoryWriteResult:
        memory.last_referenced_at = utc_now()
        if memory.due_on is None and due_on is not None:
            memory.due_on = due_on  # the repeat named a date the original didn't
        await self.session.commit()
        return MemoryWriteResult(memory, "duplicate")

    async def _similar_memory(
        self, kind: MemoryKind, content: str, vector: list[float]
    ) -> Memory | None:
        """An active memory of the same kind that says the same thing in other words.

        Memories naming different amounts or dates are never duplicates, however similar the
        wording: "₹1,00,000 buffer" must not be swallowed by "₹50,000 buffer".
        """
        try:
            matches = await self.vector_store.search(self.user_id, vector, 3)
        except EMBEDDING_ERRORS:
            return None
        scores = {match.memory_id: match.score for match in matches}
        facts = _facts(content)
        for memory in await self.repository.active_by_ids(list(scores)):
            if (
                memory.kind == kind
                and scores[memory.id] >= self.duplicate_threshold
                and _facts(memory.content) == facts
            ):
                return memory
        return None


_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")


def _facts(text: str) -> tuple[frozenset[int], frozenset[str]]:
    """The rupee amounts and ISO dates a memory states. Different facts: never a duplicate."""
    amounts = frozenset(paise for _, paise in amounts_in_text(text))
    return amounts, frozenset(_ISO_DATE.findall(text))
