"""The financial profile in the shape the agent reads every turn: compact, honest about gaps.

Money stays in `_paise` keys, which present_money turns into rupees before the model sees them.
Unknown values are the word "unknown" (never 0), and each layer that isn't complete says what
would complete it, so the agent can answer from what's known and point at what's missing.
"""

from typing import Any

from app.metrics.profile import FinancialProfile

# The metrics worth having in every turn; the get_financial_profile tool has the rest.
HEADLINE = (
    "monthly_income",
    "monthly_spending",
    "monthly_investing",
    "savings_rate",
    "liquid_savings",
    "emergency_months",
    "card_outstanding",
    "loans_outstanding",
    "monthly_emis",
    "investments_value",
    "net_worth",
    "life_cover",
    "life_cover_multiple",
    "own_health_cover",
    "employer_health_cover",
    "dependents_without_health_cover",
)


def profile_for_agent(profile: FinancialProfile) -> dict[str, Any]:
    metrics: dict[str, Any] = {}
    for key in HEADLINE:
        metric = profile.get(key)
        name = f"{key}_paise" if metric.unit == "paise" else key
        if metric.value is None:
            metrics[name] = "unknown"
            continue
        metrics[name] = round(metric.value) if metric.unit == "paise" else metric.value
        if metric.basis.value != "data":
            metrics[f"{key}_basis"] = metric.basis.value  # e.g. user_stated
        if metric.missing:
            metrics[f"{key}_leaves_out"] = metric.missing
    layers = {
        layer.key: layer.status
        + ("" if layer.status in ("present", "none") else f": {layer.note}")
        + (f" ({layer.unlock})" if layer.unlock else "")
        for layer in profile.coverage.layers
        if layer.key != "told"
    }
    return {"data_coverage": layers, "metrics": metrics}
