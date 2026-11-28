from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from app.tools.finance import (
    analyze_spending,
    compare_periods,
    get_balance,
    get_goals,
    get_transactions,
    simulate_purchase,
    upcoming_bills_report,
)
from app.tools.schemas import (
    AnalyzeSpendingInput,
    ComparePeriodsInput,
    EmptyInput,
    GetGoalsInput,
    GetTransactionsInput,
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
            "simulate_purchase",
            "Evaluate purchase headroom against balances, bills, and active goals.",
            SimulatePurchaseInput,
            simulate_purchase,
        ),
    )
}
