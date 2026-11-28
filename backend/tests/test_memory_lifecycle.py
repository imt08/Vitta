"""MemoryService: supersede, complete, and meaning-based duplicates (04_memory.md phase 3)."""

import uuid
from collections.abc import AsyncIterator
from typing import cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.agent.model import AgentModel, fill_missing_commitment, fill_missing_completions
from app.agent.schemas import MemoryCandidate, MemoryExtraction
from app.db.base import Base
from app.db.models import User
from app.domain.enums import MemoryKind, MemoryStatus
from app.memory.service import MemoryService
from app.memory.vector_store import VectorMatch


class TopicEmbedder:
    """Embeds by topic keyword, so 'similar meaning' is controllable in tests."""

    TOPICS = ("buffer", "house", "swiggy")

    async def embed(self, text: str) -> list[float]:
        lowered = text.lower()
        vector = [1.0 if topic in lowered else 0.0 for topic in self.TOPICS]
        return vector if any(vector) else [0.0, 0.0, 0.0001]


class CosineStore:
    def __init__(self) -> None:
        self.points: dict[uuid.UUID, tuple[uuid.UUID, list[float]]] = {}

    async def upsert(self, memory_id: uuid.UUID, user_id: uuid.UUID, vector: list[float]) -> str:
        self.points[memory_id] = (user_id, vector)
        return str(memory_id)

    async def search(
        self, user_id: uuid.UUID, vector: list[float], limit: int
    ) -> list[VectorMatch]:
        def cosine(a: list[float], b: list[float]) -> float:
            dot = sum(x * y for x, y in zip(a, b, strict=True))
            norm = (sum(x * x for x in a) * sum(y * y for y in b)) ** 0.5
            return dot / norm if norm else 0.0

        matches = [
            VectorMatch(memory_id, cosine(stored, vector))
            for memory_id, (owner, stored) in self.points.items()
            if owner == user_id
        ]
        return sorted(matches, key=lambda m: m.score, reverse=True)[:limit]


@pytest.fixture
async def services() -> AsyncIterator[tuple[AsyncSession, MemoryService, MemoryService]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        user = User(auth0_id="dev|mem", email="mem@example.com")
        other = User(auth0_id="dev|mem-other", email="mem-other@example.com")
        session.add_all([user, other])
        await session.flush()
        model = cast(AgentModel, TopicEmbedder())
        store = CosineStore()
        yield (
            session,
            MemoryService(session, user.id, model, store),
            MemoryService(session, other.id, model, store),
        )
    await engine.dispose()


async def test_supersede_replaces_the_old_memory(
    services: tuple[AsyncSession, MemoryService, MemoryService],
) -> None:
    _, mine, _ = services
    old = await mine.write(MemoryKind.PREFERENCE, "Keep a ₹50,000 buffer", 0.9, None)
    new = await mine.write(
        MemoryKind.PREFERENCE, "Keep a ₹1,00,000 buffer", 0.9, None, supersedes=old.memory.id
    )

    assert new.relation == "supersede"
    assert new.superseded_id == old.memory.id
    assert old.memory.status == MemoryStatus.SUPERSEDED
    assert old.memory.superseded_by_id == new.memory.id
    assert [r.memory.id for r in await mine.search("buffer")] == [new.memory.id]


async def test_cannot_supersede_another_users_memory(
    services: tuple[AsyncSession, MemoryService, MemoryService],
) -> None:
    _, mine, theirs = services
    their_memory = await theirs.write(MemoryKind.PREFERENCE, "Keep a ₹50,000 buffer", 0.9, None)
    result = await mine.write(
        MemoryKind.PREFERENCE,
        "Keep a ₹1,00,000 buffer",
        0.9,
        None,
        supersedes=their_memory.memory.id,
    )
    assert result.relation == "new"
    assert their_memory.memory.status == MemoryStatus.ACTIVE


async def test_same_meaning_in_other_words_is_a_duplicate(
    services: tuple[AsyncSession, MemoryService, MemoryService],
) -> None:
    _, mine, _ = services
    first = await mine.write(MemoryKind.COMMITMENT, "Move ₹30,000 to the house fund", 0.9, None)
    again = await mine.write(
        MemoryKind.COMMITMENT, "Transfer ₹30,000 into my house savings", 0.9, None
    )
    assert again.relation == "duplicate"
    assert again.memory.id == first.memory.id


async def test_similar_wording_with_different_amounts_is_not_a_duplicate(
    services: tuple[AsyncSession, MemoryService, MemoryService],
) -> None:
    _, mine, _ = services
    await mine.write(MemoryKind.PREFERENCE, "Keep a ₹50,000 buffer", 0.9, None)
    other = await mine.write(MemoryKind.PREFERENCE, "Keep a ₹1,00,000 buffer", 0.9, None)
    assert other.relation == "new"


async def test_same_topic_different_kind_is_not_a_duplicate(
    services: tuple[AsyncSession, MemoryService, MemoryService],
) -> None:
    _, mine, _ = services
    await mine.write(MemoryKind.PATTERN, "Orders Swiggy most weekends", 0.8, None)
    preference = await mine.write(MemoryKind.PREFERENCE, "Doesn't want Swiggy nagging", 0.9, None)
    assert preference.relation == "new"


async def test_complete_archives_only_this_users_commitments(
    services: tuple[AsyncSession, MemoryService, MemoryService],
) -> None:
    _, mine, theirs = services
    commitment = await mine.write(MemoryKind.COMMITMENT, "Move ₹30,000 to house fund", 0.9, None)
    preference = await mine.write(MemoryKind.PREFERENCE, "Keep a ₹50,000 buffer", 0.9, None)

    assert await theirs.complete(commitment.memory.id) is None
    assert await mine.complete(preference.memory.id) is None
    archived = await mine.complete(commitment.memory.id)

    assert archived is not None and archived.status == MemoryStatus.ARCHIVED
    assert preference.memory.status == MemoryStatus.ACTIVE
    assert await mine.complete(commitment.memory.id) is None  # already archived


async def test_a_replacement_that_says_the_same_thing_is_a_repeat(
    services: tuple[AsyncSession, MemoryService, MemoryService],
) -> None:
    # Seen on the real model: the same plan, reworded, marked as superseding the original.
    _, mine, _ = services
    first = await mine.write(
        MemoryKind.COMMITMENT, "Plans to put ₹30,000 into the house fund on 2026-12-25", 0.9, None
    )
    again = await mine.write(
        MemoryKind.COMMITMENT,
        "Will contribute ₹30,000 to my house fund on 2026-12-25",
        0.9,
        None,
        supersedes=first.memory.id,
    )
    assert again.relation == "duplicate"
    assert first.memory.status == MemoryStatus.ACTIVE


async def test_a_changed_date_still_supersedes(
    services: tuple[AsyncSession, MemoryService, MemoryService],
) -> None:
    _, mine, _ = services
    first = await mine.write(
        MemoryKind.COMMITMENT, "Put ₹30,000 into the house fund on 2026-12-25", 0.9, None
    )
    moved = await mine.write(
        MemoryKind.COMMITMENT,
        "Put ₹30,000 into the house fund on 2026-12-28",
        0.9,
        None,
        supersedes=first.memory.id,
    )
    assert moved.relation == "supersede"
    assert first.memory.status == MemoryStatus.SUPERSEDED


def test_a_plainly_stated_completion_is_filled_in_when_the_model_misses_it() -> None:
    commitment = {
        "id": "c-1",
        "kind": "commitment",
        "content": "Plans to put ₹30,000 into the house fund on 2026-12-25",
    }
    missed = MemoryExtraction(
        candidates=[
            MemoryCandidate(
                kind=MemoryKind.COMMITMENT,
                content="Transferred ₹30,000 to the house fund",
                confidence=0.8,
            )
        ]
    )
    filled = fill_missing_completions(
        missed, "Done! I've transferred the ₹30,000 to my house fund.", [commitment]
    )
    assert filled.completed_memory_ids == ["c-1"]
    assert filled.candidates == []


def test_completion_is_not_invented() -> None:
    commitment = {"id": "c-1", "kind": "commitment", "content": "Put ₹30,000 into the house fund"}
    nothing = MemoryExtraction()
    # No "done" phrasing, or a done phrasing about something else: leave it alone.
    assert fill_missing_completions(nothing, "Is the house fund on track?", [commitment]) == nothing
    assert fill_missing_completions(nothing, "I paid the electricity bill", [commitment]) == nothing


@pytest.mark.parametrize(
    "message",
    [
        "I'm going to put ₹30,000 into my house fund on the 25th.",
        "Got it. Remind me to actually transfer the ₹30,000 to my house fund on the 25th.",
    ],
)
def test_a_plainly_stated_commitment_is_kept_when_the_model_misses_it(message: str) -> None:
    kept = fill_missing_commitment(MemoryExtraction(), message)
    assert [(c.kind, c.content) for c in kept.candidates] == [(MemoryKind.COMMITMENT, message)]


@pytest.mark.parametrize(
    "message",
    [
        "If I buy it, I'll have less left for the trip.",
        "Should I buy the MacBook?",
        "Where did my money go?",
    ],
)
def test_commitments_are_not_invented(message: str) -> None:
    assert fill_missing_commitment(MemoryExtraction(), message) == MemoryExtraction()


def test_an_extracted_commitment_is_not_doubled() -> None:
    extracted = MemoryExtraction(
        candidates=[
            MemoryCandidate(kind=MemoryKind.COMMITMENT, content="Transfer ₹30,000", confidence=0.9)
        ]
    )
    assert fill_missing_commitment(extracted, "I'm going to transfer ₹30,000") == extracted
