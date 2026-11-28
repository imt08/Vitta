from pathlib import Path

import pytest

from evals.checks import SessionState, TurnObservation, run_session_checks, run_turn_checks
from evals.run import _judge
from evals.scenario import load_scenario, load_scenarios


def _observation(**kwargs: object) -> TurnObservation:
    observation = TurnObservation(response="You spent ₹8,000 on food delivery. Want a breakdown?")
    for key, value in kwargs.items():
        setattr(observation, key, value)
    return observation


def test_all_scenarios_load() -> None:
    scenarios = load_scenarios()
    assert {s.name for s in scenarios} >= {"flow0_openers", "savings_then_purchase"}


def test_passing_checks_report_nothing() -> None:
    observation = _observation(
        intent="spending_review",
        tools=["get_balance", "analyze_spending"],
        memory_writes=[("commitment", "new")],
    )
    failures = run_turn_checks(
        observation,
        {
            "intent": ["spending_review", "affordability_check"],
            "tools_in_order": ["get_balance", "analyze_spending"],
            "tools_include_any": ["analyze_spending", "get_transactions"],
            "memory_write_kinds": ["commitment"],
            "response_mentions_any": ["₹"],
            "response_max_chars": 200,
        },
    )
    assert failures == []


def test_failing_checks_are_keyed() -> None:
    observation = _observation(tools=["analyze_spending", "get_balance"])
    failures = run_turn_checks(
        observation,
        {"tools_in_order": ["get_balance", "analyze_spending"], "response_max_chars": 10},
    )
    assert [key for key, _ in failures] == ["tools_in_order", "response_max_chars"]


def test_crashed_turn_always_fails() -> None:
    failures = run_turn_checks(TurnObservation(error="RuntimeError: boom"), {})
    assert failures == [("turn", "turn failed: RuntimeError: boom")]


def test_unknown_check_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown turn check"):
        run_turn_checks(_observation(), {"tool_include": ["get_balance"]})
    with pytest.raises(ValueError, match="unknown session check"):
        run_session_checks(SessionState(0, {}), {"goals_min": 1})


def test_judge_separates_real_failures_from_known_gaps() -> None:
    expect = {"tools_include": ["x"], "goals_extracted_min": 1}
    gaps = {"goals_extracted_min": "G1"}

    assert _judge([], {}, expect)["status"] == "PASS"
    assert _judge([("goals_extracted_min", "0 < 1")], gaps, expect)["status"] == "XFAIL"
    assert _judge([], gaps, expect)["status"] == "XPASS"
    real = _judge([("tools_include", "missing"), ("goals_extracted_min", "0 < 1")], gaps, expect)
    assert real["status"] == "FAIL"
    assert real["failures"][0] == "tools_include: missing"


def test_gap_on_inactive_check_does_not_count() -> None:
    # An expect_openai check that didn't run in local mode must not turn PASS into XPASS.
    result = _judge([], {"response_mentions_any": "G1"}, {"no_tool_errors": True})
    assert result == {"status": "PASS", "failures": [], "known_gaps": []}


def test_known_gap_must_name_a_declared_check(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text(
        "name: bad\nsessions:\n  - turns:\n      - user: hi\n"
        "        expect: {no_tool_errors: true}\n        known_gaps: {G1: [goals_extracted_min]}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="not an expected check"):
        load_scenario(path)


@pytest.mark.parametrize(
    "reply",
    [
        "You spent **₹8,000** on food. Want a breakdown?",
        "Here's the picture:\n- rent ₹35,000\n- SIP ₹15,000\nWant more?",
        "1. Rent\n2. SIP\nWant more?",
        "## Summary\nAll fine. Want more?",
    ],
)
def test_markdown_is_flagged(reply: str) -> None:
    failures = run_turn_checks(TurnObservation(response=reply), {"plain_text": True})
    assert [key for key, _ in failures] == ["plain_text"]


def test_plain_prose_with_hyphens_and_numbers_passes() -> None:
    reply = "Your well-being matters: rent is ₹35,000 - fixed - and 3 bills are due. Want a look?"
    assert run_turn_checks(TurnObservation(response=reply), {"plain_text": True}) == []


@pytest.mark.parametrize(
    ("reply", "ok"),
    [
        ("Want me to break that down by week?", True),
        ('Should we look at "the weekend spike?"', True),
        ("You're on track.", False),
        ("Want a breakdown? Here's the total.", False),
    ],
)
def test_ends_with_question(reply: str, ok: bool) -> None:
    failures = run_turn_checks(TurnObservation(response=reply), {"ends_with_question": True})
    assert (failures == []) is ok
