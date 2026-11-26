"""Offline checks that every schema we send to OpenAI is valid in strict structured-output mode.

The deterministic local model never talks to OpenAI, so without this a bad schema only shows
up as a 400 on the first real run (that's how the free-form ToolPlan.arguments bug was found).
"""

from typing import Any

import pytest
from openai.lib._pydantic import to_strict_json_schema
from pydantic import BaseModel

from app.agent.schemas import IntentDecision, LLMToolCall, LLMToolPlan, MemoryExtraction

# Every schema passed as `text_format` to responses.parse in OpenAIAgentModel.
LLM_SCHEMAS: list[type[BaseModel]] = [IntentDecision, LLMToolPlan, MemoryExtraction]


def _strict_problems(node: Any, path: str = "$") -> list[str]:
    problems: list[str] = []
    if isinstance(node, dict):
        if node.get("type") == "object":
            if node.get("additionalProperties") is not False:
                problems.append(f"{path}: object without additionalProperties: false")
            properties = node.get("properties", {})
            if set(node.get("required", [])) != set(properties):
                problems.append(f"{path}: not every property is required")
        for key, value in node.items():
            problems += _strict_problems(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            problems += _strict_problems(value, f"{path}[{index}]")
    return problems


@pytest.mark.parametrize("schema", LLM_SCHEMAS, ids=lambda s: s.__name__)
def test_llm_schema_is_strict_compatible(schema: type[BaseModel]) -> None:
    assert _strict_problems(to_strict_json_schema(schema)) == []


def test_tool_arguments_are_parsed_from_json() -> None:
    call = LLMToolCall(name="analyze_spending", arguments_json='{"window": "last_month"}')
    assert call.to_planned().arguments == {"window": "last_month"}
    assert LLMToolCall(name="get_balance", arguments_json="{}").to_planned().arguments == {}
    assert LLMToolCall(name="get_balance", arguments_json="").to_planned().arguments == {}


@pytest.mark.parametrize("raw", ["not json", "[1, 2]", '"a string"'])
def test_unparseable_arguments_become_a_validation_error_not_a_crash(raw: str) -> None:
    planned = LLMToolCall(name="get_balance", arguments_json=raw).to_planned()
    assert planned.arguments == {"_unparseable_arguments": raw}
