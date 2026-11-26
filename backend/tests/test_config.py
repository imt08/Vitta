from app.config import MODEL_PROFILES, Settings


def test_cheap_profile_is_the_default() -> None:
    settings = Settings(_env_file=None)
    assert settings.model_profile == "cheap"
    assert (settings.heavy_model, settings.fast_model) == MODEL_PROFILES["cheap"]


def test_quality_profile_and_explicit_overrides() -> None:
    quality = Settings(_env_file=None, model_profile="quality")
    assert (quality.heavy_model, quality.fast_model) == ("gpt-5.4", "gpt-5.4-mini")

    pinned = Settings(_env_file=None, model_profile="quality", agent_model="gpt-5.2")
    assert (pinned.heavy_model, pinned.fast_model) == ("gpt-5.2", "gpt-5.4-mini")
