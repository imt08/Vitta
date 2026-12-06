"""The sample people. Each one has a story the features should be able to find.

Amounts are monthly unless stated. "months ago" counts back from the as-of month: 0 is the
current month and 5 the oldest of the six generated months.
"""

from dataclasses import dataclass, field
from typing import Literal

from app.domain.enums import AccountKind, BillFrequency
from app.domain.money import rupees_to_paise

OLDEST_MONTH = 11  # twelve months of history


@dataclass(frozen=True)
class AccountSpec:
    key: str
    name: str
    kind: AccountKind
    # Savings: the balance today. Credit card: the outstanding balance at the start of the
    # six months (zero unless the person was already carrying debt); today's is computed.
    balance_paise: int
    institution: str  # a key of formats.BANK_NAMES or formats.CARD_ISSUERS
    mask: str
    credit_limit_paise: int | None = None
    statement_day: int | None = None
    # Cards: how the bill gets paid each month, and from which account.
    pays: Literal["full", "minimum", "fixed"] = "full"
    fixed_payment_paise: int | None = None  # for pays="fixed"
    paid_from: str | None = None
    # Cards: opened this many months ago (None: before the generated window).
    opened_months_ago: int | None = None
    upi_app: str = "Google Pay"


@dataclass(frozen=True)
class RecurringSpec:
    merchant_key: str
    account_key: str
    amount_paise: int
    day_of_month: int
    metadata: dict[str, str] = field(default_factory=dict)
    active_from_months_ago: int = OLDEST_MONTH
    active_until_months_ago: int = 0


@dataclass(frozen=True)
class VariableSpendSpec:
    category: str
    merchant_keys: tuple[str, ...]
    account_key: str
    monthly_target_paise: int
    transactions_per_month: int
    weekend_multiplier: float = 1.0
    is_credit: bool = False
    # Compounding month-on-month change, e.g. 0.15 for spending that creeps up 15% a month.
    growth_per_month: float = 0.0
    active_from_months_ago: int = OLDEST_MONTH
    active_until_months_ago: int = 0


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
class GoalSpec:
    """A goal the person set in an earlier conversation, before the generated window ends."""

    description: str
    target_paise: int
    target_months_ahead: int
    set_months_ago: int
    already_saved_paise: int = 0


@dataclass(frozen=True)
class MemberSpec:
    name: str
    relation: str  # MemberRelation
    birth_year: int
    is_dependent: bool = False
    earns: bool = False


@dataclass(frozen=True)
class HoldingSpec:
    """A holding valued at each month end: last month's value grown by the month's return,
    plus that month's contribution (which matches the SIP or transfer in the transactions)."""

    asset_class: str  # AssetClass
    name: str
    source: str  # cas_cams, cas_nsdl, broker_statement, epf_passbook, bank_statement
    start_value_paise: int  # twelve months ago
    monthly_contribution_paise: int = 0
    annual_return: float = 0.0
    monthly_volatility: float = 0.0
    identifier: str | None = None
    contributes_from_months_ago: int = OLDEST_MONTH
    goal_index: int | None = None  # links to profile.goals[goal_index]


@dataclass(frozen=True)
class LoanSpec:
    kind: str  # LoanKind
    lender: str
    principal_paise: int
    annual_rate: float
    tenure_months: int
    started_months_ago: int
    source: str = "loan_statement"


@dataclass(frozen=True)
class PolicySpec:
    kind: str  # PolicyKind
    insurer: str
    cover_paise: int
    premium_paise: int | None
    premium_frequency: str | None
    insured: tuple[str, ...]  # member names
    source: str = "policy_document"
    employer_provided: bool = False
    nominee_set: bool | None = True
    started_years_ago: int = 1
    term_years: int | None = None


@dataclass(frozen=True)
class ProfileDefinition:
    code: str
    name: str
    story: str
    accounts: tuple[AccountSpec, ...]
    recurring: tuple[RecurringSpec, ...]
    variable_spend: tuple[VariableSpendSpec, ...]
    bills: tuple[BillSpec, ...]
    one_offs: tuple[OneOffSpec, ...] = ()
    goals: tuple[GoalSpec, ...] = ()
    # The whole picture (Phase D). Each person has different coverage on purpose, so every
    # layer of the app gets exercised: some have no investment data, some only told us.
    members: tuple[MemberSpec, ...] = ()
    holdings: tuple[HoldingSpec, ...] = ()
    loans: tuple[LoanSpec, ...] = ()
    policies: tuple[PolicySpec, ...] = ()
    facts: tuple[tuple[str, object], ...] = ()


def rs(value: int | str) -> int:
    return rupees_to_paise(value)


FOOD = ("swiggy", "zomato")
GROCERIES = ("blinkit", "bigbasket", "instamart")
RIDES = ("uber", "ola", "metro")
FRIENDS = ("friend_transfer", "friend_transfer_2")


PROFILES: dict[str, ProfileDefinition] = {
    "A": ProfileDefinition(
        code="A",
        name="Salaried 28, a few years in",
        story=(
            "Steady salary, rent and a SIP. Saving towards a house. Food delivery spikes on "
            "weekends, and a ₹299 app subscription hasn't been used in months."
        ),
        accounts=(
            AccountSpec("savings", "HDFC Savings", AccountKind.SAVINGS, rs(185000), "HDFC", "4821"),
            AccountSpec(
                "credit",
                "HDFC Millennia Credit Card",
                AccountKind.CREDIT_CARD,
                0,
                "HDFC_CARD",
                "4417",
                credit_limit_paise=rs(200000),
                statement_day=18,
                paid_from="savings",
            ),
        ),
        recurring=(
            RecurringSpec("salary_acme", "savings", rs(140000), 1),
            # Where the rest of the salary goes: the house fund.
            RecurringSpec("house_fund_rd", "savings", -rs(42000), 3),
            RecurringSpec("rent", "savings", -rs(35000), 5),
            RecurringSpec("sip", "savings", -rs(15000), 10),
            RecurringSpec("term_insurance", "savings", -rs(2500), 15),
            RecurringSpec("gym", "credit", -rs(2000), 7),
            RecurringSpec("netflix", "credit", -rs(649), 12),
            RecurringSpec("spotify", "credit", -rs(119), 16),
            RecurringSpec("prime", "credit", -rs(125), 21),
            RecurringSpec(
                "mindfulness", "credit", -rs(299), 19, metadata={"last_used_days_ago": "125"}
            ),
        ),
        variable_spend=(
            VariableSpendSpec("food_delivery", FOOD, "credit", rs(8000), 14, 3.0),
            VariableSpendSpec("groceries", GROCERIES, "credit", rs(6000), 7),
            VariableSpendSpec("transport", RIDES, "savings", rs(3000), 10),
            VariableSpendSpec(
                "shopping_discretionary", ("amazon", "myntra"), "credit", rs(6000), 4
            ),
            VariableSpendSpec("dining_out", ("restaurant", "cafe"), "credit", rs(4500), 4, 1.8),
            VariableSpendSpec("friend_transfer", FRIENDS, "savings", rs(2500), 4),
        ),
        bills=(
            BillSpec("Rent", "savings", rs(35000), 5),
            BillSpec("Mutual fund SIP", "savings", rs(15000), 10),
            BillSpec("Term insurance", "savings", rs(2500), 15),
            BillSpec("Netflix", "credit", rs(649), 12),
        ),
        members=(MemberSpec("Arjun", "self", 1998, earns=True),),
        holdings=(
            HoldingSpec(
                "equity_mutual_fund",
                "Nifty 50 Index Fund - Direct Growth",
                "cas_cams",
                rs(420000),
                rs(15000),
                annual_return=0.12,
                monthly_volatility=0.03,
                identifier="FOLIO 9123456/71",
            ),
            HoldingSpec(
                "recurring_deposit",
                "Recurring deposit (house fund)",
                "bank_statement",
                0,
                rs(42000),
                annual_return=0.068,
            ),
            HoldingSpec(
                "epf",
                "Employees' Provident Fund",
                "epf_passbook",
                rs(260000),
                rs(11600),
                annual_return=0.0825,
                identifier="UAN XXXXXXXX4410",
            ),
        ),
        policies=(
            PolicySpec(
                "term_life",
                "Term insurer",
                rs(10000000),
                rs(2500),
                "monthly",
                ("Arjun",),
                started_years_ago=2,
                term_years=35,
            ),
            PolicySpec(
                "health",
                "Employer group cover",
                rs(500000),
                None,
                None,
                ("Arjun",),
                source="employer",
                employer_provided=True,
                nominee_set=None,
            ),
        ),
    ),
    "B": ProfileDefinition(
        code="B",
        name="Salaried 29, carrying a credit card balance",
        story=(
            "Has carried a card balance of about ₹1 lakh for months and pays a fixed ₹12,500 "
            "each cycle, more than the minimum. But roughly a quarter of it goes on interest and "
            "GST, and new spending on the card keeps the balance from shrinking. A phone bought "
            "on the card three months ago added to it."
        ),
        accounts=(
            AccountSpec(
                "savings",
                "ICICI Savings",
                AccountKind.SAVINGS,
                rs(38000),
                "ICICI",
                "7710",
                upi_app="PhonePe",
            ),
            AccountSpec(
                "credit",
                "ICICI Amazon Pay Credit Card",
                AccountKind.CREDIT_CARD,
                rs(92000),
                "ICICI_CARD",
                "3008",
                credit_limit_paise=rs(150000),
                statement_day=12,
                pays="fixed",
                fixed_payment_paise=rs(12500),
                paid_from="savings",
            ),
        ),
        recurring=(
            RecurringSpec("salary_northstar", "savings", rs(95000), 1),
            RecurringSpec("parents_b", "savings", -rs(31000), 2),
            RecurringSpec("rent_upi", "savings", -rs(26000), 4),
            RecurringSpec("personal_loan", "savings", -rs(9500), 7),
            RecurringSpec("airtel", "savings", -rs(799), 20),
            RecurringSpec("netflix", "credit", -rs(649), 12),
            RecurringSpec("spotify", "credit", -rs(119), 16),
        ),
        variable_spend=(
            VariableSpendSpec("food_delivery", FOOD, "credit", rs(4500), 10, 2.0),
            VariableSpendSpec("groceries", GROCERIES, "savings", rs(7000), 9),
            VariableSpendSpec(
                "shopping_discretionary", ("amazon", "flipkart"), "credit", rs(3500), 3
            ),
            VariableSpendSpec("dining_out", ("restaurant", "cafe"), "savings", rs(3500), 4, 1.5),
            VariableSpendSpec("transport", ("uber", "ola"), "savings", rs(3000), 9),
            VariableSpendSpec("friend_transfer", FRIENDS, "savings", rs(2000), 3),
        ),
        bills=(
            BillSpec("Rent", "savings", rs(26000), 4),
            BillSpec("Personal loan EMI", "savings", rs(9500), 7),
            BillSpec("Airtel postpaid", "savings", rs(799), 20),
        ),
        one_offs=(OneOffSpec("electronics", "credit", -rs(32000), 3, 17),),
        # No investment statements and no policy documents: those layers are unknown.
        members=(MemberSpec("Bhavna", "self", 1997, earns=True),),
        loans=(
            # ₹2.72 lakh at 15.5% over 3 years: an EMI of ₹9,500, as in the bank statement.
            LoanSpec("personal", "Personal loan lender", rs(272000), 0.155, 36, 14),
        ),
    ),
    "C": ProfileDefinition(
        code="C",
        name="Freelancer 26, irregular income",
        story=(
            "Income arrives in uneven client payments, some by NEFT and some by UPI. Several "
            "software subscriptions on the card, a laptop bought three months ago."
        ),
        accounts=(
            AccountSpec(
                "savings",
                "SBI Savings",
                AccountKind.SAVINGS,
                rs(97000),
                "SBI",
                "3392",
                upi_app="PhonePe",
            ),
            AccountSpec(
                "credit",
                "SBI SimplyCLICK Credit Card",
                AccountKind.CREDIT_CARD,
                0,
                "SBI_CARD",
                "9054",
                credit_limit_paise=rs(80000),
                statement_day=3,
                paid_from="savings",
            ),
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
                ("client_payment", "client_payment_upi"),
                "savings",
                rs(95000),
                3,
                is_credit=True,
            ),
            VariableSpendSpec("family_transfer", ("parents_c",), "savings", rs(15000), 1),
            VariableSpendSpec("investment_other", ("mf_lumpsum",), "savings", rs(40000), 1),
            VariableSpendSpec("food_delivery", FOOD, "credit", rs(9000), 14, 2.5),
            VariableSpendSpec("groceries", ("blinkit", "instamart"), "credit", rs(5000), 7),
            VariableSpendSpec("transport", ("uber", "ola"), "savings", rs(3500), 9),
            VariableSpendSpec("friend_transfer", FRIENDS, "savings", rs(6000), 8),
            VariableSpendSpec("shopping_discretionary", ("amazon",), "credit", rs(7000), 4),
        ),
        bills=(
            BillSpec("Rent", "savings", rs(18000), 5),
            BillSpec("Adobe", "credit", rs(2200), 11),
            BillSpec("Figma", "credit", rs(1200), 9),
            BillSpec("Notion", "credit", rs(800), 7),
        ),
        one_offs=(OneOffSpec("electronics", "credit", -rs(58000), 3, 14),),
        # Only what they told us: a rough investments figure, and no health cover.
        members=(MemberSpec("Chirag", "self", 2000, earns=True),),
        facts=(
            ("investments_estimate_paise", rs(600000)),
            ("has_health_insurance", False),
        ),
    ),
    "D": ProfileDefinition(
        code="D",
        name="Recent earner 23, first job four months ago",
        story=(
            "An internship stipend and help from family until four months ago, then a first "
            "salary. Rent started with the job. A first credit card two months ago, and most "
            "spending moved onto it. Food delivery is growing every month. Sends money home. "
            "No budget, a couple of months of essentials in the bank, no investments beyond EPF."
        ),
        accounts=(
            AccountSpec(
                "savings",
                "Kotak 811 Savings",
                AccountKind.SAVINGS,
                rs(26000),
                "KOTAK",
                "6150",
                upi_app="Paytm",
            ),
            AccountSpec(
                "credit",
                "HDFC Swiggy Credit Card",
                AccountKind.CREDIT_CARD,
                0,
                "HDFC_CARD",
                "2290",
                credit_limit_paise=rs(50000),
                statement_day=20,
                paid_from="savings",
                opened_months_ago=2,
            ),
        ),
        recurring=(
            RecurringSpec(
                "internship_stipend",
                "savings",
                rs(18000),
                2,
                active_from_months_ago=7,
                active_until_months_ago=4,
            ),
            RecurringSpec("family_support", "savings", rs(20000), 3, active_until_months_ago=8),
            RecurringSpec("salary_brightpath", "savings", rs(62000), 1, active_from_months_ago=3),
            RecurringSpec("rent_upi", "savings", -rs(18000), 5, active_from_months_ago=3),
            RecurringSpec("parents_d", "savings", -rs(10000), 2, active_from_months_ago=3),
            RecurringSpec("laptop_emi", "savings", -rs(4500), 14, active_from_months_ago=3),
            RecurringSpec("spotify", "savings", -rs(119), 16),
            RecurringSpec("netflix", "savings", -rs(199), 12, active_until_months_ago=2),
            RecurringSpec("netflix", "credit", -rs(199), 12, active_from_months_ago=1),
        ),
        variable_spend=(
            # Before the card: everything by UPI from savings.
            VariableSpendSpec(
                "food_delivery",
                FOOD,
                "savings",
                rs(2500),
                9,
                3.2,
                # Twelve months of compounding: ~₹2,500 as a student to ~₹7,000 by month 2.
                growth_per_month=0.12,
                active_until_months_ago=2,
            ),
            VariableSpendSpec(
                "shopping_discretionary",
                ("amazon", "myntra"),
                "savings",
                rs(2500),
                2,
                active_until_months_ago=2,
            ),
            # After the card: food and shopping on it, and growing.
            VariableSpendSpec(
                "food_delivery",
                FOOD,
                "credit",
                rs(8000),
                16,
                3.2,
                growth_per_month=0.18,
                active_from_months_ago=1,
            ),
            VariableSpendSpec(
                "shopping_discretionary",
                ("amazon", "myntra"),
                "credit",
                rs(6500),
                4,
                active_from_months_ago=1,
            ),
            VariableSpendSpec("groceries", ("blinkit", "instamart"), "savings", rs(3000), 6),
            VariableSpendSpec("transport", ("uber", "metro"), "savings", rs(3500), 12),
            VariableSpendSpec("leisure", ("bookmyshow",), "savings", rs(1500), 2, 2.0),
            VariableSpendSpec("dining_out", ("cafe", "restaurant"), "savings", rs(3000), 5, 2.0),
            VariableSpendSpec("friend_transfer", FRIENDS, "savings", rs(2500), 5),
        ),
        bills=(
            BillSpec("Rent", "savings", rs(18000), 5),
            BillSpec("Laptop EMI", "savings", rs(4500), 14),
        ),
        members=(MemberSpec("Divya", "self", 2003, earns=True),),
        holdings=(
            HoldingSpec(
                "epf",
                "Employees' Provident Fund",
                "epf_passbook",
                0,
                rs(7400),
                annual_return=0.0825,
                contributes_from_months_ago=3,
                identifier="UAN XXXXXXXX7731",
            ),
        ),
        loans=(LoanSpec("consumer_durable", "Laptop no-cost EMI", rs(54000), 0.0, 12, 3),),
        policies=(
            PolicySpec(
                "health",
                "Employer group cover",
                rs(300000),
                None,
                None,
                ("Divya",),
                source="employer",
                employer_provided=True,
                nominee_set=None,
            ),
        ),
    ),
    "E": ProfileDefinition(
        code="E",
        name="Salaried 33, stable and saving well",
        story=(
            "High income, two savings accounts and two cards paid in full every month, a large "
            "SIP and insurance. Nothing is wrong: Vitta shouldn't invent problems. One big "
            "holiday booking three months ago. Saving for a Europe trip: ₹25,000 a month into an "
            "RD, on track."
        ),
        accounts=(
            AccountSpec("hdfc", "HDFC Savings", AccountKind.SAVINGS, rs(420000), "HDFC", "1029"),
            AccountSpec("kotak", "Kotak Savings", AccountKind.SAVINGS, rs(185000), "KOTAK", "5567"),
            AccountSpec(
                "credit",
                "HDFC Regalia Credit Card",
                AccountKind.CREDIT_CARD,
                0,
                "HDFC_CARD",
                "8812",
                credit_limit_paise=rs(500000),
                statement_day=25,
                paid_from="hdfc",
            ),
            AccountSpec(
                "amex",
                "Amex Membership Rewards Card",
                AccountKind.CREDIT_CARD,
                0,
                "AMEX",
                "41006",
                credit_limit_paise=rs(400000),
                statement_day=9,
                paid_from="hdfc",
            ),
        ),
        recurring=(
            RecurringSpec("salary_northstar", "hdfc", rs(250000), 1),
            RecurringSpec("parents_e", "hdfc", -rs(20000), 2),
            RecurringSpec("ppf_deposit", "hdfc", -rs(12500), 6),
            RecurringSpec("rent", "hdfc", -rs(50000), 5),
            RecurringSpec("sip", "hdfc", -rs(30000), 10),
            RecurringSpec("term_insurance", "hdfc", -rs(5000), 15),
            RecurringSpec("health_insurance", "kotak", -rs(2100), 18),
            RecurringSpec("europe_trip_rd", "hdfc", -rs(25000), 3, active_from_months_ago=4),
            RecurringSpec("gym", "amex", -rs(4500), 7),
            RecurringSpec("netflix", "credit", -rs(649), 12),
            RecurringSpec("spotify", "credit", -rs(119), 16),
            RecurringSpec("prime", "credit", -rs(125), 21),
            RecurringSpec("notion", "amex", -rs(800), 7),
            RecurringSpec("adobe", "amex", -rs(2200), 11),
        ),
        variable_spend=(
            VariableSpendSpec("dining_out", ("restaurant", "cafe"), "amex", rs(16000), 10, 2.0),
            VariableSpendSpec("food_delivery", FOOD, "credit", rs(9000), 12, 2.0),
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
            BillSpec("Health insurance", "kotak", rs(2100), 18),
        ),
        one_offs=(
            OneOffSpec("makemytrip", "amex", -rs(145000), 3, 9),
            OneOffSpec("lic_premium", "hdfc", -rs(48000), 7, 14),
        ),
        goals=(GoalSpec("Europe trip", rs(300000), 10, 4),),
        members=(
            MemberSpec("Esha", "self", 1993, earns=True),
            MemberSpec("Karan", "spouse", 1992, is_dependent=True),
            MemberSpec("Mira", "child", 2023, is_dependent=True),
            MemberSpec("Lata", "parent", 1962, is_dependent=True),
        ),
        holdings=(
            HoldingSpec(
                "equity_mutual_fund",
                "Flexi Cap Fund - Direct Growth",
                "cas_cams",
                rs(1400000),
                rs(30000),
                annual_return=0.13,
                monthly_volatility=0.045,
                identifier="FOLIO 4471209/18",
            ),
            HoldingSpec(
                "debt_mutual_fund",
                "Short Duration Debt Fund - Direct Growth",
                "cas_cams",
                rs(300000),
                annual_return=0.07,
                monthly_volatility=0.004,
                identifier="FOLIO 4471209/22",
            ),
            HoldingSpec(
                "stock",
                "Listed shares (12 companies)",
                "cas_nsdl",
                rs(400000),
                annual_return=0.11,
                monthly_volatility=0.06,
                identifier="DP IN30XXXX5521",
            ),
            HoldingSpec(
                "ppf",
                "Public Provident Fund",
                "bank_statement",
                rs(600000),
                rs(12500),
                annual_return=0.071,
            ),
            HoldingSpec(
                "epf",
                "Employees' Provident Fund",
                "epf_passbook",
                rs(900000),
                rs(21600),
                annual_return=0.0825,
                identifier="UAN XXXXXXXX2208",
            ),
            HoldingSpec(
                "fixed_deposit",
                "Fixed deposit",
                "bank_statement",
                rs(300000),
                annual_return=0.071,
            ),
            HoldingSpec(
                "gold",
                "Sovereign gold bonds",
                "cas_nsdl",
                rs(150000),
                annual_return=0.09,
                monthly_volatility=0.03,
            ),
            HoldingSpec(
                "recurring_deposit",
                "Recurring deposit (Europe trip)",
                "bank_statement",
                0,
                rs(25000),
                annual_return=0.068,
                contributes_from_months_ago=4,
                goal_index=0,
            ),
        ),
        policies=(
            PolicySpec(
                "term_life",
                "Term insurer",
                rs(20000000),
                rs(5000),
                "monthly",
                ("Esha",),
                started_years_ago=4,
                term_years=30,
            ),
            PolicySpec(
                "health",
                "Health insurer (family floater)",
                rs(1000000),
                rs(2100),
                "monthly",
                ("Esha", "Karan", "Mira"),
                started_years_ago=3,
            ),
            PolicySpec(
                "health",
                "Employer group cover",
                rs(500000),
                None,
                None,
                ("Esha", "Karan"),
                source="employer",
                employer_provided=True,
                nominee_set=None,
            ),
            # Bought by her parents years ago: insurance and investment mixed, and costly.
            PolicySpec(
                "endowment",
                "Endowment policy",
                rs(500000),
                rs(48000),
                "yearly",
                ("Esha",),
                nominee_set=False,
                started_years_ago=9,
                term_years=20,
            ),
        ),
    ),
}
