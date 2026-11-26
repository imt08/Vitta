"""Turn goal candidates from the extractor into Goal rows.

The LLM only proposes (description, rupees, ISO date, create/update). Everything that must be
right every time is done here in code: validating the amount and date, converting rupees to
paise, and deciding whether a candidate updates an existing goal instead of duplicating it.
"""

import re
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta

from app.agent.schemas import GoalAction, GoalCandidate
from app.db.models import Goal
from app.domain.money import rupees_to_paise
from app.repositories.goals import GoalRepository

MAX_GOAL_RUPEES = 100_000_000  # ₹10 crore. Anything larger is almost certainly a parse error.
MAX_GOAL_YEARS = 50
_FILLER = {"my", "a", "an", "the", "for", "to", "of", "our"}


@dataclass(frozen=True)
class GoalWriteResult:
    goal: Goal
    action: str  # "created" | "updated"
    dropped: list[str] = field(default_factory=list)  # fields rejected by validation


def _key(description: str) -> str:
    words = re.findall(r"[a-z0-9]+", description.casefold())
    return " ".join(word for word in words if word not in _FILLER)


def _same_goal(a: str, b: str) -> bool:
    key_a, key_b = _key(a), _key(b)
    return bool(key_a and key_b) and (key_a == key_b or key_a in key_b or key_b in key_a)


def validated_amount_paise(rupees: int | None) -> int | None:
    if rupees is None or rupees <= 0 or rupees > MAX_GOAL_RUPEES:
        return None
    return rupees_to_paise(rupees)


def validated_date(value: str | None, today: date) -> date | None:
    if not value:
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed < today or parsed > today + timedelta(days=365 * MAX_GOAL_YEARS):
        return None
    return parsed


def _match(candidate: GoalCandidate, active: list[Goal]) -> Goal | None:
    if candidate.action == GoalAction.UPDATE and candidate.matches_goal_id:
        try:
            wanted = uuid.UUID(candidate.matches_goal_id)
        except ValueError:
            wanted = None
        by_id = next((goal for goal in active if goal.id == wanted), None)
        if by_id is not None:
            return by_id
    # Whether the model said create or update, never duplicate a goal the user already has.
    return next(
        (goal for goal in active if _same_goal(goal.description, candidate.description)), None
    )


async def apply_goal_candidates(
    repository: GoalRepository,
    candidates: list[GoalCandidate],
    today: date,
) -> list[GoalWriteResult]:
    results: list[GoalWriteResult] = []
    active = await repository.list_active()
    for candidate in candidates:
        amount = validated_amount_paise(candidate.target_amount_rupees)
        target_date = validated_date(candidate.target_date, today)
        dropped = []
        if candidate.target_amount_rupees is not None and amount is None:
            dropped.append(f"target_amount_rupees={candidate.target_amount_rupees}")
        if candidate.target_date and target_date is None:
            dropped.append(f"target_date={candidate.target_date}")

        existing = _match(candidate, active)
        if existing is not None:
            goal = await repository.update(existing, amount, target_date)
            results.append(GoalWriteResult(goal, "updated", dropped))
        else:
            goal = await repository.create(candidate.description.strip(), amount, target_date)
            active.append(goal)
            results.append(GoalWriteResult(goal, "created", dropped))
    return results
