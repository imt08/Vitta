import hashlib
import json
import math
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol, cast

from openai import AsyncOpenAI

from app.agent.schemas import (
    IntentDecision,
    IntentKind,
    MemoryCandidate,
    MemoryExtraction,
    ModelResult,
    ModelUsage,
    PlannedToolCall,
    ToolPlan,
)
from app.domain.enums import MemoryKind

SYSTEM_PROMPT = (Path(__file__).parent / "prompts" / "system_v0.1.md").read_text(encoding="utf-8")


class AgentModel(Protocol):
    async def classify(self, message: str) -> ModelResult[IntentDecision]: ...

    async def plan_tools(
        self,
        message: str,
        intent: IntentKind,
        context: dict[str, object],
        tool_schemas: Sequence[dict[str, Any]],
    ) -> ModelResult[ToolPlan]: ...

    async def extract_memories(self, message: str) -> ModelResult[MemoryExtraction]: ...

    async def synthesize(
        self,
        message: str,
        intent: IntentKind,
        context: dict[str, object],
        tool_results: list[dict[str, object]],
        cold_start: bool,
    ) -> ModelResult[str]: ...

    async def embed(self, text: str) -> list[float]: ...

    async def close(self) -> None: ...


def _usage(response: Any) -> ModelUsage:
    usage = getattr(response, "usage", None)
    return ModelUsage(
        input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
        output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
    )


class OpenAIAgentModel:
    def __init__(
        self,
        api_key: str,
        heavy_model: str,
        fast_model: str,
        embedding_model: str,
        embedding_dimensions: int,
    ) -> None:
        self.client = AsyncOpenAI(api_key=api_key)
        self.heavy_model = heavy_model
        self.fast_model = fast_model
        self.embedding_model = embedding_model
        self.embedding_dimensions = embedding_dimensions

    async def _parse(self, model: str, prompt: str, schema: type[Any]) -> ModelResult[Any]:
        response = await self.client.responses.parse(
            model=model,
            input=prompt,
            text_format=schema,
        )
        if response.output_parsed is None:
            raise RuntimeError("The model did not return the required structured output")
        return ModelResult(response.output_parsed, _usage(response))

    async def classify(self, message: str) -> ModelResult[IntentDecision]:
        prompt = (
            "Classify this finance-companion message into exactly one intent. "
            "Use clarification only when the request is genuinely ambiguous.\n\n"
            f"Message: {message}"
        )
        result = await self._parse(self.fast_model, prompt, IntentDecision)
        return cast(ModelResult[IntentDecision], result)

    async def plan_tools(
        self,
        message: str,
        intent: IntentKind,
        context: dict[str, object],
        tool_schemas: Sequence[dict[str, Any]],
    ) -> ModelResult[ToolPlan]:
        prompt = (
            "Plan only the deterministic tools needed to answer the user. Never invent a tool. "
            "Use the exact JSON argument names from the schemas. At most 8 calls.\n\n"
            f"Intent: {intent.value}\nMessage: {message}\n"
            f"Context summary: {json.dumps(context, default=str)[:6000]}\n"
            f"Available tools: {json.dumps(list(tool_schemas), default=str)[:12000]}"
        )
        result = await self._parse(self.heavy_model, prompt, ToolPlan)
        return cast(ModelResult[ToolPlan], result)

    async def extract_memories(self, message: str) -> ModelResult[MemoryExtraction]:
        prompt = (
            "Extract only durable user-stated commitments, preferences, acknowledged patterns, "
            "or important life context. Do not store questions, computed financial facts, "
            "raw chat, or goals with a target amount/date. Be conservative; returning no "
            "candidates is good.\n\n"
            f"Message: {message}"
        )
        result = await self._parse(self.fast_model, prompt, MemoryExtraction)
        return cast(ModelResult[MemoryExtraction], result)

    async def synthesize(
        self,
        message: str,
        intent: IntentKind,
        context: dict[str, object],
        tool_results: list[dict[str, object]],
        cold_start: bool,
    ) -> ModelResult[str]:
        prompt = (
            f"{SYSTEM_PROMPT}\n\n"
            f"Cold start: {cold_start}\nIntent: {intent.value}\nUser message: {message}\n"
            f"Context: {json.dumps(context, default=str)[:10000]}\n"
            f"Tool results: {json.dumps(tool_results, default=str)[:16000]}"
        )
        response = await self.client.responses.create(model=self.heavy_model, input=prompt)
        text = response.output_text.strip()
        if not text:
            raise RuntimeError("The model returned an empty response")
        return ModelResult(text, _usage(response))

    async def embed(self, text: str) -> list[float]:
        response = await self.client.embeddings.create(
            model=self.embedding_model,
            input=text,
            dimensions=self.embedding_dimensions,
        )
        return list(response.data[0].embedding)

    async def close(self) -> None:
        await self.client.close()


def _extract_amount_paise(message: str) -> int | None:
    normalized = message.lower().replace(",", "")
    matches = re.findall(r"(?:₹|rs\.?\s*)?(\d+(?:\.\d+)?)\s*(k|lakh|lac)?", normalized)
    if not matches:
        return None
    amount, suffix = matches[-1]
    multiplier = 1000 if suffix == "k" else 100000 if suffix in {"lakh", "lac"} else 1
    return round(float(amount) * multiplier * 100)


def _format_inr(paise: int) -> str:
    return f"₹{paise / 100:,.2f}"


class LocalAgentModel:
    """Deterministic development model used when no OpenAI key is configured."""

    def __init__(self, embedding_dimensions: int = 1536) -> None:
        self.embedding_dimensions = embedding_dimensions

    async def classify(self, message: str) -> ModelResult[IntentDecision]:
        text = message.lower()
        if any(term in text for term in ("afford", "can i buy", "can i spend", "purchase")):
            intent = IntentKind.AFFORDABILITY_CHECK
        elif any(term in text for term in ("spending", "spent", "money go", "expenses")):
            intent = IntentKind.SPENDING_REVIEW
        elif any(term in text for term in ("remember", "what do you know about me")):
            intent = IntentKind.MEMORY_QUERY
        elif any(term in text for term in ("goal", "save for", "saving for")):
            intent = IntentKind.GOAL_MENTION
        else:
            intent = IntentKind.GENERAL_QUESTION
        return ModelResult(IntentDecision(intent=intent, confidence=0.9, rationale="local rules"))

    async def plan_tools(
        self,
        message: str,
        intent: IntentKind,
        context: dict[str, object],
        tool_schemas: Sequence[dict[str, Any]],
    ) -> ModelResult[ToolPlan]:
        del context, tool_schemas
        calls: list[PlannedToolCall] = []
        if intent == IntentKind.COLD_START:
            calls.append(
                PlannedToolCall(name="analyze_spending", arguments={"window": "last_6_months"})
            )
        elif intent == IntentKind.AFFORDABILITY_CHECK:
            amount = _extract_amount_paise(message)
            if amount is not None:
                calls.append(
                    PlannedToolCall(name="simulate_purchase", arguments={"amount_paise": amount})
                )
        elif intent == IntentKind.SPENDING_REVIEW:
            calls.append(
                PlannedToolCall(name="analyze_spending", arguments={"window": "last_3_months"})
            )
        elif "balance" in message.lower():
            calls.append(PlannedToolCall(name="get_balance"))
        elif "bill" in message.lower():
            calls.append(PlannedToolCall(name="get_upcoming_bills"))
        return ModelResult(ToolPlan(calls=calls))

    async def extract_memories(self, message: str) -> ModelResult[MemoryExtraction]:
        text = message.strip()
        lowered = text.lower()
        candidate: MemoryCandidate | None = None
        if any(phrase in lowered for phrase in ("i prefer", "i don't want", "i do not want")):
            candidate = MemoryCandidate(kind=MemoryKind.PREFERENCE, content=text, confidence=0.9)
        elif any(
            phrase in lowered for phrase in ("i will", "i'm going to", "i plan to", "i promised")
        ):
            candidate = MemoryCandidate(kind=MemoryKind.COMMITMENT, content=text, confidence=0.85)
        elif any(phrase in lowered for phrase in ("i tend to", "i usually", "i always")):
            candidate = MemoryCandidate(kind=MemoryKind.PATTERN, content=text, confidence=0.8)
        elif "remember that" in lowered:
            candidate = MemoryCandidate(kind=MemoryKind.CONTEXT, content=text, confidence=0.85)
        return ModelResult(MemoryExtraction(candidates=[candidate] if candidate else []))

    async def synthesize(
        self,
        message: str,
        intent: IntentKind,
        context: dict[str, object],
        tool_results: list[dict[str, object]],
        cold_start: bool,
    ) -> ModelResult[str]:
        del message
        successful = [item for item in tool_results if item.get("error") is None]
        first_result = successful[0].get("result") if successful else None
        if cold_start and isinstance(first_result, dict):
            patterns = first_result.get("patterns_detected", [])
            observations: list[str] = []
            if isinstance(patterns, list):
                for pattern in patterns[:2]:
                    if not isinstance(pattern, dict):
                        continue
                    if pattern.get("kind") == "weekday_vs_weekend_spike":
                        observations.append(
                            f"your {str(pattern.get('category', 'spending')).replace('_', ' ')} "
                            f"runs about {pattern.get('weekend_multiplier')}× higher on weekends"
                        )
                    elif pattern.get("kind") == "dormant_subscription":
                        observations.append(
                            f"a {_format_inr(int(pattern.get('amount_paise', 0)))} "
                            f"{pattern.get('merchant')} subscription looks dormant"
                        )
            if observations:
                return ModelResult(
                    "I took a quick look and noticed " + " and ".join(observations) + ". "
                    "Want to start with either, or is there something else on your mind?"
                )
            return ModelResult(
                "I took a quick look at your recent finances and things look fairly steady. "
                "What’s on your mind?"
            )
        if intent == IntentKind.AFFORDABILITY_CHECK:
            if not isinstance(first_result, dict):
                return ModelResult(
                    "Tell me the purchase amount and I’ll check it against your balance, bills, "
                    "and goals."
                )
            verdict = first_result.get("verdict", "unclear")
            reasoning = first_result.get("reasoning_blocks", [])
            detail = " ".join(str(item) for item in reasoning[-2:])
            return ModelResult(
                f"This purchase looks {verdict}. {detail} Want me to show what would make it safer?"
            )
        if intent == IntentKind.SPENDING_REVIEW and isinstance(first_result, dict):
            total = int(first_result.get("total_spend_paise", 0))
            categories = first_result.get("by_category", [])
            top = categories[0] if isinstance(categories, list) and categories else None
            top_text = ""
            if isinstance(top, dict):
                top_text = (
                    f" Your largest category was {str(top.get('category')).replace('_', ' ')} "
                    f"at {_format_inr(int(top.get('amount_paise', 0)))}."
                )
            return ModelResult(
                f"You spent {_format_inr(total)} in the selected period.{top_text} "
                "Want me to break down the pattern behind it?"
            )
        if intent == IntentKind.MEMORY_QUERY:
            memories = context.get("memories", [])
            if memories:
                remembered = "; ".join(
                    str(item.get("content")) for item in cast(list[dict[str, object]], memories)
                )
                return ModelResult(f"Here’s what I remember: {remembered}.")
            return ModelResult("I don’t have any durable notes about you yet.")
        return ModelResult(
            "I can help you review spending, check whether a purchase fits, or think through a "
            "financial commitment. What would be most useful?"
        )

    async def embed(self, text: str) -> list[float]:
        vector = [0.0] * self.embedding_dimensions
        for token in re.findall(r"[a-z0-9]+", text.lower()):
            digest = hashlib.sha256(token.encode()).digest()
            index = int.from_bytes(digest[:4], "big") % self.embedding_dimensions
            vector[index] += 1.0 if digest[4] % 2 else -1.0
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]

    async def close(self) -> None:
        return None
