"""`search_memories`: lets the agent look things up in memory when it suspects they're relevant.

`retrieve_context` already loads the top memories for the user's message. This tool is for
when the planner wants a different angle ("what did they commit to about the house fund?").
It needs the turn's MemoryService (embeddings and vector store), so it's built per turn
rather than living in the static FINANCE_TOOLS registry.
"""

import uuid
from datetime import datetime

from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import MemoryKind
from app.memory.service import MemoryService
from app.tools.registry import ToolDefinition
from app.tools.schemas import ToolModel


class SearchMemoriesInput(ToolModel):
    query: str = Field(min_length=2, max_length=200, description="What to look for, in words.")
    k: int = Field(default=5, ge=1, le=10)
    kind: MemoryKind | None = Field(
        default=None, description="Only this kind: commitment, preference, pattern, context."
    )


class MemoryView(ToolModel):
    memory_id: uuid.UUID
    kind: str
    content: str
    similarity: float
    created_at: datetime


def search_memories_tool(memories: MemoryService) -> ToolDefinition:
    async def handler(
        user_id: uuid.UUID, query: SearchMemoriesInput, _session: AsyncSession
    ) -> list[MemoryView]:
        if user_id != memories.user_id:  # Defensive: the service is already user-scoped.
            raise ValueError("memory search is scoped to another user")
        # Over-fetch when filtering by kind so the filter doesn't starve the result.
        found = await memories.search(query.query, query.k * 3 if query.kind else query.k)
        if query.kind is not None:
            found = [item for item in found if item.memory.kind == query.kind]
        return [
            MemoryView(
                memory_id=item.memory.id,
                kind=item.memory.kind.value,
                content=item.memory.content,
                similarity=round(item.score, 4),
                created_at=item.memory.created_at,
            )
            for item in found[: query.k]
        ]

    return ToolDefinition(
        "search_memories",
        "Search what the user has told you before (commitments, preferences, patterns, "
        "context) by meaning. Use when something relevant may be in memory but isn't in the "
        "context you were given.",
        SearchMemoriesInput,
        handler,
    )


def turn_tools(
    finance_tools: dict[str, ToolDefinition], memories: MemoryService
) -> dict[str, ToolDefinition]:
    """Every tool the agent can use this turn."""
    memory_tool = search_memories_tool(memories)
    return {**finance_tools, memory_tool.name: memory_tool}
