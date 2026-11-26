from dataclasses import dataclass, field

from app.domain.enums import AccountKind, BillFrequency
from app.domain.money import rupees_to_paise


@dataclass(frozen=True)
class AccountSpec:
    key: str
    name: str
    kind: AccountKind
    balance_paise: int


@dataclass(frozen=True)
class RecurringSpec:
    merchant_key: str
    account_key: str
    amount_paise: int
    day_of_month: int
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class VariableSpendSpec:
    category: str
    merchant_keys: tuple[str, ...]
    account_key: str
    monthly_target_paise: int
    transactions_per_month: int
    weekend_multiplier: float = 1.0
    is_credit: bool = False


@dataclass(frozen=True)
class BillSpec:
    name: str
    account_key: str | None
    amount_paise: int
    day_of_month: int
    frequency: BillFrequency = BillFrequency.MONTHLY


@dataclass(frozen=True)
class OneOffSpec:
    merchant_key: str
    account_key: str
    amount_paise: int
    months_ago: int
    day_of_month: int


@dataclass(frozen=True)
class ProfileDefinition:
    code: str
    name: str
    accounts: tuple[AccountSpec, ...]
    recurring: tuple[RecurringSpec, ...]
    variable_spend: tuple[VariableSpendSpec, ...]
    bills: tuple[BillSpec, ...]
    one_offs: tuple[OneOffSpec, ...] = ()


def rs(value: int | str) -> int:
    return rupees_to_paise(value)


PROFILES: dict[str, ProfileDefinition] = {
    "A": ProfileDefinition(
        code="A",
        name="Salaried 28, single, mild avoidance",
        accounts=(
            AccountSpec("savings", "HDFC Savings", AccountKind.SAVINGS, rs(185000)),
            AccountSpec("credit", "HDFC Credit Card", AccountKind.CREDIT_CARD, rs(17800)),
        ),
        recurring=(
            RecurringSpec("salary_acme", "savings", rs(140000), 1),
            RecurringSpec("rent", "savings", -rs(35000), 5),
            RecurringSpec("sip", "savings", -rs(15000), 10),
            RecurringSpec("term_insurance", "savings", -rs(2500), 15),
            RecurringSpec("gym", "credit", -rs(2000), 7),
            RecurringSpec("netflix", "credit", -rs(649), 12),
            RecurringSpec("spotify", "credit", -rs(119), 16),
            RecurringSpec("prime", "credit", -rs(125), 21),
            RecurringSpec(
                "mindfulness",
                "credit",
                -rs(299),
                19,
                metadata={"last_used_days_ago": "125"},
            ),
        ),
        variable_spend=(
            VariableSpendSpec("food_delivery", ("swiggy", "zomato"), "credit", rs(8000), 14, 3.0),
            VariableSpendSpec(
                "groceries", ("blinkit", "bigbasket", "instamart"), "credit", rs(6000), 7
            ),
            VariableSpendSpec("transport", ("uber", "ola", "metro"), "credit", rs(3000), 10),
            VariableSpendSpec(
                "shopping_discretionary", ("amazon", "myntra"), "credit", rs(6000), 4
            ),
            VariableSpendSpec("dining_out", ("restaurant",), "credit", rs(4500), 4, 1.8),
            VariableSpendSpec("friend_transfer", ("friend_transfer",), "savings", rs(2500), 4),
        ),
        bills=(
            BillSpec("Rent", "savings", rs(35000), 5),
            BillSpec("Mutual fund SIP", "savings", rs(15000), 10),
            BillSpec("Term insurance", "savings", rs(2500), 15),
            BillSpec("Netflix", "credit", rs(649), 12),
        ),
    ),
    "B": ProfileDefinition(
        code="B",
        name="Salaried 31, married, EMI-heavy",
        accounts=(
            AccountSpec("savings", "ICICI Savings", AccountKind.SAVINGS, rs(142000)),
            AccountSpec("credit", "ICICI Credit Card", AccountKind.CREDIT_CARD, rs(28500)),
        ),
        recurring=(
            RecurringSpec("salary_northstar", "savings", rs(180000), 1),
            RecurringSpec("home_loan", "savings", -rs(40000), 4),
            RecurringSpec("car_loan", "savings", -rs(12000), 8),
            RecurringSpec("rent", "savings", -rs(20000), 5),
            RecurringSpec("sip", "savings", -rs(10000), 10),
            RecurringSpec("term_insurance", "savings", -rs(3500), 15),
            RecurringSpec("netflix", "credit", -rs(649), 12),
            RecurringSpec("prime", "credit", -rs(125), 21),
        ),
        variable_spend=(
            VariableSpendSpec("groceries", ("bigbasket", "blinkit"), "credit", rs(13000), 12),
            VariableSpendSpec("food_delivery", ("swiggy", "zomato"), "credit", rs(7000), 10, 2.0),
            VariableSpendSpec("transport", ("uber", "ola"), "credit", rs(5500), 10),
            VariableSpendSpec(
                "shopping_discretionary", ("amazon", "flipkart"), "credit", rs(9000), 5
            ),
            VariableSpendSpec("fuel", ("fuel",), "credit", rs(5500), 4),
            VariableSpendSpec("leisure", ("bookmyshow", "restaurant"), "credit", rs(4500), 4, 1.5),
        ),
        bills=(
            BillSpec("Home loan EMI", "savings", rs(40000), 4),
            BillSpec("Car loan EMI", "savings", rs(12000), 8),
            BillSpec("Rent", "savings", rs(20000), 5),
            BillSpec("Mutual fund SIP", "savings", rs(10000), 10),
            BillSpec("School fees", "savings", rs(18000), 20, BillFrequency.QUARTERLY),
        ),
        one_offs=(OneOffSpec("pharmacy", "credit", -rs(32000), 2, 17),),
    ),
    "C": ProfileDefinition(
        code="C",
        name="Freelancer 26, variable income",
        accounts=(
            AccountSpec("savings", "SBI Savings", AccountKind.SAVINGS, rs(97000)),
            AccountSpec("credit", "Slice Credit", AccountKind.CREDIT_CARD, rs(12400)),
        ),
        recurring=(
            RecurringSpec("rent", "savings", -rs(18000), 5),
            RecurringSpec("notion", "credit", -rs(800), 7),
            RecurringSpec("figma", "credit", -rs(1200), 9),
            RecurringSpec("adobe", "credit", -rs(2200), 11),
            RecurringSpec("spotify", "credit", -rs(119), 16),
        ),
        variable_spend=(
            VariableSpendSpec(
                "freelance_income",
                ("client_payment",),
                "savings",
                rs(110000),
                3,
                is_credit=True,
            ),
            VariableSpendSpec("food_delivery", ("swiggy", "zomato"), "credit", rs(9000), 14, 2.5),
            VariableSpendSpec("groceries", ("blinkit", "instamart"), "credit", rs(5000), 7),
            VariableSpendSpec("transport", ("uber", "ola"), "credit", rs(3500), 9),
            VariableSpendSpec("friend_transfer", ("friend_transfer",), "savings", rs(6000), 8),
            VariableSpendSpec("shopping_discretionary", ("amazon",), "credit", rs(7000), 4),
        ),
        bills=(
            BillSpec("Rent", "savings", rs(18000), 5),
            BillSpec("Adobe", "credit", rs(2200), 11),
            BillSpec("Figma", "credit", rs(1200), 9),
            BillSpec("Notion", "credit", rs(800), 7),
        ),
        one_offs=(OneOffSpec("electronics", "credit", -rs(58000), 3, 14),),
    ),
    "D": ProfileDefinition(
        code="D",
        name="Recent grad 24, first job",
        accounts=(AccountSpec("savings", "HDFC Savings", AccountKind.SAVINGS, rs(42000)),),
        recurring=(
            RecurringSpec("salary_acme", "savings", rs(70000), 1),
            RecurringSpec("rent", "savings", -rs(15000), 5),
            RecurringSpec("sip", "savings", -rs(3000), 10),
            RecurringSpec("laptop_emi", "savings", -rs(8900), 14),
            RecurringSpec("netflix", "savings", -rs(199), 12),
        ),
        variable_spend=(
            VariableSpendSpec("food_delivery", ("swiggy", "zomato"), "savings", rs(10000), 17, 3.2),
            VariableSpendSpec("groceries", ("blinkit", "instamart"), "savings", rs(3500), 6),
            VariableSpendSpec("transport", ("uber", "metro"), "savings", rs(4500), 12),
            VariableSpendSpec("leisure", ("bookmyshow", "restaurant"), "savings", rs(4500), 5, 2.0),
            VariableSpendSpec(
                "shopping_discretionary", ("amazon", "myntra"), "savings", rs(5500), 4
            ),
        ),
        bills=(
            BillSpec("Rent", "savings", rs(15000), 5),
            BillSpec("Laptop EMI", "savings", rs(8900), 14),
            BillSpec("Mutual fund SIP", "savings", rs(3000), 10),
        ),
    ),
    "E": ProfileDefinition(
        code="E",
        name="Stable 33, comfortable, dashboard-avoidant",
        accounts=(
            AccountSpec("hdfc", "HDFC Savings", AccountKind.SAVINGS, rs(420000)),
            AccountSpec("kotak", "Kotak Savings", AccountKind.SAVINGS, rs(185000)),
            AccountSpec("credit", "HDFC Credit Card", AccountKind.CREDIT_CARD, rs(42000)),
            AccountSpec("amex", "Amex Credit Card", AccountKind.CREDIT_CARD, rs(31000)),
        ),
        recurring=(
            RecurringSpec("salary_northstar", "hdfc", rs(250000), 1),
            RecurringSpec("rent", "hdfc", -rs(50000), 5),
            RecurringSpec("sip", "hdfc", -rs(30000), 10),
            RecurringSpec("term_insurance", "hdfc", -rs(5000), 15),
            RecurringSpec("gym", "amex", -rs(4500), 7),
            RecurringSpec("netflix", "credit", -rs(649), 12),
            RecurringSpec("spotify", "credit", -rs(119), 16),
            RecurringSpec("prime", "credit", -rs(125), 21),
            RecurringSpec("notion", "amex", -rs(800), 7),
            RecurringSpec("adobe", "amex", -rs(2200), 11),
        ),
        variable_spend=(
            VariableSpendSpec("dining_out", ("restaurant",), "amex", rs(16000), 10, 2.0),
            VariableSpendSpec("food_delivery", ("swiggy", "zomato"), "credit", rs(9000), 12, 2.0),
            VariableSpendSpec("groceries", ("bigbasket", "blinkit"), "credit", rs(11000), 10),
            VariableSpendSpec("transport", ("uber", "ola"), "amex", rs(8000), 14),
            VariableSpendSpec(
                "shopping_discretionary", ("amazon", "myntra"), "credit", rs(18000), 7
            ),
            VariableSpendSpec("travel_booking", ("makemytrip", "irctc"), "amex", rs(12000), 3),
        ),
        bills=(
            BillSpec("Rent", "hdfc", rs(50000), 5),
            BillSpec("Mutual fund SIP", "hdfc", rs(30000), 10),
            BillSpec("Term insurance", "hdfc", rs(5000), 15),
            BillSpec("Gym", "amex", rs(4500), 7),
        ),
        one_offs=(OneOffSpec("makemytrip", "amex", -rs(145000), 3, 9),),
    ),
}
