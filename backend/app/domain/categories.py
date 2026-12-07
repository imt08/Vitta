"""Every category a transaction can have, grouped the way a person would look for one.

Processing assigns these codes; a person can change them on the Transactions page. Labels come
from `category_label`, so the page, the dashboard and the chat use the same words.
"""

CATEGORY_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Everyday spending",
        (
            "food_delivery",
            "dining_out",
            "groceries",
            "shopping_essentials",
            "shopping_discretionary",
            "electronics",
            "transport",
            "fuel",
            "travel_booking",
            "leisure",
            "subscription_entertainment",
            "subscription_productivity",
            "wellness_fitness",
            "healthcare",
            "education",
            "gifts_charity",
            "other",
        ),
    ),
    (
        "Bills and fixed costs",
        (
            "rent",
            "housing_other",
            "utilities",
            "insurance",
            "loan_emi",
            "card_interest_fees",
            "fees_charges",
        ),
    ),
    ("Family and friends", ("family_transfer", "friend_transfer")),
    ("Saving and investing", ("investment_sip", "investment_other", "savings_transfer")),
    ("Money in", ("salary", "freelance_income", "family_support", "interest_income")),
    ("Moving money", ("credit_card_payment", "atm_cash")),
)

CATEGORIES: frozenset[str] = frozenset(code for _, codes in CATEGORY_GROUPS for code in codes)
