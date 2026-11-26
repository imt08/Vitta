from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import MemoryKind


class AgentSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IntentKind(StrEnum):
    COLD_START = "cold_start"
    AFFORDABILITY_CHECK = "affordability_check"
    SPENDING_REVIEW = "spending_review"
    GOAL_MENTION = "goal_mention"
    MEMORY_QUERY = "memory_query"
    GENERAL_QUESTION = "general_question"
    CLARIFICATION = "clarification"


class IntentDecision(AgentSchema):
    intent: IntentKind
    confidence: float = Field(ge=0, le=1)
    rationale: str = Field(max_length=300)


class PlannedToolCall(AgentSchema):
    name: str
    arguments: dict[str, object] = Field(default_factory=dict)


class ToolPlan(AgentSchema):
    calls: list[PlannedToolCall] = Field(default_factory=list, max_length=8)


class MemoryCandidate(AgentSchema):
    kind: MemoryKind
    content: str = Field(min_length=3, max_length=500)
    confidence: float = Field(ge=0, le=1)


class GoalAction(StrEnum):
    CREATE = "create"
    UPDATE = "update"


class GoalCandidate(AgentSchema):
    """A savings goal the user stated. Amounts and dates are validated and converted in code."""

    description: str = Field(min_length=2, max_length=200)
    target_amount_rupees: int | None = Field(
        description="Whole rupees, e.g. 200000 for '2 lakh'. Null if no amount was stated."
    )
    target_date: str | None = Field(
        description="YYYY-MM-DD, resolved against today's date. Null if no date was stated."
    )
    action: GoalAction
    matches_goal_id: str | None = Field(
        description="ID of the existing active goal this updates. Null when creating."
    )


class MemoryExtraction(AgentSchema):
    candidates: list[MemoryCandidate] = Field(default_factory=list, max_length=3)
    goals: list[GoalCandidate] = Field(default_factory=list, max_length=2)


@dataclass(frozen=True)
class ModelUsage:
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass(frozen=True)
class ModelResult[T]:
    value: T
    usage: ModelUsage = ModelUsage()
