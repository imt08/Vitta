from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env.local",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Finance AI API"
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
    agent_model: str = "gpt-5.5"
    agent_fast_model: str = "gpt-5-mini"
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536
    memory_collection: str = "finance_ai_memories_v1"
    memory_top_k: int = 5
    dev_auth0_id: str = "dev|local"

    @field_validator("database_url")
    @classmethod
    def normalize_database_driver(cls, value: str) -> str:
        if value.startswith("postgresql://"):
            return value.replace("postgresql://", "postgresql+asyncpg://", 1)
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
