"""Inline charts: built in code from tool results, chosen (or not) by the model.

Every number in a chart comes straight from the same tool result the reply quotes, so a chart
can never disagree with the text or show a figure the model made up. The model's only job is
judgment: whether a chart would make this particular answer clearer, and which one.

Charts are deliberately few and simple (product.md, "Charts arrive in v0.5"): a short set of
bars, a step-by-step "flow" of money, or a two-period comparison. No dashboards.
"""

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.agent.presentation import category_label

ChartKind = Literal["bars", "flow", "comparison"]
RowRole = Literal["plain", "start", "minus", "result"]

MAX_BARS = 6

WINDOW_LABELS = {
    "last_month": "Last month",
    "last_3_months": "Last 3 months",
    "last_6_months": "Last 6 months",
    "this_month_so_far": "This month so far",
}


class ChartRow(BaseModel):
    label: str
    # Paise when the chart's unit is "inr"; plain numbers for "multiplier". One value per series
    # for a comparison, otherwise exactly one.
    values: list[float]
    # For flows: where the money starts, what comes out of it, and what's left.
    role: RowRole = "plain"
    highlight: bool = False


class Chart(BaseModel):
    chart_id: str
    kind: ChartKind
    title: str
    unit: Literal["inr", "multiplier"] = "inr"
    series: list[str] = Field(default_factory=list)
    rows: list[ChartRow]
    caption: str | None = None


@dataclass(frozen=True)
class ChartCandidate:
    chart: Chart
    # What the chart shows, in a sentence, for the model choosing between candidates.
    description: str


def _label(category: str) -> str:
    """Chart rows read like labels: "Food delivery", not "food delivery"."""
    words = category_label(category)
    return words[:1].upper() + words[1:]


def _window(analysis: dict[str, Any]) -> str:
    return WINDOW_LABELS.get(str(analysis.get("window")), "Recent months")


def _spending_by_category(chart_id: str, analysis: dict[str, Any]) -> ChartCandidate | None:
    categories = [c for c in analysis.get("by_category", []) if c.get("amount_paise", 0) > 0]
    if len(categories) < 2:
        return None
    categories.sort(key=lambda c: c["amount_paise"], reverse=True)
    shown = categories[: MAX_BARS - 1]
    rest = sum(c["amount_paise"] for c in categories[MAX_BARS - 1 :])
    rows = [ChartRow(label=_label(c["category"]), values=[c["amount_paise"]]) for c in shown]
    if rest > 0:
        rows.append(ChartRow(label="Everything else", values=[rest]))
    window = _window(analysis)
    return ChartCandidate(
        Chart(
            chart_id=chart_id,
            kind="bars",
            title=f"Where your money went · {window.lower()}",
            rows=rows,
        ),
        f"Spending by category, {window.lower()}: the biggest categories side by side.",
    )


def _weekend_spike(chart_id: str, analysis: dict[str, Any]) -> ChartCandidate | None:
    spike = next(
        (
            p
            for p in analysis.get("patterns_detected", [])
            if p.get("kind") == "weekday_vs_weekend_spike"
        ),
        None,
    )
    if spike is None:
        return None
    label = _label(str(spike["category"]))
    multiplier = round(float(spike["weekend_multiplier"]), 1)
    return ChartCandidate(
        Chart(
            chart_id=chart_id,
            kind="bars",
            title=f"{label}: weekends vs weekdays",
            unit="multiplier",
            rows=[
                ChartRow(label="Weekday pace", values=[1.0]),
                ChartRow(label="Weekend pace", values=[multiplier], highlight=True),
            ],
            caption=f"Per day, weekends run about {multiplier}× the weekday rate.",
        ),
        f"{label} on weekends vs weekdays: weekends run {multiplier}× the weekday pace.",
    )


def _comparison(chart_id: str, comparison: dict[str, Any]) -> ChartCandidate | None:
    a, b = comparison.get("period_a", {}), comparison.get("period_b", {})
    amounts: dict[str, list[float]] = {}
    for index, period in enumerate((a, b)):
        for c in period.get("by_category", []):
            amounts.setdefault(c["category"], [0.0, 0.0])[index] = c["amount_paise"]
    if len(amounts) < 2:
        return None
    biggest_change = sorted(amounts.items(), key=lambda kv: abs(kv[1][0] - kv[1][1]), reverse=True)
    rows = [
        ChartRow(label=_label(category), values=values)
        for category, values in biggest_change[:MAX_BARS]
    ]
    series = [_window(a), _window(b)]
    return ChartCandidate(
        Chart(
            chart_id=chart_id,
            kind="comparison",
            title="What changed between the two periods",
            series=series,
            rows=rows,
        ),
        f"{series[0]} vs {series[1]}, the categories that changed most, side by side.",
    )


def _affordability(chart_id: str, check: dict[str, Any]) -> ChartCandidate | None:
    if "purchase_amount_paise" not in check:
        return None
    rows = [
        ChartRow(
            label="Savings after card dues",
            values=[check["available_after_card_balances_paise"]],
            role="start",
        ),
        ChartRow(
            label="Bills, next 30 days", values=[check["committed_outflows_paise"]], role="minus"
        ),
    ]
    if check.get("goal_buffer_needed_paise"):
        rows.append(
            ChartRow(
                label="Set aside for goals",
                values=[check["goal_buffer_needed_paise"]],
                role="minus",
            )
        )
    rows += [
        ChartRow(
            label="This purchase",
            values=[check["purchase_amount_paise"]],
            role="minus",
            highlight=True,
        ),
        ChartRow(
            label="Left afterwards", values=[check["headroom_after_purchase_paise"]], role="result"
        ),
    ]
    return ChartCandidate(
        Chart(chart_id=chart_id, kind="flow", title="How this purchase lands", rows=rows),
        "Step by step: savings, minus bills, goal money and the purchase, to what's left.",
    )


def _savings_room(chart_id: str, room: dict[str, Any]) -> ChartCandidate | None:
    if room.get("income_this_month_paise", 0) <= 0:
        return None
    rows = [
        ChartRow(label="Income this month", values=[room["income_this_month_paise"]], role="start"),
        ChartRow(label="Spent so far", values=[room["spent_so_far_paise"]], role="minus"),
        ChartRow(label="Bills still due", values=[room["bills_still_due_paise"]], role="minus"),
        ChartRow(
            label="Everyday spending, rest of month",
            values=[room["expected_everyday_spending_paise"]],
            role="minus",
        ),
    ]
    if room.get("goal_contributions_due_paise"):
        rows.append(
            ChartRow(
                label="Goal contributions",
                values=[room["goal_contributions_due_paise"]],
                role="minus",
            )
        )
    rows.append(
        ChartRow(
            label="Room to save",
            values=[room["room_after_goals_paise"]],
            role="result",
            highlight=True,
        )
    )
    return ChartCandidate(
        Chart(chart_id=chart_id, kind="flow", title="This month's savings room", rows=rows),
        "Step by step: this month's income, minus spending, bills and goals, to what can be saved.",
    )


def _budget(chart_id: str, report: dict[str, Any]) -> ChartCandidate | None:
    lines = report.get("lines", [])
    if len(lines) < 2:
        return None
    rows = [
        ChartRow(
            label=line["label"],
            values=[line["budget_paise"], line["spent_this_month_paise"]],
            highlight=line["status"] != "ok",
        )
        for line in lines
    ]
    proposed = report.get("status") == "proposed"
    return ChartCandidate(
        Chart(
            chart_id=chart_id,
            kind="comparison",
            title="Suggested budget and this month so far"
            if proposed
            else "Budget and this month so far",
            series=["Budget", "Spent so far"],
            rows=rows,
        ),
        "Each budget envelope next to what's been spent this month.",
    )


def _goals(chart_id: str, plan: dict[str, Any]) -> ChartCandidate | None:
    goals = [g for g in plan.get("goals", []) if g.get("target_amount_paise")]
    if not goals:
        return None
    rows = [
        ChartRow(
            label=goal["description"],
            values=[goal["saved_paise"], goal["target_amount_paise"]],
            highlight=goal["status"] == "behind",
        )
        for goal in goals
    ]
    return ChartCandidate(
        Chart(
            chart_id=chart_id,
            kind="comparison",
            title="Your goals so far",
            series=["Saved", "Target"],
            rows=rows,
        ),
        "Each goal's savings so far next to its target.",
    )


def chart_candidates(tool_results: list[dict[str, object]]) -> list[ChartCandidate]:
    """Every chart the turn's successful tool results could support, with stable ids."""
    candidates: list[ChartCandidate] = []
    for index, item in enumerate(tool_results, start=1):
        result = item.get("result")
        if item.get("error") is not None or not isinstance(result, dict):
            continue
        name = item.get("name")
        built: list[ChartCandidate | None] = []
        if name == "analyze_spending":
            built = [
                _spending_by_category(f"spending_{index}", result),
                _weekend_spike(f"weekend_{index}", result),
            ]
        elif name == "compare_periods":
            built = [_comparison(f"comparison_{index}", result)]
        elif name == "simulate_purchase":
            built = [_affordability(f"affordability_{index}", result)]
        elif name in ("get_savings_plan", "set_savings_target"):
            built = [_goals(f"goals_{index}", result)]
        elif name in ("get_budget", "set_budget"):
            built = [_budget(f"budget_{index}", result)]
        elif name == "estimate_savings_room":
            built = [_savings_room(f"savings_{index}", result)]
        candidates += [c for c in built if c is not None]
    return candidates
