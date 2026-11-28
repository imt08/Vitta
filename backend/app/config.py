"""All configuration, in two parts.

`Tuning` is how the product behaves: prompt version, models per profile, memory thresholds,
timeouts. It lives here in code, is reviewed in git, and **cannot be set from the environment**,
so a stale line in an env file can never silently change behaviour.

`Settings` is what differs between machines and deployments: secrets, service URLs, which
environment this is, and the model profile. It comes from environment variables or
backend/.env.local and is validated strictly. An unknown key in the env file is an error, not
something to ignore, and secrets are `SecretStr`, so they never show up in logs or reprs.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

APP_NAME = "Vitta API"
PROMPTS_DIR = Path(__file__).parent / "agent" / "prompts"

ModelProfile = Literal["cheap", "quality"]

# (heavy model, fast model). Every model here is on the OpenAI data-sharing free list
# (250K tokens/day for the large group, 2.5M/day for the small group). See docs/models.md.
# To try another model, add a profile here rather than overriding it from the environment.
MODEL_PROFILES: dict[str, tuple[str, str]] = {
    "cheap": ("gpt-5.4-nano", "gpt-5-nano"),  # both in the 2.5M/day group
    "quality": ("gpt-5.4", "gpt-5.4-mini"),
}


class Tuning(BaseModel):
    """Product behaviour. Change it here, in a commit, never from an env file."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # Selects prompts/system_<version>.md, and is logged on every turn.
    prompt_version: str = "v0.3"
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = Field(1536, gt=0)
    memory_collection: str = "finance_ai_memories_v1"
    memory_top_k: int = Field(5, ge=1, le=50)
    # Cosine similarity at or above which a new memory of the same kind (and same amounts)
    # counts as a repeat of an existing one.
    memory_duplicate_threshold: float = Field(0.85, gt=0.0, le=1.0)
    # One OpenAI request may take this long; the SDK then retries once with back-off.
    llm_timeout_seconds: float = Field(30.0, gt=0)
    llm_max_retries: int = Field(1, ge=0, le=5)
    # A whole agent turn (all model calls and tools) is cut off after this (HTTP 504).
    turn_timeout_seconds: float = Field(60.0, gt=0)

    @field_validator("prompt_version")
    @classmethod
    def prompt_file_exists(cls, value: str) -> str:
        if not (PROMPTS_DIR / f"system_{value}.md").is_file():
            raise ValueError(f"no prompt file prompts/system_{value}.md")
        return value


TUNING = Tuning()


class Settings(BaseSettings):
    """Per-machine and per-deployment values, from env vars or backend/.env.local."""

    model_config = SettingsConfigDict(
        env_file=".env.local",
        env_file_encoding="utf-8",
        # A key in .env.local that isn't a field here is a mistake (a typo, or a setting that
        # now lives in Tuning), so it stops startup instead of being ignored.
        extra="forbid",
        frozen=True,
    )

    env: Literal["development", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    database_url: str = "postgresql+asyncpg://finance_ai:finance_ai@localhost:5432/finance_ai"
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    # "cheap" for development and test runs, "quality" when evaluating the product
    # (docs/models.md). Evals can override it per run with --profile.
    model_profile: ModelProfile = "cheap"
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )
    build_sha: str = "local"
    deployed_at: str | None = None
    # Auth0 (08_api.md, auth verification). The domain is the tenant host, e.g.
    # "vitta.eu.auth0.com"; the audience is the API identifier set up in Auth0.
    auth0_domain: str | None = None
    auth0_audience: str | None = None
    # Users who may see the decision-log inspector in production, matched on email at sync.
    dev_emails: list[str] = Field(default_factory=list)
    # Development only: the user a request resolves to when it carries no Bearer token.
    dev_auth0_id: str = "dev|local"

    @property
    def heavy_model(self) -> str:
        return MODEL_PROFILES[self.model_profile][0]

    @property
    def fast_model(self) -> str:
        return MODEL_PROFILES[self.model_profile][1]

    @field_validator("log_level", mode="before")
    @classmethod
    def uppercase_log_level(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

    @field_validator("openai_api_key", "qdrant_api_key", mode="before")
    @classmethod
    def blank_secret_is_unset(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("auth0_domain", "auth0_audience", mode="before")
    @classmethod
    def blank_is_unset(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("auth0_domain")
    @classmethod
    def bare_host(cls, value: str | None) -> str | None:
        if value is None:
            return None
        host = value.removeprefix("https://").removeprefix("http://").rstrip("/")
        if not host or "/" in host:
            raise ValueError("must be the tenant host, e.g. vitta.eu.auth0.com")
        return host

    @field_validator("dev_emails")
    @classmethod
    def lowercase_emails(cls, value: list[str]) -> list[str]:
        return [email.strip().lower() for email in value if email.strip()]

    @field_validator("database_url")
    @classmethod
    def normalize_database_driver(cls, value: str) -> str:
        if value.startswith("postgresql://"):
            value = value.replace("postgresql://", "postgresql+asyncpg://", 1)
        if not value.startswith(("postgresql+asyncpg://", "sqlite+aiosqlite://")):
            raise ValueError("must be a postgresql:// or sqlite+aiosqlite:// URL")
        return value

    @field_validator("qdrant_url")
    @classmethod
    def http_url(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("must start with http:// or https://")
        return value.rstrip("/")

    @model_validator(mode="after")
    def auth0_settings_come_together(self) -> Self:
        if (self.auth0_domain is None) != (self.auth0_audience is None):
            raise ValueError("set AUTH0_DOMAIN and AUTH0_AUDIENCE together, or neither")
        return self

    @model_validator(mode="after")
    def production_needs_real_services(self) -> Self:
        if self.env != "production":
            return self
        missing = [
            name.upper()
            for name in (
                "database_url",
                "qdrant_url",
                "openai_api_key",
                "cors_origins",
                "auth0_domain",
                "auth0_audience",
            )
            if name not in self.model_fields_set or getattr(self, name) is None
        ]
        if missing:
            raise ValueError(f"ENV=production needs these set explicitly: {', '.join(missing)}")
        return self

    def openai_key(self) -> str | None:
        return self.openai_api_key.get_secret_value() if self.openai_api_key else None

    def qdrant_key(self) -> str | None:
        return self.qdrant_api_key.get_secret_value() if self.qdrant_api_key else None


MOVED_TO_CODE = "now lives in code (app/config.py, Tuning); delete it from the env file"
_PROFILE_HINT = "was removed; pick MODEL_PROFILE, or add a profile to MODEL_PROFILES in code"
REMOVED_ENV_KEYS = {
    "AGENT_MODEL": _PROFILE_HINT,
    "AGENT_FAST_MODEL": _PROFILE_HINT,
    "APP_NAME": "is fixed in code (app/config.py, APP_NAME); delete it from the env file",
}


class ConfigError(RuntimeError):
    """Raised at startup when the environment is invalid. Never includes the values."""


def load_settings(**overrides: object) -> Settings:
    """Settings from the environment, with any errors reported by name only.

    Pydantic's own error text includes the offending input, which could be a secret, so it's
    replaced with the variable name and the reason.
    """
    try:
        return Settings(**overrides)  # type: ignore[arg-type]
    except ValidationError as exc:
        lines = []
        for error in exc.errors():
            name = ".".join(str(part) for part in error["loc"]).upper() or "SETTINGS"
            if error["type"] == "extra_forbidden":
                if name.lower() in Tuning.model_fields:
                    reason = MOVED_TO_CODE
                elif name in REMOVED_ENV_KEYS:
                    reason = REMOVED_ENV_KEYS[name]
                else:
                    reason = "is not a known setting; delete it or fix the name"
            else:
                reason = error["msg"]
            lines.append(f"  {name}: {reason}")
        raise ConfigError("Invalid configuration:\n" + "\n".join(lines)) from None


@lru_cache
def get_settings() -> Settings:
    return load_settings()
