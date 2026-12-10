from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from app.metrics.profile import financial_profile_tool
from app.tools.budget import budget_report, set_budget
from app.tools.decisions import (
    PrepayOrInvestInput,
    investments_brief,
    prepay_or_invest,
    protection_view,
)
from app.tools.finance import (
    analyze_spending,
    compare_periods,
    estimate_savings_room,
    get_balance,
    get_goals,
    get_transactions,
    simulate_purchase,
    upcoming_bills_report,
)
from app.tools.priorities import savings_priorities
from app.tools.savings import savings_plan, set_savings_target
from app.tools.schemas import (
    AnalyzeSpendingInput,
    ComparePeriodsInput,
    EmptyInput,
    GetGoalsInput,
    GetTransactionsInput,
    SetBudgetInput,
    SetSavingsTargetInput,
    SimulatePurchaseInput,
    UpcomingBillsInput,
)

ToolHandler = Callable[..., Awaitable[Any]]


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    input_model: type[BaseModel]
    handler: ToolHandler

    def openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.input_model.model_json_schema(),
            },
        }


FINANCE_TOOLS = {
    definition.name: definition
    for definition in (
        ToolDefinition(
            "get_balance", "Get balances and the user's net cash position.", EmptyInput, get_balance
        ),
        ToolDefinition(
            "get_transactions",
            "Get a bounded, filtered list of the user's transactions.",
            GetTransactionsInput,
            get_transactions,
        ),
        ToolDefinition(
            "get_upcoming_bills",
            "Get expected bills in a future day horizon, with their total.",
            UpcomingBillsInput,
            upcoming_bills_report,
        ),
        ToolDefinition(
            "get_goals", "Get structured user goals by status.", GetGoalsInput, get_goals
        ),
        ToolDefinition(
            "analyze_spending",
            "Aggregate spending and detect deterministic patterns for a time window.",
            AnalyzeSpendingInput,
            analyze_spending,
        ),
        ToolDefinition(
            "compare_periods",
            "Compare category spending between two standard windows.",
            ComparePeriodsInput,
            compare_periods,
        ),
        ToolDefinition(
            "estimate_savings_room",
            "How much the user can realistically save this month: income credited so far, minus "
            "spending so far, bills still due, expected everyday spending for the rest of the "
            "month, and this month's goal contributions.",
            EmptyInput,
            estimate_savings_room,
        ),
        ToolDefinition(
            "get_budget",
            "The user's monthly budget for flexible spending (food, groceries, shopping, "
            "transport, fun and subscriptions, other) and how this month is going against it: "
            "spent so far, pace, and warnings. If they haven't set one, it returns a proposal "
            "built from their usual spending, income, fixed costs and a 20% savings set-aside.",
            EmptyInput,
            budget_report,
        ),
        ToolDefinition(
            "set_budget",
            "Save the user's budget. Changes are new monthly amounts in rupees for named "
            "envelopes. Food covers delivery and eating out; fun covers entertainment, "
            "subscriptions and travel; other covers transfers to friends and gifts. With no "
            "changes, saves the proposed budget as it is. Returns the updated budget.",
            SetBudgetInput,
            set_budget,
        ),
        ToolDefinition(
            "get_savings_plan",
            "How much the user is saving each month (SIPs and transfers into savings) against "
            "their monthly savings target, and each goal's progress: saved so far, what's left, "
            "months left, what it needs per month and whether recent transfers keep it on "
            "track. If no target is set, it suggests 20% of usual income.",
            EmptyInput,
            savings_plan,
        ),
        ToolDefinition(
            "set_savings_target",
            "Save how much the user wants to save each month, in rupees. Returns the updated "
            "savings plan.",
            SetSavingsTargetInput,
            set_savings_target,
        ),
        ToolDefinition(
            "get_savings_priorities",
            "Where the user's savings should go first, as an ordered checklist computed from "
            "their data: a starter buffer, clearing credit card debt, a 3-month emergency fund "
            "(6 with irregular income), health and life cover, regular long-term investing, "
            "then goals. Each step is done, now (the next step), later, or check (can't tell "
            "from the data, e.g. employer health cover).",
            EmptyInput,
            savings_priorities,
        ),
        ToolDefinition(
            "get_financial_profile",
            "The user's whole financial picture: every metric (income, spending, savings rate, "
            "emergency months, card and loan debt, EMIs, investments and asset mix, net worth, "
            "life and health cover, dependents, goals), each with its basis (data, user_stated "
            "or unknown) and what it leaves out, which data layers are present, and twelve "
            "months of history (income, spending, savings rate, net worth). Use it for "
            "questions about the overall picture, trends over months, net worth, investments, "
            "insurance cover, or anything weighing several areas at once.",
            EmptyInput,
            financial_profile_tool,
        ),
        ToolDefinition(
            "get_investments",
            "What the user holds, from their statements: each holding (fund, shares, deposit, "
            "EPF, PPF, gold) with value, amount put in and gain, the asset mix by bucket and "
            "equity share, recurring SIPs and savings transfers a month, and which goal a "
            "holding is for. status says whether holdings are known, only a total the user "
            "told Vitta, or missing (unknown, never zero). Use it for questions about "
            "investments, returns, asset allocation or what to invest in (by category only).",
            EmptyInput,
            investments_brief,
        ),
        ToolDefinition(
            "get_protection",
            "The user's insurance, computed from their policies and household: life cover "
            "against need (about 10x yearly income plus loans, when anyone depends on the "
            "income), health cover person by person (own, family floater, employer-only, "
            "none, or unknown when policies aren't shared), each policy's yearly premium and "
            "cost per lakh of cover (insurance-investment policies flagged as costly), gaps "
            "most important first, renewals in the next 90 days and missing nominees. Use it "
            "for any question about insurance or whether the family is covered. Never name an "
            "insurer or product to buy.",
            EmptyInput,
            protection_view,
        ),
        ToolDefinition(
            "prepay_or_invest",
            "Weigh prepaying a loan against investing the same money, computed from the data: "
            "interest and months saved by prepaying (same EMI, shorter loan), what the money "
            "would grow to in a deposit or broad equity over the loan's remaining term, and a "
            "verdict that also checks earlier priorities (card debt, the emergency fund) first. "
            "Use it for 'prepay the loan or raise my SIP / invest?' questions. Pass the amount "
            "and the loan when the user names them. Lead the answer with its bottom_line.",
            PrepayOrInvestInput,
            prepay_or_invest,
        ),
        ToolDefinition(
            "simulate_purchase",
            "Evaluate purchase headroom against balances, bills, and active goals.",
            SimulatePurchaseInput,
            simulate_purchase,
        ),
    )
}
