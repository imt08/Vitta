import asyncio
import json
import uuid
from datetime import date, timedelta
from time import perf_counter
from typing import Any, NotRequired, TypedDict, cast

from langgraph.graph import END, START, StateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.charts import ChartCandidate, chart_candidates
from app.agent.grounding import known_amounts, ungrounded_amounts
from app.agent.model import AgentModel, commitment_due_date
from app.agent.presentation import readable_dates, to_plain_text
from app.agent.schemas import ChartChoice, ExtractionContext, IntentKind, ModelResult
from app.agent.streaming import EventSink, StreamCleaner, StreamEvent, tool_status
from app.agent.tools import execute_tool
from app.db.models import Goal
from app.domain.clock import today_ist
from app.domain.enums import MemoryKind
from app.memory.service import MemoryService
from app.memory.vector_store import MemoryVectorStore
from app.metrics.profile import financial_profile
from app.metrics.summary import profile_for_agent
from app.repositories.conversations import ConversationRepository
from app.repositories.decision_logs import DecisionLogRepository
from app.repositories.goals import GoalRepository
from app.services.goals import apply_goal_candidates
from app.tools.memory import turn_tools
from app.tools.registry import FINANCE_TOOLS

# 03_agent.md: at most 2 plan -> execute rounds and 8 tool calls per turn.
MAX_PLANNING_ROUNDS = 2
MAX_TOOL_CALLS = 8
# Commitments due within this many days either side of today are always in context.
COMMITMENT_WINDOW_DAYS = 7


def _call_key(call: dict[str, object]) -> str:
    """Identity of a tool call, so the planner can't run the exact same call twice."""
    return json.dumps([call.get("name"), call.get("arguments", {})], sort_keys=True, default=str)


def _result_for_planner(item: dict[str, object]) -> dict[str, object]:
    """What the planner sees of a call already made this turn."""
    return {
        "name": item.get("name"),
        "arguments": item.get("arguments"),
        "error": item.get("error"),
        "result": item.get("result"),
    }


def _uuid_or_none(value: str | None) -> uuid.UUID | None:
    """Model-supplied IDs are untrusted: anything that isn't a UUID is ignored."""
    if not value:
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def _extraction_context(state: "AgentState", today: date) -> ExtractionContext:
    context = state["context"]
    messages = cast(list[dict[str, object]], context.get("messages", []))
    previous_assistant = next(
        (str(m["content"]) for m in reversed(messages) if m.get("role") == "assistant"),
        None,
    )
    return ExtractionContext(
        today=today,
        active_goals=cast(list[dict[str, object]], context.get("goals", [])),
        memories=[
            {"id": m.get("id"), "kind": m.get("kind"), "content": m.get("content")}
            for m in cast(list[dict[str, object]], context.get("memories", []))
        ],
        previous_assistant_message=previous_assistant,
        tool_summary=[
            {"name": item.get("name"), "error": item.get("error"), "summary": item.get("summary")}
            for item in state.get("tool_results", [])
        ],
    )


def _goal_context(goal: Goal, today: date) -> dict[str, object]:
    return {
        "id": str(goal.id),
        "description": goal.description,
        "target_amount_paise": goal.target_amount_paise,
        "target_date": goal.target_date.isoformat() if goal.target_date else None,
        # Computed here so the model never does date arithmetic.
        "days_until_target": (goal.target_date - today).days if goal.target_date else None,
        "progress_amount_paise": goal.progress_amount_paise,
    }


class AgentState(TypedDict):
    user_id: uuid.UUID
    conversation_id: uuid.UUID
    turn_id: uuid.UUID
    trigger_message_id: uuid.UUID | None
    message: str
    cold_start: bool
    intent: NotRequired[str]
    context: NotRequired[dict[str, object]]
    # Calls planned in the latest round; results accumulate across rounds.
    tool_calls: NotRequired[list[dict[str, object]]]
    tool_results: NotRequired[list[dict[str, object]]]
    planning_rounds: NotRequired[int]
    tool_limit_reached: NotRequired[bool]
    memory_writes: NotRequired[list[str]]
    response: NotRequired[str]
    # The chart shown under the reply (charts.Chart as a dict), if the model chose one.
    chart: NotRequired[dict[str, object] | None]
    total_tokens: NotRequired[int]


class AgentGraphRunner:
    def __init__(
        self,
        model: AgentModel,
        vector_store: MemoryVectorStore,
        memory_top_k: int = 5,
        memory_duplicate_threshold: float = 0.85,
    ) -> None:
        self.model = model
        self.vector_store = vector_store
        self.memory_top_k = memory_top_k
        self.memory_duplicate_threshold = memory_duplicate_threshold

    async def _choose_chart(
        self, message: str, intent: IntentKind, candidates: list[ChartCandidate]
    ) -> tuple[str | None, str, int, str | None]:
        """(chosen id, reason, tokens, error). A failed choice means no chart, not a failed turn."""
        if not candidates:
            return None, "", 0, None
        options = [
            {"chart_id": c.chart.chart_id, "title": c.chart.title, "shows": c.description}
            for c in candidates
        ]
        try:
            result: ModelResult[ChartChoice] = await self.model.choose_chart(
                message, intent, options
            )
        except Exception as exc:  # noqa: BLE001 - a chart is optional; the reply must still go out
            return None, "", 0, f"{type(exc).__name__}: {str(exc)[:200]}"
        return result.value.chart_id, result.value.reason, result.usage.total_tokens, None

    async def run(
        self, initial: AgentState, session: AsyncSession, on_event: EventSink | None = None
    ) -> AgentState:
        """Run one turn. `on_event`, if given, receives progress, reply text and the chart as
        they happen (the streaming endpoint); the returned state is the same either way."""
        logs = DecisionLogRepository(session, initial["user_id"])

        async def emit(event: StreamEvent) -> None:
            if on_event is not None:
                await on_event(event)

        chart_job: dict[str, Any] = {}

        def start_chart_choice(
            state: AgentState,
        ) -> tuple[list[ChartCandidate], "asyncio.Task[tuple[str | None, str, int, str | None]]"]:
            """Start choosing a chart once (idempotent); the candidates and the running task."""
            if "task" not in chart_job:
                # The opener stays words only: two observations, never a dashboard (product.md).
                candidates = (
                    [] if state["cold_start"] else chart_candidates(state.get("tool_results", []))
                )
                chart_job["candidates"] = candidates
                chart_job["task"] = asyncio.create_task(
                    self._choose_chart(state["message"], IntentKind(state["intent"]), candidates)
                )
            return chart_job["candidates"], chart_job["task"]

        memories = MemoryService(
            session,
            initial["user_id"],
            self.model,
            self.vector_store,
            self.memory_duplicate_threshold,
        )
        tools = turn_tools(FINANCE_TOOLS, memories)

        async def log(
            state: AgentState,
            node: str,
            event_kind: str,
            payload: dict[str, object],
            duration_ms: int | None = None,
        ) -> None:
            await logs.append(
                state["turn_id"],
                state["conversation_id"],
                state["trigger_message_id"],
                node,
                event_kind,
                payload,
                duration_ms,
            )
            await session.commit()

        async def classify_turn(state: AgentState) -> dict[str, object]:
            started = perf_counter()
            await log(
                state,
                "classify_turn",
                "turn_start",
                {
                    "cold_start": state["cold_start"],
                    "user_message_preview": state["message"][:200],
                    "prompt_version": self.model.prompt_version,
                },
                round((perf_counter() - started) * 1000),
            )
            return {}

        async def parse_intent(state: AgentState) -> dict[str, object]:
            started = perf_counter()
            if state["cold_start"]:
                intent = IntentKind.COLD_START
                confidence = 1.0
                usage_in = usage_out = 0
            else:
                result = await self.model.classify(state["message"])
                intent = result.value.intent
                confidence = result.value.confidence
                usage_in = result.usage.input_tokens
                usage_out = result.usage.output_tokens
            await log(
                state,
                "parse_intent",
                "intent_classified",
                {
                    "intent": intent.value,
                    "confidence": confidence,
                    "llm_input_tokens": usage_in,
                    "llm_output_tokens": usage_out,
                },
                round((perf_counter() - started) * 1000),
            )
            return {"intent": intent.value, "total_tokens": usage_in + usage_out}

        async def retrieve_context(state: AgentState) -> dict[str, object]:
            await emit({"type": "status", "text": "Looking at what you've told me"})
            started = perf_counter()
            conversation_repository = ConversationRepository(session, state["user_id"])
            history = await conversation_repository.messages(state["conversation_id"], limit=20)
            goals = await GoalRepository(session, state["user_id"]).list_active()
            query = state["message"] or "financial habits, commitments, and preferences"
            memory_results = await memories.search(query, self.memory_top_k)
            # Always loaded, whatever the message: commitments due within a week either side.
            # "Days until due" is computed here so the model never does date arithmetic.
            today = today_ist()
            due = await memories.repository.commitments_due(
                today - timedelta(days=COMMITMENT_WINDOW_DAYS),
                today + timedelta(days=COMMITMENT_WINDOW_DAYS),
            )
            # The whole picture, honest about gaps: headline metrics with their basis, and what
            # each data layer covers (app/metrics). Unknown values say "unknown", never 0.
            profile = await financial_profile(state["user_id"], session, as_of=today)
            context: dict[str, object] = {
                "today": today.isoformat(),
                "financial_profile": profile_for_agent(profile),
                "messages": [
                    {"role": message.role.value, "content": message.content} for message in history
                ],
                "goals": [_goal_context(goal, today) for goal in goals],
                "memories": [
                    {
                        "id": str(item.memory.id),
                        "kind": item.memory.kind.value,
                        "content": item.memory.content,
                        "due_on": item.memory.due_on.isoformat() if item.memory.due_on else None,
                        "similarity_score": round(item.score, 4),
                    }
                    for item in memory_results
                ],
                "commitments_due_soon": [
                    {
                        "id": str(memory.id),
                        "content": memory.content,
                        "due_on": memory.due_on.isoformat() if memory.due_on else None,
                        "days_until_due": (memory.due_on - today).days if memory.due_on else None,
                    }
                    for memory in due
                ],
            }
            await log(
                state,
                "retrieve_context",
                "context_retrieved",
                {
                    "message_count": len(history),
                    "goal_count": len(goals),
                    "memory_count": len(memory_results),
                    "memory_ids": [str(item.memory.id) for item in memory_results],
                    "commitments_due_ids": [str(memory.id) for memory in due],
                },
                round((perf_counter() - started) * 1000),
            )
            for item in memory_results:
                await log(
                    state,
                    "retrieve_context",
                    "memory_read",
                    {
                        "memory_id": str(item.memory.id),
                        "kind": item.memory.kind.value,
                        "similarity_score": round(item.score, 4),
                        "content_preview": item.memory.content[:200],
                    },
                )
            return {"context": context}

        async def plan_tools(state: AgentState) -> dict[str, object]:
            started = perf_counter()
            planning_round = state.get("planning_rounds", 0) + 1
            done = state.get("tool_results", [])
            result = await self.model.plan_tools(
                state["message"],
                IntentKind(state["intent"]),
                state["context"],
                [definition.openai_schema() for definition in tools.values()],
                [_result_for_planner(item) for item in done],
            )
            already = {_call_key(item) for item in done}
            proposed = [call.model_dump(mode="json") for call in result.value.calls]
            fresh = [call for call in proposed if _call_key(call) not in already]
            budget = MAX_TOOL_CALLS - len(done)
            calls = fresh[: max(budget, 0)]
            limit_reached = len(fresh) > len(calls)
            await log(
                state,
                "plan_tools",
                "tool_plan_decided",
                {
                    "round": planning_round,
                    "planned_tools": [
                        {"name": call["name"], "args_summary": call["arguments"]} for call in calls
                    ],
                    "repeats_dropped": len(proposed) - len(fresh),
                    "llm_input_tokens": result.usage.input_tokens,
                    "llm_output_tokens": result.usage.output_tokens,
                },
                round((perf_counter() - started) * 1000),
            )
            if limit_reached:
                await log(
                    state,
                    "plan_tools",
                    "tool_limit_reached",
                    {
                        "round": planning_round,
                        "max_tool_calls": MAX_TOOL_CALLS,
                        "not_run": [str(call["name"]) for call in fresh[len(calls) :]],
                    },
                )
            return {
                "tool_calls": calls,
                "planning_rounds": planning_round,
                "tool_limit_reached": state.get("tool_limit_reached", False) or limit_reached,
                "total_tokens": state.get("total_tokens", 0) + result.usage.total_tokens,
            }

        def after_planning(state: AgentState) -> str:
            return "execute_tools" if state.get("tool_calls") else "maybe_extract_memory"

        def after_tools(state: AgentState) -> str:
            # Plan again with the results in view, unless out of rounds or call budget.
            if (
                state.get("planning_rounds", 0) < MAX_PLANNING_ROUNDS
                and len(state.get("tool_results", [])) < MAX_TOOL_CALLS
                and not state.get("tool_limit_reached", False)
            ):
                return "plan_tools"
            return "maybe_extract_memory"

        async def execute_tools(state: AgentState) -> dict[str, object]:
            results: list[dict[str, object]] = list(state.get("tool_results", []))
            for call in state.get("tool_calls", []):
                name = str(call["name"])
                arguments = cast(dict[str, object], call.get("arguments", {}))
                await emit({"type": "status", "text": tool_status(name)})
                result, duration_ms = await execute_tool(
                    name, arguments, state["user_id"], session, tools
                )
                results.append(result)
                await log(
                    state,
                    "execute_tools",
                    "tool_call",
                    {
                        "tool_name": name,
                        "args": arguments,
                        "result_summary": cast(dict[str, object], result.get("summary", {})),
                        "error": result.get("error"),
                    },
                    duration_ms,
                )
            return {"tool_results": results}

        async def maybe_extract_memory(state: AgentState) -> dict[str, object]:
            # The tools are done, so the chart choice can start now and run alongside memory
            # extraction and the reply, instead of holding up the end of the turn.
            start_chart_choice(state)
            if state["cold_start"] or state["trigger_message_id"] is None:
                return {"memory_writes": []}
            started = perf_counter()
            today = today_ist()
            result = await self.model.extract_memories(
                state["message"], _extraction_context(state, today)
            )
            candidates = result.value.candidates
            await log(
                state,
                "maybe_extract_memory",
                "memory_extracted",
                {
                    "candidates": [
                        {
                            "kind": candidate.kind.value,
                            "content_preview": candidate.content[:200],
                            "confidence": candidate.confidence,
                            "supersedes_memory_id": candidate.supersedes_memory_id,
                        }
                        for candidate in candidates
                    ],
                    "completed_memory_ids": result.value.completed_memory_ids,
                    "goal_candidates": [
                        {
                            "description_preview": goal.description[:200],
                            "action": goal.action.value,
                            "target_amount_rupees": goal.target_amount_rupees,
                            "target_date": goal.target_date,
                        }
                        for goal in result.value.goals
                    ],
                    "llm_input_tokens": result.usage.input_tokens,
                    "llm_output_tokens": result.usage.output_tokens,
                },
                round((perf_counter() - started) * 1000),
            )
            written: list[str] = []
            for candidate in candidates:
                write_result = await memories.write(
                    candidate.kind,
                    candidate.content,
                    candidate.confidence,
                    state["trigger_message_id"],
                    supersedes=_uuid_or_none(candidate.supersedes_memory_id),
                    due_on=commitment_due_date(state["message"], candidate.content, today)
                    if candidate.kind == MemoryKind.COMMITMENT
                    else None,
                )
                written.append(str(write_result.memory.id))
                await log(
                    state,
                    "maybe_extract_memory",
                    "memory_write",
                    {
                        "memory_id": str(write_result.memory.id),
                        "kind": write_result.memory.kind.value,
                        "content_preview": write_result.memory.content[:200],
                        "relation_to_existing": write_result.relation,
                        "superseded_memory_id": str(write_result.superseded_id)
                        if write_result.superseded_id
                        else None,
                        "embedding_status": write_result.memory.embedding_status.value,
                        "due_on": write_result.memory.due_on.isoformat()
                        if write_result.memory.due_on
                        else None,
                    },
                )

            for raw_id in result.value.completed_memory_ids:
                memory_id = _uuid_or_none(raw_id)
                archived = await memories.complete(memory_id) if memory_id else None
                await log(
                    state,
                    "maybe_extract_memory",
                    "memory_archived",
                    {
                        "memory_id": raw_id,
                        "reason": "completed",
                        "archived": archived is not None,
                        "content_preview": archived.content[:200] if archived else None,
                    },
                )

            context = state["context"]
            if result.value.goals:
                goal_repository = GoalRepository(session, state["user_id"])
                goal_results = await apply_goal_candidates(
                    goal_repository, result.value.goals, today
                )
                await session.commit()
                for goal_result in goal_results:
                    goal = goal_result.goal
                    await log(
                        state,
                        "maybe_extract_memory",
                        "goal_extracted",
                        {
                            "goal_id": str(goal.id),
                            "description_preview": goal.description[:200],
                            "action": goal_result.action,
                            "target_amount_paise": goal.target_amount_paise,
                            "target_date": goal.target_date.isoformat()
                            if goal.target_date
                            else None,
                            "dropped_fields": goal_result.dropped,
                        },
                    )
                # The reply in this same turn should know about the goal it just heard.
                context = {
                    **context,
                    "goals": [_goal_context(g, today) for g in await goal_repository.list_active()],
                }
            return {
                "context": context,
                "memory_writes": written,
                "total_tokens": state.get("total_tokens", 0) + result.usage.total_tokens,
            }

        async def synthesize_response(state: AgentState) -> dict[str, object]:
            started = perf_counter()
            synthesis_context = state["context"]
            if state.get("tool_limit_reached"):
                synthesis_context = {
                    **synthesis_context,
                    "note": "The tool-call limit for this turn was reached before every check "
                    "could run. Answer from what was checked and say plainly what you could "
                    "not check.",
                }
            intent = IntentKind(state["intent"])
            candidates, chart_task = start_chart_choice(state)
            cleaner = StreamCleaner(today_ist())

            async def stream_delta(chunk: str) -> None:
                if text := cleaner.feed(chunk):
                    await emit({"type": "delta", "text": text})

            await emit({"type": "status", "text": "Writing your answer"})
            result = await self.model.synthesize(
                state["message"],
                intent,
                synthesis_context,
                state.get("tool_results", []),
                state["cold_start"],
                on_delta=stream_delta if on_event is not None else None,
            )
            choice, chart_reason, chart_tokens, chart_error = await chart_task
            if on_event is not None and (rest := cleaner.flush()):
                await emit({"type": "delta", "text": rest})
            chosen = next((c for c in candidates if c.chart.chart_id == choice), None)
            if chosen is not None:
                await emit({"type": "chart", "chart": chosen.chart.model_dump(mode="json")})
            if candidates:
                await log(
                    state,
                    "synthesize_response",
                    "chart_selected",
                    {
                        "candidates": [c.chart.chart_id for c in candidates],
                        "chosen": chosen.chart.chart_id if chosen else None,
                        "reason": chart_reason,
                        "chooser_error": chart_error,
                    },
                )
            reply, markdown_removed = to_plain_text(result.value)
            reply = readable_dates(reply, today_ist())
            context = state["context"]
            history = cast(list[dict[str, object]], context.get("messages", []))
            # Amounts the reply may quote: tool data, goals, memories, and the conversation so
            # far. Earlier replies count because each was checked in its own turn: a wrong
            # figure is flagged where it first appears, so repeating it adds no new error.
            known = known_amounts(
                [
                    [item.get("result") for item in state.get("tool_results", [])],
                    context.get("goals", []),
                    context.get("memories", []),
                    state["message"],
                    [m.get("content") for m in history],
                ]
            )
            await log(
                state,
                "synthesize_response",
                "response_synthesized",
                {
                    "response_length": len(reply),
                    "ungrounded_amounts": ungrounded_amounts(reply, known),
                    "markdown_removed": markdown_removed,
                    "llm_input_tokens": result.usage.input_tokens,
                    "llm_output_tokens": result.usage.output_tokens,
                    "tool_results_used": [
                        str(item.get("name"))
                        for item in state.get("tool_results", [])
                        if item.get("error") is None
                    ],
                },
                round((perf_counter() - started) * 1000),
            )
            return {
                "response": reply,
                "chart": chosen.chart.model_dump(mode="json") if chosen else None,
                "total_tokens": state.get("total_tokens", 0)
                + result.usage.total_tokens
                + chart_tokens,
            }

        builder = StateGraph(AgentState)
        builder.add_node("classify_turn", classify_turn)
        builder.add_node("parse_intent", parse_intent)
        builder.add_node("retrieve_context", retrieve_context)
        builder.add_node("plan_tools", plan_tools)
        builder.add_node("execute_tools", execute_tools)
        builder.add_node("maybe_extract_memory", maybe_extract_memory)
        builder.add_node("synthesize_response", synthesize_response)
        builder.add_edge(START, "classify_turn")
        builder.add_edge("classify_turn", "parse_intent")
        builder.add_edge("parse_intent", "retrieve_context")
        builder.add_edge("retrieve_context", "plan_tools")
        builder.add_conditional_edges("plan_tools", after_planning)
        builder.add_conditional_edges("execute_tools", after_tools)
        builder.add_edge("maybe_extract_memory", "synthesize_response")
        builder.add_edge("synthesize_response", END)
        try:
            final = await builder.compile().ainvoke(initial)
        finally:
            # A turn that failed before the reply leaves the chart choice running.
            if (task := chart_job.get("task")) is not None and not task.done():
                task.cancel()
        return cast(AgentState, final)
