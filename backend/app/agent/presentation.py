"""Presentation is code's job, not the model's.

The app shows replies as plain text, and models (the cheap ones especially) add markdown even
when told not to. `to_plain_text` removes it deterministically after synthesis, and the graph
logs when it had to, so prompt adherence stays visible in the decision log.
"""

import re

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
}


def category_label(code: str) -> str:
    return CATEGORY_LABELS.get(code, code.replace("_", " "))


_EMPHASIS = re.compile(r"\*\*|__")
_LINE_MARKUP = re.compile(r"^[ \t]*(?:#{1,6}[ \t]+|[-*•][ \t]+)", re.MULTILINE)
_BLANK_LINES = re.compile(r"\n[ \t]*\n(?:[ \t]*\n)+")


def to_plain_text(text: str) -> tuple[str, bool]:
    """(plain text, whether anything was removed). Removes bold, headings and bullet markers."""
    plain = _EMPHASIS.sub("", text)
    plain = _LINE_MARKUP.sub("", plain)
    plain = _BLANK_LINES.sub("\n\n", plain).strip()
    return plain, plain != text.strip()
