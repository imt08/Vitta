import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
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
    BUDGET = "budget"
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


class LLMToolCall(AgentSchema):
    """What the model returns for one call.

    OpenAI's strict structured outputs can't express a free-form object, so arguments travel
    as a JSON string and are parsed in code. Each tool's input model then validates them.
    """

    name: str
    arguments_json: str = Field(
        description='JSON object of arguments for the tool, e.g. {"window": "last_month"}. '
        'Use "{}" when the tool takes no arguments.'
    )

    def to_planned(self) -> PlannedToolCall:
        try:
            parsed = json.loads(self.arguments_json or "{}")
        except json.JSONDecodeError:
            parsed = None
        if not isinstance(parsed, dict):
            # Fails the tool's input validation, so it shows up as a tool error, not a crash.
            parsed = {"_unparseable_arguments": self.arguments_json[:200]}
        return PlannedToolCall(name=self.name, arguments=parsed)


class LLMToolPlan(AgentSchema):
    calls: list[LLMToolCall] = Field(default_factory=list, max_length=8)

    def to_plan(self) -> ToolPlan:
        return ToolPlan(calls=[call.to_planned() for call in self.calls])


class ChartChoice(AgentSchema):
    """Whether a chart goes with the reply, and which. Code built the candidates."""

    chart_id: str | None = Field(
        description="The id of the one chart to show, or null for no chart (the usual answer)."
    )
    reason: str = Field(description="One short sentence on why.")


class MemoryCandidate(AgentSchema):
    kind: MemoryKind
    content: str = Field(min_length=3, max_length=500)
    confidence: float = Field(ge=0, le=1)
    supersedes_memory_id: str | None = Field(
        default=None,
        description="ID of the existing memory this replaces because the user changed or "
        "updated it. Null for a new memory.",
    )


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
    completed_memory_ids: list[str] = Field(
        default_factory=list,
        max_length=3,
        description="IDs of existing commitments the user says are now done.",
    )


@dataclass(frozen=True)
class ExtractionContext:
    """What the memory extractor sees besides the user's message."""

    today: date
    active_goals: Sequence[dict[str, object]] = ()
    # Relevant active memories (id, kind, content), so it can supersede or complete them.
    memories: Sequence[dict[str, object]] = ()
    # The agent's previous reply, so "yes, let's do that" has something to refer to.
    previous_assistant_message: str | None = None
    # Short summary of this turn's tool calls.
    tool_summary: Sequence[dict[str, object]] = ()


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
