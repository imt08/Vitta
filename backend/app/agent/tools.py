import asyncio
import uuid
from collections.abc import Mapping
from time import perf_counter

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.tools.registry import FINANCE_TOOLS, ToolDefinition


def _summary(result: object) -> dict[str, object]:
    if isinstance(result, list):
        return {"shape": "list", "count": len(result)}
    if hasattr(result, "model_dump"):
        data = result.model_dump(mode="json")
        summary: dict[str, object] = {"shape": type(result).__name__}
        for key in (
            "verdict",
            "total_spend_paise",
            "net_position_paise",
            "headroom_after_purchase_paise",
            "total_paise",
            "due_this_month_paise",
            "due_after_this_month_paise",
            "goal_buffer_needed_paise",
            "room_before_goals_paise",
            "room_after_goals_paise",
            "total_budget_paise",
            "monthly_target_paise",
            "emergency_gap_paise",
            "saved_this_month_paise",
        ):
            if key in data:
                summary[key] = data[key]
        return summary
    return {"shape": type(result).__name__}


async def execute_tool(
    name: str,
    arguments: dict[str, object],
    user_id: uuid.UUID,
    session: AsyncSession,
    tools: Mapping[str, ToolDefinition] = FINANCE_TOOLS,
) -> tuple[dict[str, object], int]:
    started = perf_counter()
    definition = tools.get(name)
    if definition is None:
        return {"name": name, "arguments": arguments, "error": "unknown_tool"}, 0
    try:
        validated = definition.input_model.model_validate(arguments)
        result = await asyncio.wait_for(definition.handler(user_id, validated, session), timeout=10)
        serialized: object
        if isinstance(result, list):
            serialized = [
                item.model_dump(mode="json") if hasattr(item, "model_dump") else item
                for item in result
            ]
        elif hasattr(result, "model_dump"):
            serialized = result.model_dump(mode="json")
        else:
            serialized = result
        return {
            "name": name,
            "arguments": arguments,
            "result": serialized,
            "summary": _summary(result),
            "error": None,
        }, round((perf_counter() - started) * 1000)
    except ValidationError as exc:
        error = f"invalid_arguments: {exc.errors(include_url=False)}"
    except TimeoutError:
        error = "tool_timeout"
    except Exception as exc:  # The error is converted into an inspectable tool result.
        error = f"{type(exc).__name__}: {str(exc)[:300]}"
    return {
        "name": name,
        "arguments": arguments,
        "error": error,
    }, round((perf_counter() - started) * 1000)
