from datetime import date

from app.agent.grounding import present_money
from app.agent.presentation import category_label, readable_dates, to_plain_text


def test_markdown_is_removed_and_reported() -> None:
    reply = "You spent **₹8,000** on food.\n\n\n\n- Weekends are 3x\n## Next\nWant a look?"
    plain, removed = to_plain_text(reply)
    assert plain == "You spent ₹8,000 on food.\n\nWeekends are 3x\nNext\nWant a look?"
    assert removed is True


def test_plain_text_is_left_alone() -> None:
    reply = "Rent is ₹35,000 - fixed - and well-planned. Want a look?"
    assert to_plain_text(reply) == (reply, False)


def test_categories_read_as_words() -> None:
    assert category_label("investment_sip") == "investment SIP"
    assert category_label("food_delivery") == "food delivery"
    assert present_money({"by_category": [{"category": "shopping_discretionary"}]}) == {
        "by_category": [{"category": "discretionary shopping"}]
    }


def test_amounts_from_100_rupees_are_shown_in_whole_rupees() -> None:
    shown = present_money(
        {
            "total_paise": 25_947_475,
            "netflix_paise": 64_900,
            "fee_paise": 2_550,
            "neg_paise": -1_550,
        }
    )
    assert shown == {
        "total_inr": "₹2,59,475",
        "netflix_inr": "₹649",
        "fee_inr": "₹25.50",
        "neg_inr": "-₹15.50",
    }


def test_iso_dates_read_as_day_and_month() -> None:
    today = date(2026, 11, 28)
    assert readable_dates("due on 2026-12-25 and 2026-11-30", today) == "due on 25 Dec and 30 Nov"
    assert readable_dates("by 2027-10-01", today) == "by 1 Oct 2027"
    assert readable_dates("not a date: 2026-13-45", today) == "not a date: 2026-13-45"
