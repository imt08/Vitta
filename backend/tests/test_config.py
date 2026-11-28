from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import MODEL_PROFILES, TUNING, ConfigError, Settings, Tuning, load_settings


def test_cheap_profile_is_the_default() -> None:
    settings = Settings(_env_file=None)
    assert settings.model_profile == "cheap"
    assert (settings.heavy_model, settings.fast_model) == MODEL_PROFILES["cheap"]


def test_quality_profile() -> None:
    quality = Settings(_env_file=None, model_profile="quality")
    assert (quality.heavy_model, quality.fast_model) == ("gpt-5.4", "gpt-5.4-mini")


def test_tuning_keys_in_the_env_file_stop_startup(tmp_path: Path) -> None:
    """The PROMPT_VERSION=v0.1 trap: a behaviour setting in an env file must fail loudly."""
    env_file = tmp_path / ".env.local"
    env_file.write_text("PROMPT_VERSION=v0.1\nAGENT_MODELL=gpt-5.2\n", encoding="utf-8")
    with pytest.raises(ConfigError) as caught:
        load_settings(_env_file=env_file)
    message = str(caught.value)
    assert "PROMPT_VERSION: now lives in code" in message
    assert "AGENT_MODELL: is not a known setting" in message


def test_config_errors_never_echo_values(tmp_path: Path) -> None:
    env_file = tmp_path / ".env.local"
    env_file.write_text("OPENAI_API_KEY=sk-secret-value\nENV=staging\n", encoding="utf-8")
    with pytest.raises(ConfigError) as caught:
        load_settings(_env_file=env_file)
    assert "ENV:" in str(caught.value)
    assert "sk-secret-value" not in str(caught.value)
    assert "staging" not in str(caught.value)


def test_secrets_are_hidden_and_blank_means_unset() -> None:
    settings = Settings(_env_file=None, openai_api_key="sk-secret-value")
    assert "sk-secret-value" not in repr(settings)
    assert settings.openai_key() == "sk-secret-value"
    assert Settings(_env_file=None, openai_api_key="  ").openai_key() is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("database_url", "mysql://localhost/db"),
        ("qdrant_url", "localhost:6333"),
        ("log_level", "LOUD"),
        ("model_profile", "premium"),
    ],
)
def test_invalid_values_are_rejected(field: str, value: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: value})


def test_values_are_normalised() -> None:
    settings = Settings(
        _env_file=None,
        database_url="postgresql://u:p@db:5432/x",
        qdrant_url="https://q.example/",
        log_level="debug",
    )
    assert settings.database_url == "postgresql+asyncpg://u:p@db:5432/x"
    assert settings.qdrant_url == "https://q.example"
    assert settings.log_level == "DEBUG"


def test_production_needs_explicit_services() -> None:
    with pytest.raises(ValidationError, match="OPENAI_API_KEY.*AUTH0_DOMAIN, AUTH0_AUDIENCE"):
        Settings(_env_file=None, env="production")
    Settings(
        _env_file=None,
        env="production",
        database_url="postgresql://u:p@db:5432/x",
        qdrant_url="https://q.example",
        openai_api_key="sk-x",
        cors_origins=["https://vitta.example"],
        auth0_domain="https://vitta.eu.auth0.com/",
        auth0_audience="https://api.vitta.example",
    )


def test_tuning_lives_in_code_and_is_validated() -> None:
    assert TUNING.prompt_version == "v0.3"
    with pytest.raises(ValidationError, match="no prompt file"):
        Tuning(prompt_version="v9.9")
    with pytest.raises(ValidationError):
        Tuning(memory_duplicate_threshold=1.5)
    with pytest.raises(ValidationError):
        TUNING.model_copy(update={}).__setattr__("memory_top_k", 99)


def test_auth0_domain_is_normalised_to_a_bare_host() -> None:
    settings = Settings(
        _env_file=None, auth0_domain="https://vitta.eu.auth0.com/", auth0_audience="api"
    )
    assert settings.auth0_domain == "vitta.eu.auth0.com"
    with pytest.raises(ValidationError, match="together"):
        Settings(_env_file=None, auth0_domain="vitta.eu.auth0.com")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, auth0_domain="vitta.eu.auth0.com/oauth", auth0_audience="api")
