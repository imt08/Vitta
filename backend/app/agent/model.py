import hashlib
import json
import math
import re
from collections.abc import Awaitable, Callable, Sequence
from datetime import date, timedelta
from typing import Any, Protocol, cast

import httpx
from openai import AsyncOpenAI

from app.agent.grounding import amounts_in_text, present_money
from app.agent.schemas import (
    ChartChoice,
    ExtractionContext,
    GoalAction,
    GoalCandidate,
    IntentDecision,
    IntentKind,
    LLMToolPlan,
    MemoryCandidate,
    MemoryExtraction,
    ModelResult,
    ModelUsage,
    PlannedToolCall,
    ToolPlan,
)
from app.config import PROMPTS_DIR, TUNING
from app.domain.enums import MemoryKind
from app.domain.money import format_inr

DEFAULT_PROMPT_VERSION = TUNING.prompt_version


def load_system_prompt(version: str) -> str:
    """The versioned system prompt file, e.g. prompts/system_v0.2.md."""
    return (PROMPTS_DIR / f"system_{version}.md").read_text(encoding="utf-8")


# Sent with every synthesis call. Amounts arrive pre-formatted (see app/agent/grounding.py) and
# the reply is checked afterwards, so any amount not in the data is flagged in the decision log.
CHART_RULES = (
    "You decide whether a small chart should appear under Vitta's reply. Vitta's users avoid "
    "finance apps because they feel like dashboards, so most replies need no chart, and a "
    "chart on every reply is a failure. Ask: is the answer itself a breakdown or a comparison? "
    "Choose a chart only then, and only if it shows exactly what they asked about. Good: "
    '"where did my money go?" (spending by category), "can I afford X?" (how the purchase '
    'lands, step by step), "how much can I save this month?" (how the savings room is made '
    'up), "how does this month compare?" (two periods), "help me make a budget" or "how am I '
    'doing on my budget?" (each envelope against what\'s spent), "am I on track for my '
    "goals?\" (each goal's savings against its target). Choose none when they ask for one "
    'figure ("how much did I spend on food delivery?" is one number, not a breakdown), for '
    "greetings, reminders, goals or commitments being noted, memory questions, follow-ups that "
    "only adjust a plan, or when no candidate matches the question. Never more than one."
)

DAY_SUMMARY_RULES = (
    "You write Vitta's end-of-day note to the user, from the facts given. Speak to them as "
    '"you". Two or three short sentences, plain text. Open with what they spent and how it '
    "compares with a usual day; regular payments (rent, bills, subscriptions) are separate, so "
    "mention them in a short clause, not as part of the comparison. Then, if the facts include "
    "one, mention the single most useful "
    "thing: a budget area getting close, something due soon, or money that went into savings. "
    "If there's nothing like that, stop after the comparison. Facts that aren't given didn't "
    "happen; don't mention them. No filler or toasts (never \"here's to...\"), no advice, no "
    "question, no quotation marks, and don't repeat these instructions.\n\n"
    "Example (made-up facts): Today you spent ₹1,840 across 4 payments, a little more than "
    "usual, mostly on food delivery. Your card bill of ₹9,467 is due tomorrow."
)

MONEY_RULES = (
    "Money rules (strict): every amount in the data is already in rupees, in fields ending "
    '"_inr" or inside text. Quote amounts exactly as written there. Never convert, rescale, '
    "add, subtract or estimate amounts yourself. If the figure you need isn't in the data, say "
    "what you can't tell rather than working it out."
)


# Receives the reply's text as it's written (streaming); see app/agent/streaming.py.
DeltaSink = Callable[[str], Awaitable[None]]


class AgentModel(Protocol):
    # Which system prompt produced the replies; logged on every turn for comparisons.
    prompt_version: str

    async def classify(self, message: str) -> ModelResult[IntentDecision]: ...

    async def plan_tools(
        self,
        message: str,
        intent: IntentKind,
        context: dict[str, object],
        tool_schemas: Sequence[dict[str, Any]],
        previous_results: Sequence[dict[str, object]] = (),
    ) -> ModelResult[ToolPlan]: ...

    async def extract_memories(
        self,
        message: str,
        context: ExtractionContext,
    ) -> ModelResult[MemoryExtraction]: ...

    async def synthesize(
        self,
        message: str,
        intent: IntentKind,
        context: dict[str, object],
        tool_results: list[dict[str, object]],
        cold_start: bool,
        on_delta: DeltaSink | None = None,
    ) -> ModelResult[str]: ...

    async def summarize_day(self, facts: dict[str, object]) -> ModelResult[str | None]: ...

    async def choose_chart(
        self,
        message: str,
        intent: IntentKind,
        candidates: Sequence[dict[str, str]],
    ) -> ModelResult[ChartChoice]: ...

    async def embed(self, text: str) -> list[float]: ...

    async def close(self) -> None: ...


def _for_model(value: object, limit: int) -> str:
    """JSON for a prompt, with every paise amount already formatted as rupees in code."""
    return json.dumps(present_money(value), default=str, ensure_ascii=False)[:limit]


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
        timeout_seconds: float = 30.0,
        max_retries: int = 1,
        http_client: httpx.AsyncClient | None = None,  # tests inject a fake transport
        prompt_version: str = DEFAULT_PROMPT_VERSION,
    ) -> None:
        self.prompt_version = prompt_version
        self.system_prompt = load_system_prompt(prompt_version)
        # The SDK default is a 10-minute timeout with 2 retries, so one stuck request froze a
        # turn for minutes. The SDK retries timeouts, connection errors, 408/409/429 and 5xx
        # with exponential back-off; anything still failing surfaces as an OpenAIError.
        self.client = AsyncOpenAI(
            api_key=api_key,
            timeout=timeout_seconds,
            max_retries=max_retries,
            http_client=http_client,
        )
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
            "Classify this finance-companion message into exactly one intent:\n"
            "- affordability_check: whether they can or should buy, spend on or commit to "
            'something ("can I afford", "should I buy", "is it OK to spend").\n'
            "- spending_review: where their money went or how much they spent.\n"
            "- goal_mention: they state or change a savings goal, a savings plan or how much "
            "they want to save each month, or ask how their goals or savings are going.\n"
            "- budget: setting up a budget, how they're doing against it, or changing an "
            "amount in it.\n"
            "- memory_query: what you remember about them.\n"
            "- general_question: anything else about their money.\n"
            "- clarification: only when the request is genuinely ambiguous.\n\n"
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
        previous_results: Sequence[dict[str, object]] = (),
    ) -> ModelResult[ToolPlan]:
        follow_up = (
            "Tools already run this turn are listed under 'Results so far'. Plan only the "
            "additional calls you still need, given those results; never repeat a call. Return "
            "no calls if you already have what you need to answer.\n\n"
            f"Results so far: {_for_model(list(previous_results), 8000)}\n"
            if previous_results
            else ""
        )
        prompt = (
            "Plan only the deterministic tools needed to answer the user. Never invent a tool. "
            "Give each call's arguments as a JSON object string in `arguments_json`, using the "
            "exact argument names from the tool's schema. Set optional arguments only to values "
            "the user actually gave; otherwise leave them out. At most 8 calls.\n\n"
            "Choosing tools:\n"
            "- cold_start: analyze_spending (last_3_months) finds the patterns worth opening "
            "with.\n"
            "- How much was spent, or on what, in one period: analyze_spending for that window. "
            "compare_periods only when the user compares two periods. get_transactions only "
            "for individual transactions (a merchant, a date, the largest ones).\n"
            "- Can I afford X: simulate_purchase with the amount. It already accounts for "
            "balances, upcoming bills and goals, so add get_balance or get_upcoming_bills only "
            "if the user asks about them specifically.\n"
            "- How much can I save this month: estimate_savings_room. It already accounts for "
            "income, spending so far, bills still due and goals.\n"
            "- Income or salary: get_transactions with category salary (or freelance_income).\n"
            "- Budgets (setting one up, how this month is going against it): get_budget. When "
            "the user asks to change an amount, or accepts the proposed budget, call set_budget "
            "with those changes in rupees (no changes to accept it as proposed). set_budget "
            "returns the updated budget, so don't also call get_budget.\n"
            "- Savings and goals (how am I doing, am I on track, how much should I save): "
            "get_savings_plan. When the user says how much they want to save each month, "
            "set_savings_target with that amount in rupees; it returns the updated plan.\n"
            "- Where should savings or extra money go, should I invest, pay off my card or build "
            "an emergency fund, what should I do next with my money: get_savings_priorities.\n"
            "- Investments (what I hold, returns, asset mix, SIPs): get_investments.\n"
            "- Insurance (is my cover enough, is my family covered, health or life insurance, "
            "premiums, renewals, nominees): get_protection.\n"
            "- Prepay a loan or invest / raise the SIP: prepay_or_invest, with the amount and "
            "the loan if the user names them.\n"
            "- The overall picture, net worth, insurance cover, debt across loans and cards, "
            "how things changed over months, or a question weighing several areas: "
            "get_financial_profile.\n"
            "- Something the user said before that isn't in the context: search_memories.\n\n"
            f"{follow_up}"
            f"Intent: {intent.value}\nMessage: {message}\n"
            f"Context summary: {_for_model(context, 6000)}\n"
            f"Available tools: {json.dumps(list(tool_schemas), default=str)[:12000]}"
        )
        result = await self._parse(self.heavy_model, prompt, LLMToolPlan)
        plan = cast(LLMToolPlan, result.value).to_plan()
        return ModelResult(plan, result.usage)

    async def extract_memories(
        self,
        message: str,
        context: ExtractionContext,
    ) -> ModelResult[MemoryExtraction]:
        prompt = (
            "From the user's latest message, extract what is worth remembering. Only record "
            "what the USER states or agrees to; the assistant's reply and tool results are "
            "context, not things the user said. Be conservative: returning nothing is good.\n\n"
            "1. `candidates`: durable commitments, preferences, acknowledged patterns, or "
            "important life context. Never store questions, computed financial facts "
            "(balances, totals), or raw chat. Write `content` so it makes sense on its own "
            'later ("Prefers to keep ₹1,00,000 as a savings buffer", not "yes, that one"). '
            "If it changes or updates one of the existing memories below (the user changed "
            "their mind, or the amount or date moved), set `supersedes_memory_id` to that "
            "memory's id; otherwise null.\n"
            "2. `completed_memory_ids`: ids of existing commitments below that the user says "
            "are now done.\n"
            "3. `goals`: savings goals the user states, meaning money they intend to build up "
            "or set aside for something (a trip, a house fund, an emergency fund). Give "
            '`target_amount_rupees` in whole rupees ("2 lakh" = 200000, "30k" = 30000) and '
            "`target_date` as YYYY-MM-DD resolved against today (a day that has already "
            'passed this month, like "the 25th" after the 25th, means next month); use null '
            "only when no date is stated. If it refers to one of the existing goals below, "
            "use action `update` "
            "with its id; otherwise `create`. A one-off purchase question is not a goal.\n\n"
            "Something the user says they will do (\"I'm going to put ₹30,000 into my house "
            'fund on the 25th", "remind me to transfer it on the 25th") is ALWAYS a '
            "`commitment` candidate. If it also moves money toward a savings goal, record it "
            "in `goals` as well: both, not one or the other. A request to be reminded is a "
            "commitment.\n\n"
            f"Today: {context.today.isoformat()}\n"
            f"Existing active goals: {_for_model(list(context.active_goals), 3000)}\n"
            f"Existing memories: {_for_model(list(context.memories), 3000)}\n"
            f"Assistant's previous reply: {(context.previous_assistant_message or '')[:1500]}\n"
            f"Tools used this turn: {_for_model(list(context.tool_summary), 1500)}\n"
            f"User's latest message: {message}"
        )
        result = await self._parse(self.fast_model, prompt, MemoryExtraction)
        extraction = fill_missing_goal_fields(
            cast(MemoryExtraction, result.value), message, context.today
        )
        extraction = fill_missing_completions(extraction, message, context.memories)
        extraction = fill_missing_commitment(extraction, message)
        return ModelResult(extraction, result.usage)

    async def synthesize(
        self,
        message: str,
        intent: IntentKind,
        context: dict[str, object],
        tool_results: list[dict[str, object]],
        cold_start: bool,
        on_delta: DeltaSink | None = None,
    ) -> ModelResult[str]:
        # The voice and rules go in `instructions`; the turn's data goes in `input`.
        data = (
            f"Cold start: {cold_start}\nIntent: {intent.value}\nUser message: {message}\n"
            f"Context: {_for_model(context, 10000)}\n"
            f"Tool results: {_for_model(tool_results, 16000)}"
        )
        # Always streamed, listener or not, so the evals exercise the path the app uses.
        async with self.client.responses.stream(
            model=self.heavy_model,
            instructions=f"{self.system_prompt}\n\n{MONEY_RULES}",
            input=data,
        ) as stream:
            async for event in stream:
                if on_delta is not None and event.type == "response.output_text.delta":
                    await on_delta(event.delta)
            response = await stream.get_final_response()
        text = response.output_text.strip()
        if not text:
            raise RuntimeError("The model returned an empty response")
        return ModelResult(text, _usage(response))

    async def summarize_day(self, facts: dict[str, object]) -> ModelResult[str | None]:
        # The main reply model: it's one short call per person per day, and the small
        # reasoning model wrote stilted, first-person prose here.
        response = await self.client.responses.create(
            model=self.heavy_model,
            instructions=f"{DAY_SUMMARY_RULES}\n\n{MONEY_RULES}",
            input=f"Facts: {_for_model(facts, 4000)}",
        )
        text = response.output_text.strip()
        return ModelResult(text or None, _usage(response))

    async def choose_chart(
        self,
        message: str,
        intent: IntentKind,
        candidates: Sequence[dict[str, str]],
    ) -> ModelResult[ChartChoice]:
        prompt = (
            f"{CHART_RULES}\n\nUser message: {message}\nIntent: {intent.value}\n"
            f"Candidate charts: {json.dumps(list(candidates), ensure_ascii=False)}"
        )
        result: ModelResult[ChartChoice] = await self._parse(self.fast_model, prompt, ChartChoice)
        return result

    async def embed(self, text: str) -> list[float]:
        response = await self.client.embeddings.create(
            model=self.embedding_model,
            input=text,
            dimensions=self.embedding_dimensions,
        )
        return list(response.data[0].embedding)

    async def close(self) -> None:
        await self.client.close()


_ENVELOPE_WORDS = {
    "food": ("food", "swiggy", "zomato", "eating out", "delivery"),
    "groceries": ("grocer",),
    "shopping": ("shopping",),
    "transport": ("transport", "travel to work", "uber", "ola", "cab"),
    "fun": ("fun", "entertainment", "subscription"),
    "other": ("friends", "gifts"),
}


def _budget_change(message: str) -> dict[str, object] | None:
    """Local stand-in for "make food ₹8,000": an envelope word plus an amount."""
    text = message.lower()
    amount = _extract_amount_paise(message)
    if amount is None or amount < 100_00:
        return None
    for envelope, words in _ENVELOPE_WORDS.items():
        if any(word in text for word in words):
            return {"envelope": envelope, "amount_rupees": amount // 100}
    return None


def _extract_amount_paise(message: str) -> int | None:
    normalized = message.lower().replace(",", "")
    matches = re.findall(r"(?:₹|rs\.?\s*)?(\d+(?:\.\d+)?)\s*(k|lakh|lac)?", normalized)
    if not matches:
        return None
    amount, suffix = matches[-1]
    multiplier = 1000 if suffix == "k" else 100000 if suffix in {"lakh", "lac"} else 1
    return round(float(amount) * multiplier * 100)


_MONTHS = {
    name: index
    for index, names in enumerate(
        [
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ],
        start=1,
    )
    for name in names
}
_GOAL_PATTERN = re.compile(
    r"(?:sav(?:e|ing)|put(?:ting)?(?:\s+aside)?|set(?:ting)?\s+aside|transfer(?:ring)?)\s+"
    r"(?:the\s+|a\s+|about\s+)?"
    r"(?P<amount>(?:₹|rs\.?\s*)?\d[\d,]*(?:\.\d+)?\s*(?:k|lakh|lac)?)\s+"
    r"(?:for|into|towards|to)\s+(?:my\s+|a\s+|an\s+|the\s+|our\s+)?"
    r"(?P<what>[a-z][a-z ]*?)"
    r"(?=\s+(?:by|on|this|next|before|in)\b|\s*[,.!?—-]|\s+and\b|$)"
)


def _last_day_of_month(year: int, month: int) -> date:
    first_of_next = date(year + month // 12, month % 12 + 1, 1)
    return first_of_next - timedelta(days=1)


_IN_DAYS = re.compile(r"\bin (\d{1,3}) days?\b")
_ISO_DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def _local_goal_date(text: str, today: date) -> date | None:
    """Deterministic date phrases: 'by October 2027', 'by March', 'this month', 'on the 25th',
    'today', 'tomorrow', 'day after tomorrow', 'in 3 days'."""
    if "day after tomorrow" in text:
        return today + timedelta(days=2)
    if re.search(r"\btomorrow\b", text):
        return today + timedelta(days=1)
    in_days = _IN_DAYS.search(text)
    if in_days:
        return today + timedelta(days=int(in_days.group(1)))
    if re.search(r"\b(?:today|tonight)\b", text):
        return today
    month_names = "|".join(sorted(_MONTHS, key=len, reverse=True))
    by_month = re.search(rf"\bby\s+({month_names})\b(?:\s+(\d{{4}}))?", text)
    if by_month:
        month = _MONTHS[by_month.group(1)]
        year = int(by_month.group(2)) if by_month.group(2) else today.year
        if not by_month.group(2) and month < today.month:
            year += 1
        return _last_day_of_month(year, month)
    if re.search(r"\bthis month\b", text):
        return _last_day_of_month(today.year, today.month)
    day_match = re.search(r"\bon the (\d{1,2})(?:st|nd|rd|th)?\b", text)
    if day_match and 1 <= int(day_match.group(1)) <= 28:
        day = int(day_match.group(1))
        if day >= today.day:
            return date(today.year, today.month, day)
        return date(today.year + today.month // 12, today.month % 12 + 1, day)
    return None


# Unambiguous only: "I'll"/"I will" also appear in hypotheticals ("if I buy it, I'll have less"),
# and 04_memory.md prefers missing a memory to storing one the user didn't mean.
_COMMITMENT_MARKERS = (
    "i'm going to",
    "i am going to",
    "i plan to",
    "i promised",
    "remind me to",
    "remind me on",
)


def fill_missing_commitment(extraction: MemoryExtraction, message: str) -> MemoryExtraction:
    """Keep a plainly stated commitment the model left out.

    Seen on gpt-5.4-mini: "I'm going to put ₹30,000 into my house fund on the 25th" came back
    as a goal only, and "Remind me to transfer the ₹30,000 on the 25th" as nothing, so a later
    conversation had nothing to recall. Explicit phrasings are kept as the user's own words.
    """
    lowered = message.lower()
    if (
        extraction.completed_memory_ids
        or any(c.kind == MemoryKind.COMMITMENT for c in extraction.candidates)
        or not any(marker in lowered for marker in _COMMITMENT_MARKERS)
        or len(extraction.candidates) >= 3
    ):
        return extraction
    kept = MemoryCandidate(kind=MemoryKind.COMMITMENT, content=message.strip(), confidence=0.7)
    return extraction.model_copy(update={"candidates": [*extraction.candidates, kept]})


def fill_missing_completions(
    extraction: MemoryExtraction,
    message: str,
    memories: Sequence[dict[str, object]],
) -> MemoryExtraction:
    """Mark a commitment done when the user plainly says so and the model missed it.

    Seen on the cheap model: "Done! I've transferred the ₹30,000 to my house fund" was saved as a
    new note while the commitment stayed pending. Only explicit phrasings ("I've transferred",
    "I paid") count, and only for the commitment that best shares the message's topic.
    """
    if extraction.completed_memory_ids:
        return extraction
    completed = _local_completed(message.lower(), memories)
    if completed is None:
        return extraction
    # Whatever the model wrote about the same event would just restate the finished commitment.
    candidates = [c for c in extraction.candidates if c.kind != MemoryKind.COMMITMENT]
    return extraction.model_copy(
        update={"completed_memory_ids": [completed], "candidates": candidates}
    )


def commitment_due_date(message: str, content: str, today: date) -> date | None:
    """When a commitment is due, worked out in code.

    The user's own words come first ("on the 25th", "tomorrow"). Failing that, an ISO date the
    extractor wrote into the memory's content is accepted if it's plausible (from a week ago up
    to five years ahead); anything else is ignored rather than guessed.
    """
    stated = _local_goal_date(message.lower(), today)
    if stated is not None:
        return stated
    for raw in _ISO_DATE.findall(content):
        try:
            parsed = date.fromisoformat(raw)
        except ValueError:
            continue
        if today - timedelta(days=7) <= parsed <= today + timedelta(days=365 * 5):
            return parsed
    return None


def fill_missing_goal_fields(
    extraction: MemoryExtraction, message: str, today: date
) -> MemoryExtraction:
    """Give goals the amount and date the user plainly stated when the model left them out.

    Seen on the cheap model: "put ₹30,000 into my house fund on the 25th" came back with the
    amount or the date null, so the goal reserved nothing and an ₹80,000 purchase was called
    "comfortable" instead of "tight". Fixed phrasings are parsed deterministically here; a
    field is only filled when the message states exactly one candidate value for it.
    """
    if not extraction.goals or all(
        g.target_amount_rupees and g.target_date for g in extraction.goals
    ):
        return extraction
    lowered = message.lower()
    pattern = _local_goal(message, (), today)
    amounts = {paise for _, paise in amounts_in_text(message)}
    stated_rupees = (
        pattern.target_amount_rupees
        if pattern and pattern.target_amount_rupees
        else (next(iter(amounts)) // 100 if len(amounts) == 1 else None)
    )
    stated_date = _local_goal_date(lowered, today)
    goals = []
    for goal in extraction.goals:
        update: dict[str, object] = {}
        if goal.target_amount_rupees is None and stated_rupees:
            update["target_amount_rupees"] = stated_rupees
        if goal.target_date is None and stated_date is not None:
            update["target_date"] = stated_date.isoformat()
        goals.append(goal.model_copy(update=update) if update else goal)
    return extraction.model_copy(update={"goals": goals})


def _local_goal(
    text: str, active_goals: Sequence[dict[str, object]], today: date
) -> GoalCandidate | None:
    """Rule-based goal detection: 'save/put aside/transfer ₹X for/into/to <thing> [by <date>]'."""
    lowered = text.lower()
    match = _GOAL_PATTERN.search(lowered)
    if match is None:
        return None
    paise = _extract_amount_paise(match.group("amount"))
    description = match.group("what").strip()
    target = _local_goal_date(lowered[match.end() :], today)
    existing = next(
        (goal for goal in active_goals if str(goal.get("description", "")).lower() == description),
        None,
    )
    return GoalCandidate(
        description=description,
        target_amount_rupees=paise // 100 if paise else None,
        target_date=target.isoformat() if target else None,
        action=GoalAction.UPDATE if existing else GoalAction.CREATE,
        matches_goal_id=str(existing["id"]) if existing else None,
    )


_CHANGE_MARKERS = (
    "actually",
    "changed my mind",
    "change of plan",
    "instead",
    "no longer",
    "not anymore",
    "update:",
)
_DONE_MARKERS = (
    "i transferred",
    "i've transferred",
    "i have transferred",
    "already transferred",
    "i paid",
    "i've paid",
    "i have paid",
    "i've done",
    "i did it",
    "is done",
    "completed",
)
_STOPWORDS = {
    "the", "and", "for", "my", "your", "you", "that", "this", "with", "into", "from", "have",
    "has", "was", "are", "now", "not", "but", "just", "also", "actually", "want", "going",
    "about", "least", "keep", "put", "i'm", "i've", "it's",
}  # fmt: skip


def _topic_words(text: str) -> set[str]:
    return {
        word
        for word in re.findall(r"[a-z][a-z']+", text.lower())
        if len(word) > 2 and word not in _STOPWORDS
    }


def _local_best_match(
    text: str,
    kind: MemoryKind | None,
    memories: Sequence[dict[str, object]],
    minimum: float = 0.2,
) -> str | None:
    """ID of the existing memory (optionally of one kind) that best shares this text's topic."""
    words = _topic_words(text)
    best_id, best_score = None, minimum
    for memory in memories:
        if kind is not None and memory.get("kind") != kind.value:
            continue
        other = _topic_words(str(memory.get("content", "")))
        if not words or not other:
            continue
        score = len(words & other) / len(words | other)
        if score >= best_score:
            best_id, best_score = str(memory.get("id")), score
    return best_id


def _local_completed(text: str, memories: Sequence[dict[str, object]]) -> str | None:
    if not any(marker in text for marker in _DONE_MARKERS):
        return None
    return _local_best_match(text, MemoryKind.COMMITMENT, memories, minimum=0.15)


def _format_inr(paise: int) -> str:
    return format_inr(paise, compact=True)


class LocalAgentModel:
    """Deterministic development model used when no OpenAI key is configured."""

    prompt_version = "local-rules"

    def __init__(self, embedding_dimensions: int = 1536) -> None:
        self.embedding_dimensions = embedding_dimensions

    async def classify(self, message: str) -> ModelResult[IntentDecision]:
        text = message.lower()
        if any(term in text for term in ("afford", "can i buy", "can i spend", "purchase")):
            intent = IntentKind.AFFORDABILITY_CHECK
        elif any(term in text for term in ("spending", "spent", "money go", "expenses")):
            intent = IntentKind.SPENDING_REVIEW
        elif "budget" in text:
            intent = IntentKind.BUDGET
        elif any(term in text for term in ("remember", "what do you know about me")):
            intent = IntentKind.MEMORY_QUERY
        elif any(
            term in text for term in ("goal", "save for", "saving for", "on track", "my savings")
        ) or (
            "save" in text and any(term in text for term in ("a month", "every month", "per month"))
        ):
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
        previous_results: Sequence[dict[str, object]] = (),
    ) -> ModelResult[ToolPlan]:
        del context, tool_schemas
        calls: list[PlannedToolCall] = []
        if previous_results:
            return ModelResult(ToolPlan(calls=[]))  # Rule-based: one round is all it plans.
        lowered = message.lower()
        if intent != IntentKind.COLD_START and "prepay" in lowered:
            arguments: dict[str, object] = {}
            amount = _extract_amount_paise(message)
            if amount is not None and amount >= 100_000:
                arguments["amount_rupees"] = amount // 100
            return ModelResult(
                ToolPlan(calls=[PlannedToolCall(name="prepay_or_invest", arguments=arguments)])
            )
        if intent != IntentKind.COLD_START and any(
            t in lowered for t in ("insurance", "insured", "health cover", "life cover", "policy")
        ):
            return ModelResult(ToolPlan(calls=[PlannedToolCall(name="get_protection")]))
        if intent != IntentKind.COLD_START and any(
            t in lowered for t in ("my investments", "my portfolio", "asset mix", "my holdings")
        ):
            return ModelResult(ToolPlan(calls=[PlannedToolCall(name="get_investments")]))
        # "Where should my money go" can be phrased as a goal, a budget or a general question.
        priorities = ("where should", "should i invest", "emergency fund", "pay off", "next step")
        if intent != IntentKind.COLD_START and any(t in message.lower() for t in priorities):
            return ModelResult(ToolPlan(calls=[PlannedToolCall(name="get_savings_priorities")]))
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
        elif intent == IntentKind.GOAL_MENTION:
            text = message.lower()
            amount = _extract_amount_paise(message)
            monthly = any(term in text for term in ("a month", "every month", "per month"))
            if amount is not None and monthly and "save" in text:
                calls.append(
                    PlannedToolCall(
                        name="set_savings_target", arguments={"amount_rupees": amount // 100}
                    )
                )
            elif any(term in text for term in ("on track", "how are", "how is", "going")):
                calls.append(PlannedToolCall(name="get_savings_plan"))
        elif intent == IntentKind.BUDGET:
            change = _budget_change(message)
            if change is not None:
                calls.append(PlannedToolCall(name="set_budget", arguments={"changes": [change]}))
            else:
                calls.append(PlannedToolCall(name="get_budget"))
        elif "balance" in message.lower():
            calls.append(PlannedToolCall(name="get_balance"))
        elif "bill" in message.lower():
            calls.append(PlannedToolCall(name="get_upcoming_bills"))
        return ModelResult(ToolPlan(calls=calls))

    async def extract_memories(
        self,
        message: str,
        context: ExtractionContext,
    ) -> ModelResult[MemoryExtraction]:
        text = message.strip()
        lowered = text.lower()
        completed = _local_completed(lowered, context.memories)
        kind: MemoryKind | None = None
        confidence = 0.0
        if any(phrase in lowered for phrase in ("i prefer", "i don't want", "i do not want")):
            kind, confidence = MemoryKind.PREFERENCE, 0.9
        elif not completed and any(
            phrase in lowered for phrase in ("i will", "i'm going to", "i plan to", "i promised")
        ):
            kind, confidence = MemoryKind.COMMITMENT, 0.85
        elif any(phrase in lowered for phrase in ("i tend to", "i usually", "i always")):
            kind, confidence = MemoryKind.PATTERN, 0.8
        elif "remember that" in lowered:
            kind, confidence = MemoryKind.CONTEXT, 0.85

        candidates: list[MemoryCandidate] = []
        if kind is not None:
            replaces = (
                _local_best_match(lowered, kind, context.memories)
                if any(marker in lowered for marker in _CHANGE_MARKERS)
                else None
            )
            candidates.append(
                MemoryCandidate(
                    kind=kind,
                    content=text,
                    confidence=confidence,
                    supersedes_memory_id=replaces,
                )
            )
        goal = _local_goal(text, context.active_goals, context.today)
        return ModelResult(
            MemoryExtraction(
                candidates=candidates,
                goals=[goal] if goal else [],
                completed_memory_ids=[completed] if completed else [],
            )
        )

    async def synthesize(
        self,
        message: str,
        intent: IntentKind,
        context: dict[str, object],
        tool_results: list[dict[str, object]],
        cold_start: bool,
        on_delta: DeltaSink | None = None,
    ) -> ModelResult[str]:
        result = await self._compose(message, intent, context, tool_results, cold_start)
        if on_delta is not None:
            for word in re.findall(r"\S+\s*", result.value):
                await on_delta(word)
        return result

    async def _compose(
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
        if isinstance(first_result, dict) and "next_step" in first_result:
            steps = first_result.get("steps", [])
            step = next(
                (
                    s
                    for s in steps
                    if isinstance(s, dict) and s.get("key") == first_result.get("next_step")
                ),
                None,
            )
            if step is None:
                return ModelResult(
                    "The basics are in place: a cushion, no card debt, cover and regular "
                    "investing. Want to look at what your goals could use next?"
                )
            return ModelResult(
                f"Next, I'd focus on this: {str(step.get('title')).lower()}. "
                f"{step.get('summary')} {step.get('why')} Want me to work out a monthly amount?"
            )
        if isinstance(first_result, dict) and "monthly_target_paise" in first_result:
            target = int(first_result.get("monthly_target_paise", 0))
            saved = int(first_result.get("saved_this_month_paise", 0))
            goals = first_result.get("goals", [])
            goal_text = ""
            if isinstance(goals, list) and goals and isinstance(goals[0], dict):
                goal = goals[0]
                status = str(goal.get("status")).replace("_", " ")
                goal_text = (
                    f" Your {goal.get('description')} has "
                    f"{_format_inr(int(goal.get('saved_paise', 0)))} so far and is {status}."
                )
            return ModelResult(
                f"You've saved {_format_inr(saved)} this month against a target of "
                f"{_format_inr(target)}.{goal_text} Want me to look at what would help?"
            )
        if intent == IntentKind.BUDGET and isinstance(first_result, dict):
            total = int(first_result.get("total_budget_paise", 0))
            lines = first_result.get("lines", [])
            count = len(lines) if isinstance(lines, list) else 0
            warnings = first_result.get("warnings", [])
            warning = f" {warnings[0]}" if isinstance(warnings, list) and warnings else ""
            lead = (
                "Here's a budget built from what you usually spend"
                if first_result.get("status") == "proposed"
                else "Your budget"
            )
            return ModelResult(
                f"{lead}: {_format_inr(total)} a month across {count} areas.{warning} "
                "Want to change any of them?"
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

    async def summarize_day(self, facts: dict[str, object]) -> ModelResult[str | None]:
        """No model here: the caller falls back to its own plain template."""
        del facts
        return ModelResult(None)

    async def choose_chart(
        self,
        message: str,
        intent: IntentKind,
        candidates: Sequence[dict[str, str]],
    ) -> ModelResult[ChartChoice]:
        """Deterministic stand-in: the chart that matches the intent, if there is one."""
        del message
        wanted = {
            IntentKind.AFFORDABILITY_CHECK: ("affordability_", "savings_"),
            IntentKind.SPENDING_REVIEW: ("spending_", "comparison_"),
            IntentKind.BUDGET: ("budget_",),
            IntentKind.GOAL_MENTION: ("goals_",),
        }.get(intent, ())
        for candidate in candidates:
            if candidate["chart_id"].startswith(wanted):
                choice = ChartChoice(chart_id=candidate["chart_id"], reason="matches intent")
                return ModelResult(choice)
        return ModelResult(ChartChoice(chart_id=None, reason="no matching chart"))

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
