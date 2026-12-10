import uuid
from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class ToolModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class EmptyInput(ToolModel):
    pass


class BalanceAccount(ToolModel):
    account_id: uuid.UUID
    name: str
    kind: str
    # Savings: money available. Credit card: what's owed right now.
    current_balance_paise: int
    institution: str | None = None
    account_mask: str | None = None  # last digits, as statements and SMS show them
    credit_limit_paise: int | None = None
    available_credit_paise: int | None = None


class BalanceReport(ToolModel):
    accounts: list[BalanceAccount]
    total_savings_paise: int
    total_credit_card_outstanding_paise: int
    net_position_paise: int


class TransactionOrder(StrEnum):
    ASC = "asc"
    DESC = "desc"


class GetTransactionsInput(ToolModel):
    date_from: date | None = None
    date_to: date | None = None
    category: str | None = None
    merchant: str | None = None
    account_id: uuid.UUID | None = None
    min_amount_paise: int | None = None
    max_amount_paise: int | None = None
    limit: int = Field(default=50, ge=1, le=500)
    order: TransactionOrder = TransactionOrder.DESC


class TransactionView(ToolModel):
    transaction_id: uuid.UUID
    account_id: uuid.UUID
    amount_paise: int
    occurred_at: datetime
    description: str
    category: str | None
    merchant: str | None
    is_recurring: bool
    channel: str | None = None  # upi, card, neft, imps, nach, bbps, ...
    counterparty: str | None = None  # UPI ID, payee or card merchant string


class UpcomingBillsInput(ToolModel):
    horizon_days: int = Field(default=30, ge=1, le=365)


class BillView(ToolModel):
    bill_id: uuid.UUID
    name: str
    amount_paise: int
    next_expected_at: datetime
    frequency: str


class CardDueView(ToolModel):
    """A credit card's latest statement and how much of it is still to pay."""

    account_id: uuid.UUID
    card_name: str
    statement_period_end: date
    due_date: date
    total_due_paise: int
    minimum_due_paise: int
    paid_since_statement_paise: int
    still_due_paise: int
    status: Literal["unpaid", "part_paid", "paid"]


class UpcomingBillsReport(ToolModel):
    """What the agent gets: the bills plus their total, summed in code so the model never adds."""

    horizon_days: int
    bills: list[BillView]
    total_paise: int
    # The same total split at the end of the current India month. "How much can I save this
    # month" already allows for the first part, so the second is what's left to plan for.
    due_this_month_paise: int
    due_after_this_month_paise: int
    # Card statements due in the window (or overdue) and not yet paid in full. Kept apart from
    # the bills above: card spending is already counted when it happens.
    card_dues: list[CardDueView] = Field(default_factory=list)


class GetGoalsInput(ToolModel):
    status: Literal["active", "completed", "abandoned"] = "active"


class GoalView(ToolModel):
    goal_id: uuid.UUID
    description: str
    target_amount_paise: int | None
    target_date: date | None
    progress_amount_paise: int | None
    status: str


class SpendingWindow(StrEnum):
    LAST_MONTH = "last_month"
    LAST_3_MONTHS = "last_3_months"
    LAST_6_MONTHS = "last_6_months"
    THIS_MONTH_SO_FAR = "this_month_so_far"


class AnalyzeSpendingInput(ToolModel):
    window: SpendingWindow = SpendingWindow.LAST_3_MONTHS


class CategorySpend(ToolModel):
    category: str
    amount_paise: int
    share_pct: float
    mom_change_pct: float | None


class MerchantSpend(ToolModel):
    merchant: str
    count: int
    amount_paise: int
    mom_change_pct: float | None


class RecurringCharge(ToolModel):
    merchant: str
    monthly_amount_paise: int
    last_charged_at: datetime
    dormant_days: int


class WeekdayVsWeekendSpike(ToolModel):
    kind: Literal["weekday_vs_weekend_spike"] = "weekday_vs_weekend_spike"
    category: str
    weekend_multiplier: float
    sample_size: int


class DormantSubscription(ToolModel):
    kind: Literal["dormant_subscription"] = "dormant_subscription"
    merchant: str
    amount_paise: int
    last_used_days_ago: int


class CategoryMoMSpike(ToolModel):
    kind: Literal["category_mom_spike"] = "category_mom_spike"
    category: str
    previous_amount_paise: int
    current_amount_paise: int
    pct_change: float


class SmallRecurringDrainTotal(ToolModel):
    kind: Literal["small_recurring_drain_total"] = "small_recurring_drain_total"
    count: int
    monthly_total_paise: int
    examples: list[str]


class LargeOneTimeSpend(ToolModel):
    kind: Literal["large_one_time_spend"] = "large_one_time_spend"
    amount_paise: int
    occurred_at: datetime
    merchant: str
    category: str


class NewMerchantHighSpend(ToolModel):
    kind: Literal["new_merchant_high_spend"] = "new_merchant_high_spend"
    merchant: str
    total_paise: int
    first_seen_at: datetime


SpendingPattern = Annotated[
    WeekdayVsWeekendSpike
    | DormantSubscription
    | CategoryMoMSpike
    | SmallRecurringDrainTotal
    | LargeOneTimeSpend
    | NewMerchantHighSpend,
    Field(discriminator="kind"),
]


class SpendingAnalysis(ToolModel):
    window: SpendingWindow
    date_from: date
    date_to: date
    total_spend_paise: int
    by_category: list[CategorySpend]
    by_merchant_top_10: list[MerchantSpend]
    recurring_charges: list[RecurringCharge]
    patterns_detected: list[SpendingPattern]


class ComparePeriodsInput(ToolModel):
    period_a: SpendingWindow
    period_b: SpendingWindow


class CategoryDifference(ToolModel):
    category: str
    amount_diff_paise: int
    pct_change: float | None


class PeriodComparison(ToolModel):
    period_a: SpendingAnalysis
    period_b: SpendingAnalysis
    diff_by_category: list[CategoryDifference]
    notable_changes: list[str]


class SimulatePurchaseInput(ToolModel):
    amount_paise: int = Field(gt=0)
    purchase_date: date | None = Field(
        default=None,
        description="Only if the user says when they will buy. Leave null to check buying "
        "today. Never copy a goal's or bill's date here.",
    )


class SavingsRoom(ToolModel):
    """How much this month can realistically go to savings. Every part is computed in code."""

    month: str  # YYYY-MM
    days_left_in_month: int
    income_this_month_paise: int
    spent_so_far_paise: int
    bills_still_due_paise: int
    expected_everyday_spending_paise: int  # rest of the month, from the last 3 months' average
    room_before_goals_paise: int
    goal_contributions_due_paise: int
    room_after_goals_paise: int
    notes: list[str]


class AffordabilityCheck(ToolModel):
    purchase_amount_paise: int
    current_balance_paise: int
    # Savings minus credit-card balances: what the headroom below is computed from.
    available_after_card_balances_paise: int
    committed_outflows_paise: int
    goal_buffer_needed_paise: int
    headroom_after_purchase_paise: int
    verdict: Literal["comfortable", "tight", "risky", "blocked"]
    reasoning_blocks: list[str]


Envelope = Literal["food", "groceries", "shopping", "transport", "fun", "other"]


class BudgetLineView(ToolModel):
    envelope: Envelope
    label: str
    budget_paise: int
    typical_month_paise: int  # average of the last three complete months
    spent_this_month_paise: int
    used_pct: int
    # Spending so far scaled to a whole month; None in the first days, when it means little.
    on_pace_for_paise: int | None
    status: Literal["ok", "watch", "over"]
    source: Literal["proposed", "user"]


class BudgetReport(ToolModel):
    """The monthly budget for flexible spending, and how this month is going against it.

    Fixed costs (rent, EMIs, insurance) and savings (SIPs) aren't budgeted; they're shown as
    context. Everything is computed in code.
    """

    status: Literal["proposed", "active"]
    month: str  # e.g. "November 2026"
    days_left_in_month: int
    typical_income_paise: int
    typical_fixed_costs_paise: int
    savings_set_aside_paise: int
    room_for_flexible_paise: int  # income - fixed costs - savings set-aside
    total_budget_paise: int
    lines: list[BudgetLineView]
    warnings: list[str]
    notes: list[str]


class BudgetChange(ToolModel):
    envelope: Envelope
    amount_rupees: int = Field(ge=0, le=10_000_000, description="The new monthly amount in rupees.")


class SetBudgetInput(ToolModel):
    changes: list[BudgetChange] = Field(
        default_factory=list,
        description="Envelopes the user asked to change. Leave empty when they simply accept "
        "the proposed budget as it is.",
    )


class GoalProgressView(ToolModel):
    goal_id: uuid.UUID
    description: str
    target_amount_paise: int | None
    target_date: date | None
    saved_paise: int  # what they had when the goal was set + matched transfers since
    remaining_paise: int | None
    months_left: int | None
    needed_per_month_paise: int | None
    recent_monthly_paise: int  # matched transfers per month, last three months on average
    # no_date: an amount but no date, so there is no pace to be on track or behind against.
    status: Literal["on_track", "behind", "done", "no_target", "no_date"]


class SavingsPlan(ToolModel):
    """How much the user is saving each month, against their target and their goals."""

    monthly_target_paise: int
    target_source: Literal["user", "suggested"]  # suggested: 20% of usual income
    typical_income_paise: int
    saved_this_month_paise: int  # SIPs and transfers into savings so far this month
    typical_monthly_saving_paise: int  # median of the last three complete months
    still_to_save_this_month_paise: int
    goals: list[GoalProgressView]
    goals_need_per_month_paise: int
    target_covers_goals: bool
    notes: list[str]


class SetSavingsTargetInput(ToolModel):
    amount_rupees: int = Field(
        ge=0, le=10_000_000, description="How much the user wants to save each month, in rupees."
    )


PriorityKey = Literal[
    "starter_buffer",
    "high_interest_debt",
    "emergency_fund",
    "insurance",
    "long_term_investing",
    "goals",
]


class PriorityStep(ToolModel):
    key: PriorityKey
    title: str
    # done: in place. now: the next step. later: after the next step. check: can't tell from
    # the data, so ask (e.g. whether an employer covers health insurance).
    status: Literal["done", "now", "later", "check"]
    summary: str  # what the data shows, in a sentence, computed in code
    why: str  # why this step sits here in the order


class SavingsPriorities(ToolModel):
    """Where savings should go first, as an ordered checklist computed from the data.

    Categories only: never a specific fund, stock or product (that's regulated advice).
    """

    monthly_essentials_paise: int  # usual fixed costs + groceries + transport
    liquid_savings_paise: int  # savings account balances
    months_covered: float
    emergency_target_months: int  # 6 with irregular income, otherwise 3
    emergency_gap_paise: int
    card_balance_carried_paise: int
    card_interest_last_month_paise: int
    monthly_investing_paise: int  # SIPs and other investments, usual month
    monthly_savings_target_paise: int
    steps: list[PriorityStep]
    next_step: PriorityKey | None  # None when every step is in place
