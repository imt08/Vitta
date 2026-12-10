"""Presentation is code's job, not the model's.

The app shows replies as plain text, and models (the cheap ones especially) add markdown even
when told not to. `to_plain_text` removes it deterministically after synthesis, and the graph
logs when it had to, so prompt adherence stays visible in the decision log.
"""

import re
from datetime import date

# Category codes as a person would say them. Anything not listed reads fine with "_" -> " ".
CATEGORY_LABELS = {
    "investment_sip": "investment SIP",
    "investment_other": "other investments",
    "loan_emi": "loan EMI",
    "credit_card_payment": "credit card payment",
    "shopping_discretionary": "discretionary shopping",
    "shopping_essentials": "essential shopping",
    "subscription_entertainment": "entertainment subscriptions",
    "subscription_productivity": "work subscriptions",
    "housing_other": "other housing costs",
    "travel_booking": "travel bookings",
    "wellness_fitness": "wellness and fitness",
    "gifts_charity": "gifts and charity",
    "family_transfer": "transfers to family",
    "friend_transfer": "transfers to friends",
    "freelance_income": "freelance income",
    "interest_income": "interest income",
    "atm_cash": "cash withdrawals",
    "fees_charges": "bank fees and charges",
    "card_interest_fees": "credit card interest and GST",
    "savings_transfer": "transfers into savings",
    "family_support": "money from family",
}


def category_label(code: str) -> str:
    return CATEGORY_LABELS.get(code, code.replace("_", " "))


def category_title(code: str) -> str:
    """The label as a heading: first letter up, acronyms kept ("Loan EMI", not "Loan emi")."""
    label = category_label(code)
    return label[:1].upper() + label[1:]


_EMPHASIS = re.compile(r"\*\*|__")
_LINE_MARKUP = re.compile(r"^[ \t]*(?:#{1,6}[ \t]+|[-*•][ \t]+)", re.MULTILINE)
_BLANK_LINES = re.compile(r"\n[ \t]*\n(?:[ \t]*\n)+")


def to_plain_text(text: str) -> tuple[str, bool]:
    """(plain text, whether anything was removed). Removes bold, headings and bullet markers."""
    plain = _EMPHASIS.sub("", text)
    plain = _LINE_MARKUP.sub("", plain)
    plain = _BLANK_LINES.sub("\n\n", plain).strip()
    return plain, plain != text.strip()


_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def readable_dates(text: str, today: date) -> str:
    """Rewrite ISO dates the model copied from the data ("2026-12-25") as "25 Dec".

    The year is kept only when it isn't the current one ("25 Dec 2027"). Anything that isn't a
    real date is left alone.
    """

    def replace(match: re.Match[str]) -> str:
        try:
            day = date(int(match[1]), int(match[2]), int(match[3]))
        except ValueError:
            return match[0]
        label = f"{day.day} {_MONTHS[day.month - 1]}"
        return label if day.year == today.year else f"{label} {day.year}"

    return _ISO_DATE.sub(replace, text)
