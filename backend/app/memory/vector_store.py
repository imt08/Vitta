import asyncio
import uuid
from dataclasses import dataclass
from typing import Protocol

import httpx


@dataclass(frozen=True)
class VectorMatch:
    memory_id: uuid.UUID
    score: float


class MemoryVectorStore(Protocol):
    async def upsert(
        self,
        memory_id: uuid.UUID,
        user_id: uuid.UUID,
        vector: list[float],
    ) -> str: ...

    async def search(
        self,
        user_id: uuid.UUID,
        vector: list[float],
        limit: int,
    ) -> list[VectorMatch]: ...


class QdrantMemoryStore:
    def __init__(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        collection: str,
        dimensions: int,
    ) -> None:
        self.client = client
        self.base_url = base_url.rstrip("/")
        self.collection = collection
        self.dimensions = dimensions
        self._ready = False
        self._lock = asyncio.Lock()

    async def ensure_collection(self) -> None:
        if self._ready:
            return
        async with self._lock:
            if self._ready:
                return
            url = f"{self.base_url}/collections/{self.collection}"
            response = await self.client.get(url)
            if response.status_code == 404:
                response = await self.client.put(
                    url,
                    json={"vectors": {"size": self.dimensions, "distance": "Cosine"}},
                )
            response.raise_for_status()
            self._ready = True

    async def upsert(
        self,
        memory_id: uuid.UUID,
        user_id: uuid.UUID,
        vector: list[float],
    ) -> str:
        await self.ensure_collection()
        point_id = str(memory_id)
        response = await self.client.put(
            f"{self.base_url}/collections/{self.collection}/points",
            params={"wait": "true"},
            json={
                "points": [
                    {
                        "id": point_id,
                        "vector": vector,
                        "payload": {"memory_id": point_id, "user_id": str(user_id)},
                    }
                ]
            },
        )
        response.raise_for_status()
        return point_id

    async def search(
        self,
        user_id: uuid.UUID,
        vector: list[float],
        limit: int,
    ) -> list[VectorMatch]:
        await self.ensure_collection()
        response = await self.client.post(
            f"{self.base_url}/collections/{self.collection}/points/query",
            json={
                "query": vector,
                "filter": {"must": [{"key": "user_id", "match": {"value": str(user_id)}}]},
                "limit": limit,
                "with_payload": True,
            },
        )
        response.raise_for_status()
        points = response.json().get("result", {}).get("points", [])
        matches: list[VectorMatch] = []
        for point in points:
            payload = point.get("payload") or {}
            raw_id = payload.get("memory_id", point.get("id"))
            try:
                matches.append(VectorMatch(uuid.UUID(str(raw_id)), float(point["score"])))
            except (ValueError, TypeError, KeyError):
                continue
        return matches
