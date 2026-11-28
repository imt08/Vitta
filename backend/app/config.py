from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# (heavy model, fast model). Every model here is on the OpenAI data-sharing free list
# (250K tokens/day for the large group, 2.5M/day for the small group). See docs/models.md.
MODEL_PROFILES: dict[str, tuple[str, str]] = {
    "cheap": ("gpt-5.4-nano", "gpt-5-nano"),  # both in the 2.5M/day group
    "quality": ("gpt-5.4", "gpt-5.4-mini"),
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env.local",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Vitta API"
    env: str = "development"
    log_level: str = "INFO"
    database_url: str = "postgresql+asyncpg://finance_ai:finance_ai@localhost:5432/finance_ai"
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str | None = None
    build_sha: str = "local"
    deployed_at: str | None = None
    prompt_version: str = "v0.1"
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )
    openai_api_key: str | None = None
    # See docs/models.md. "cheap" for development and test runs, "quality" when evaluating the
    # product. AGENT_MODEL / AGENT_FAST_MODEL override the profile's choice if set.
    model_profile: Literal["cheap", "quality"] = "cheap"
    agent_model: str | None = None
    agent_fast_model: str | None = None
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536
    memory_collection: str = "finance_ai_memories_v1"
    memory_top_k: int = 5
    # Cosine similarity at or above which a new memory of the same kind (and same amounts)
    # counts as a repeat of an existing one.
    memory_duplicate_threshold: float = 0.85
    # One OpenAI request may take this long; the SDK then retries once with back-off.
    llm_timeout_seconds: float = 30.0
    llm_max_retries: int = 1
    # A whole agent turn (all model calls and tools) is cut off after this (HTTP 504).
    turn_timeout_seconds: float = 60.0
    dev_auth0_id: str = "dev|local"

    @property
    def heavy_model(self) -> str:
        return self.agent_model or MODEL_PROFILES[self.model_profile][0]

    @property
    def fast_model(self) -> str:
        return self.agent_fast_model or MODEL_PROFILES[self.model_profile][1]

    @field_validator("database_url")
    @classmethod
    def normalize_database_driver(cls, value: str) -> str:
        if value.startswith("postgresql://"):
            return value.replace("postgresql://", "postgresql+asyncpg://", 1)
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
