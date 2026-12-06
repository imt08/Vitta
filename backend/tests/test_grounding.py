import pytest

from app.agent.grounding import amounts_in_text, known_amounts, present_money, ungrounded_amounts
from app.domain.money import format_inr


def test_compact_format_drops_zero_paise_only() -> None:
    assert format_inr(3_500_000, compact=True) == "₹35,000"
    assert format_inr(185_000_000, compact=True) == "₹18,50,000"
    assert format_inr(64_900, compact=True) == "₹649"
    assert format_inr(64_950, compact=True) == "₹649.50"
    assert format_inr(-3_500_000, compact=True) == "-₹35,000"


def test_present_money_replaces_paise_everywhere() -> None:
    data = {
        "total_savings_paise": 185_000_000,
        "count": 3,
        "flag": True,
        "bills": [{"name": "Rent", "amount_paise": 3_500_000}],
        "reasoning_blocks": ["Bills due: ₹53,149.00"],
    }
    assert present_money(data) == {
        "total_savings_inr": "₹18,50,000",
        "count": 3,
        "flag": True,
        "bills": [{"name": "Rent", "amount_inr": "₹35,000"}],
        "reasoning_blocks": ["Bills due: ₹53,149.00"],
    }


@pytest.mark.parametrize(
    ("text", "paise"),
    [
        ("rent is ₹35,000 a month", 3_500_000),
        ("₹18,50,000 in savings", 185_000_000),
        ("Rs. 2 lakh for Europe", 20_000_000),
        ("about ₹1.5L", 15_000_000),
        ("₹30k into the house fund", 3_000_000),
        ("INR 500", 50_000),
        ("₹64.9", 6_490),
        ("-₹2,000 headroom", 200_000),
        ("₹1 crore", 1_000_000_000),
    ],
)
def test_amounts_in_text(text: str, paise: int) -> None:
    assert [p for _, p in amounts_in_text(text)] == [paise]


def test_plain_numbers_and_percentages_are_not_amounts() -> None:
    assert amounts_in_text("3x on weekends, up 23% from 2025, 4 subscriptions") == []


def test_known_amounts_reads_paise_fields_and_text_but_not_other_numbers() -> None:
    known = known_amounts(
        [
            {"amount_paise": 3_500_000, "count": 12, "share_pct": 40},
            ["Headroom after this purchase: ₹4,051.00"],
            "Should I buy the ₹80,000 MacBook?",
        ]
    )
    assert known == {3_500_000, 405_100, 8_000_000}


def test_baseline_ten_x_errors_are_caught() -> None:
    # Real figures from persona A: rent ₹35,000, SIP ₹15,000, Netflix ₹649.
    known = {3_500_000, 1_500_000, 64_900}
    reply = "Rent ₹3,500, Mutual fund SIP ₹1,500, Netflix ₹64.9."
    assert ungrounded_amounts(reply, known) == ["₹3,500", "₹1,500", "₹64.9"]


def test_correct_and_lightly_rounded_amounts_pass() -> None:
    known = {3_500_000, 3_485_000, 20_000_000}
    reply = "Rent is ₹35,000, so about ₹34.8k went there; the trip goal is ₹2 lakh."
    assert ungrounded_amounts(reply, known) == []


def test_amounts_the_model_worked_out_itself_are_flagged() -> None:
    # ₹50,000 = rent + SIP: arithmetic the model shouldn't do on its own.
    assert ungrounded_amounts("Together that's ₹50,000.", {3_500_000, 1_500_000}) == ["₹50,000"]


def test_metric_values_in_paise_are_formatted_and_grounded() -> None:
    from app.agent.grounding import known_amounts, present_money, ungrounded_amounts

    metric = {"key": "liquid_savings", "unit": "paise", "value": 3_800_000.0}
    ratio = {"key": "life_cover_multiple", "unit": "ratio", "value": 6.6667}
    shown = present_money([metric, ratio])
    assert shown[0]["value_inr"] == "₹38,000" and "value" not in shown[0]
    assert shown[1]["value"] == 6.67
    assert not ungrounded_amounts("Your savings are ₹38,000.", known_amounts([metric]))
