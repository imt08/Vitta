"""Charts are built in code from real tool results, so they must add up and match the data."""

from datetime import date

import pytest

from app.agent.charts import Chart, chart_candidates
from app.agent.graph import AgentGraphRunner
from app.agent.model import LocalAgentModel
from app.agent.schemas import IntentKind
from app.memory.vector_store import QdrantMemoryStore
from app.tools.finance import analyze_spending, estimate_savings_room, simulate_purchase
from app.tools.schemas import (
    AnalyzeSpendingInput,
    EmptyInput,
    SimulatePurchaseInput,
    SpendingWindow,
)
from tests.test_finance_tools import AS_OF, seeded_session  # noqa: F401 - fixture

# Mid-month, after salary day, so the savings room has income to work with.
SAVINGS_DAY = date(2026, 9, 20)


def _result(name: str, model: object) -> dict[str, object]:
    return {"name": name, "arguments": {}, "result": model.model_dump(mode="json")}  # type: ignore[attr-defined]


def _flow_adds_up(chart: Chart) -> None:
    start = sum(r.values[0] for r in chart.rows if r.role == "start")
    minus = sum(r.values[0] for r in chart.rows if r.role == "minus")
    result = sum(r.values[0] for r in chart.rows if r.role == "result")
    assert start - minus == result


async def test_affordability_flow_adds_up_to_the_headroom(seeded_session) -> None:  # noqa: F811
    session, user, _, _ = seeded_session
    check = await simulate_purchase(
        user.id, SimulatePurchaseInput(amount_paise=2_500_000), session, as_of=AS_OF
    )
    [candidate] = chart_candidates([_result("simulate_purchase", check)])
    chart = candidate.chart
    assert chart.kind == "flow"
    assert chart.rows[-1].values == [check.headroom_after_purchase_paise]
    assert any(r.label == "This purchase" and r.values == [2_500_000] for r in chart.rows)
    _flow_adds_up(chart)


async def test_savings_room_flow_adds_up_to_the_room(seeded_session) -> None:  # noqa: F811
    session, user, _, _ = seeded_session
    room = await estimate_savings_room(user.id, EmptyInput(), session, as_of=SAVINGS_DAY)
    [candidate] = chart_candidates([_result("estimate_savings_room", room)])
    assert candidate.chart.rows[-1].values == [room.room_after_goals_paise]
    _flow_adds_up(candidate.chart)


async def test_spending_gives_category_bars_and_the_weekend_pattern(seeded_session) -> None:  # noqa: F811
    session, user, _, _ = seeded_session
    analysis = await analyze_spending(
        user.id, AnalyzeSpendingInput(window=SpendingWindow.LAST_3_MONTHS), session, as_of=AS_OF
    )
    candidates = {
        c.chart.chart_id: c.chart for c in chart_candidates([_result("analyze_spending", analysis)])
    }
    bars = candidates["spending_1"]
    assert len(bars.rows) <= 6
    # The bars plus "Everything else" account for every rupee of categorised spending.
    assert sum(r.values[0] for r in bars.rows) == sum(
        c.amount_paise for c in analysis.by_category if c.amount_paise > 0
    )
    assert all("_" not in r.label for r in bars.rows)  # category codes read as words
    if "weekend_1" in candidates:
        assert candidates["weekend_1"].unit == "multiplier"


def test_failed_tools_and_unknown_tools_give_no_charts() -> None:
    assert chart_candidates([{"name": "simulate_purchase", "error": "boom", "result": None}]) == []
    assert chart_candidates([{"name": "get_balance", "result": {"total_savings_paise": 1}}]) == []


class ExplodingChooser(LocalAgentModel):
    async def choose_chart(self, *args: object, **kwargs: object):  # type: ignore[no-untyped-def,override]
        raise RuntimeError("chooser down")


@pytest.mark.parametrize(
    ("model", "expected"),
    [(LocalAgentModel(32), "affordability_1"), (ExplodingChooser(32), None)],
)
async def test_chart_choice_never_fails_the_turn(
    seeded_session,  # noqa: F811
    model: LocalAgentModel,
    expected: str | None,
) -> None:
    session, user, _, _ = seeded_session
    check = await simulate_purchase(
        user.id, SimulatePurchaseInput(amount_paise=2_500_000), session, as_of=AS_OF
    )
    candidates = chart_candidates([_result("simulate_purchase", check)])
    runner = AgentGraphRunner(model, QdrantMemoryStore(None, "", "", 32))  # type: ignore[arg-type]
    chosen, _, _, error = await runner._choose_chart(
        "Can I afford ₹25,000?", IntentKind.AFFORDABILITY_CHECK, candidates
    )
    assert chosen == expected
    assert (error is not None) == (expected is None)
