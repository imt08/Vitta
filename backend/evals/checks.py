"""Assertions over what one agent turn did, read from its decision log.

Turn checks (keys allowed under `expect`, `expect_openai` and `opener_expect`):

    intent: affordability_check | [a, b]   classified intent is one of these
    tools_include: [name, ...]             every tool was called
    tools_include_any: [name, ...]         at least one of these was called
    tools_exclude: [name, ...]             none of these was called
    tools_in_order: [name, ...]            called in this relative order (subsequence)
    max_tool_calls: int
    no_tool_errors: true
    tool_summary_min: {tool: {field: n}}   a call's result_summary[field] >= n
    memory_reads_min: int
    memory_writes_min: int
    memory_writes_max: int
    memory_write_kinds: [kind, ...]        each kind was written at least once
    memory_write_relations: [rel, ...]     each relation appeared (new / duplicate / supersede)
    goals_extracted_min: int               `goal_extracted` events
    memories_archived_min: int             commitments archived as done (`memory_archived`)
    amounts_grounded: true                 every rupee amount in the reply matches the data
    plain_text: true                       no markdown (bold, headings, bullet or numbered lists)
    ends_with_question: true               the reply ends by offering one next step as a question
                                           (applied to every turn by default; see evals/run.py)
    event_kinds_include: [kind, ...]
    response_max_chars: int
    response_mentions_any: [text, ...]     case-insensitive
    response_mentions_all: [text, ...]
    response_excludes: [text, ...]
    chart_any: [prefix, ...]               a chart was shown whose id starts with one of these
                                           (affordability, savings, spending, weekend, comparison)
    no_chart: true                         no chart was shown

Session checks (keys allowed under `after.expect`), evaluated against the database:

    active_goals_min: int
    active_memories_by_kind: {kind: n}     exactly n active memories of that kind
    active_memory_kinds: [kind, ...]       at least one active memory of each kind
    budget_lines: {envelope: rupees}       the saved budget has exactly these amounts
    budget_saved: true | false             whether a budget has been saved at all
    savings_target_rupees: int             the user's saved monthly savings target
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.db.models import AgentDecisionLog


@dataclass
class TurnObservation:
    """Everything the checks need from one turn, distilled from its decision log."""

    response: str = ""
    error: str | None = None
    intent: str | None = None
    tools: list[str] = field(default_factory=list)
    tool_errors: list[str] = field(default_factory=list)
    tool_summaries: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    memory_reads: int = 0
    memory_writes: list[tuple[str, str]] = field(default_factory=list)  # (kind, relation)
    goals_extracted: int = 0
    memories_archived: int = 0
    ungrounded_amounts: list[str] = field(default_factory=list)
    event_kinds: list[str] = field(default_factory=list)
    chart: str | None = None
    tokens: int = 0

    @classmethod
    def from_events(cls, events: list[AgentDecisionLog], response: str) -> "TurnObservation":
        observation = cls(response=response)
        for event in events:
            payload = event.payload or {}
            observation.event_kinds.append(event.event_kind)
            if event.event_kind == "intent_classified":
                observation.intent = str(payload.get("intent"))
            elif event.event_kind == "tool_call":
                name = str(payload.get("tool_name"))
                observation.tools.append(name)
                if payload.get("error"):
                    observation.tool_errors.append(f"{name}: {payload['error']}")
                summary = payload.get("result_summary")
                observation.tool_summaries.append(
                    (name, summary if isinstance(summary, dict) else {})
                )
            elif event.event_kind == "memory_read":
                observation.memory_reads += 1
            elif event.event_kind == "memory_write":
                observation.memory_writes.append(
                    (str(payload.get("kind")), str(payload.get("relation_to_existing")))
                )
            elif event.event_kind == "memory_archived" and payload.get("archived"):
                observation.memories_archived += 1
            elif event.event_kind == "chart_selected":
                chosen = payload.get("chosen")
                observation.chart = str(chosen) if chosen else None
            elif event.event_kind == "goal_extracted":
                observation.goals_extracted += 1
            elif event.event_kind == "response_synthesized":
                observation.ungrounded_amounts = [
                    str(a) for a in payload.get("ungrounded_amounts") or []
                ]
            elif event.event_kind == "turn_end":
                observation.tokens = int(payload.get("total_llm_tokens") or 0)
                if payload.get("error"):
                    observation.error = str(payload["error"])
        return observation


def _names(value: Any) -> list[str]:
    return [str(item) for item in (value if isinstance(value, list) else [value])]


def _is_subsequence(wanted: list[str], seen: list[str]) -> bool:
    remaining = iter(seen)
    return all(any(item == name for item in remaining) for name in wanted)


TurnCheck = Callable[[TurnObservation, Any], str | None]


def _intent(o: TurnObservation, v: Any) -> str | None:
    allowed = _names(v)
    return None if o.intent in allowed else f"intent {o.intent!r} not in {allowed}"


def _tools_include(o: TurnObservation, v: Any) -> str | None:
    missing = [name for name in _names(v) if name not in o.tools]
    return f"tools not called: {missing} (called {o.tools})" if missing else None


def _tools_include_any(o: TurnObservation, v: Any) -> str | None:
    wanted = _names(v)
    return None if set(wanted) & set(o.tools) else f"none of {wanted} called (called {o.tools})"


def _tools_exclude(o: TurnObservation, v: Any) -> str | None:
    called = [name for name in _names(v) if name in o.tools]
    return f"tools should not be called: {called}" if called else None


def _tools_in_order(o: TurnObservation, v: Any) -> str | None:
    wanted = _names(v)
    return None if _is_subsequence(wanted, o.tools) else f"order {wanted} not in {o.tools}"


def _max_tool_calls(o: TurnObservation, v: Any) -> str | None:
    return f"{len(o.tools)} tool calls > {v}" if len(o.tools) > int(v) else None


def _no_tool_errors(o: TurnObservation, v: Any) -> str | None:
    return f"tool errors: {o.tool_errors}" if v and o.tool_errors else None


def _tool_summary_min(o: TurnObservation, v: Any) -> str | None:
    problems: list[str] = []
    for tool, fields in dict(v).items():
        summaries = [summary for name, summary in o.tool_summaries if name == tool]
        if not summaries:
            problems.append(f"{tool} not called")
            continue
        for key, minimum in dict(fields).items():
            best = max(int(summary.get(key) or 0) for summary in summaries)
            if best < int(minimum):
                problems.append(f"{tool}.{key}={best} < {minimum}")
    return "; ".join(problems) or None


def _memory_reads_min(o: TurnObservation, v: Any) -> str | None:
    return f"memory reads {o.memory_reads} < {v}" if o.memory_reads < int(v) else None


def _memory_writes_min(o: TurnObservation, v: Any) -> str | None:
    count = len(o.memory_writes)
    return f"memory writes {count} < {v}" if count < int(v) else None


def _memory_writes_max(o: TurnObservation, v: Any) -> str | None:
    count = len(o.memory_writes)
    return f"memory writes {count} > {v}" if count > int(v) else None


def _memory_write_kinds(o: TurnObservation, v: Any) -> str | None:
    written = {kind for kind, _ in o.memory_writes}
    missing = [kind for kind in _names(v) if kind not in written]
    return f"memory kinds not written: {missing} (wrote {sorted(written)})" if missing else None


def _memory_write_relations(o: TurnObservation, v: Any) -> str | None:
    seen = {relation for _, relation in o.memory_writes}
    missing = [rel for rel in _names(v) if rel not in seen]
    return f"memory relations missing: {missing} (saw {sorted(seen)})" if missing else None


_MARKDOWN = re.compile(r"\*\*|__|^\s*(?:#{1,6}\s|[-*•]\s|\d+[.)]\s)", re.MULTILINE)


def _plain_text(o: TurnObservation, v: Any) -> str | None:
    found = _MARKDOWN.findall(o.response)
    return f"markdown in reply: {sorted(set(m.strip() for m in found))}" if v and found else None


def _ends_with_question(o: TurnObservation, v: Any) -> str | None:
    tail = o.response.rstrip().rstrip('"”’)').rstrip()
    return "reply does not end with a question" if v and not tail.endswith("?") else None


def _amounts_grounded(o: TurnObservation, v: Any) -> str | None:
    if v and o.ungrounded_amounts:
        return f"amounts not found in the data: {o.ungrounded_amounts}"
    return None


def _memories_archived_min(o: TurnObservation, v: Any) -> str | None:
    count = o.memories_archived
    return f"memories archived {count} < {v}" if count < int(v) else None


def _goals_extracted_min(o: TurnObservation, v: Any) -> str | None:
    count = o.goals_extracted
    return f"goals extracted {count} < {v}" if count < int(v) else None


def _event_kinds_include(o: TurnObservation, v: Any) -> str | None:
    missing = [kind for kind in _names(v) if kind not in o.event_kinds]
    return f"events missing: {missing}" if missing else None


def _response_max_chars(o: TurnObservation, v: Any) -> str | None:
    size = len(o.response)
    return f"response is {size} chars > {v}" if size > int(v) else None


def _response_mentions_any(o: TurnObservation, v: Any) -> str | None:
    text = o.response.lower()
    wanted = _names(v)
    return None if any(w.lower() in text for w in wanted) else f"response mentions none of {wanted}"


def _response_mentions_all(o: TurnObservation, v: Any) -> str | None:
    text = o.response.lower()
    missing = [w for w in _names(v) if w.lower() not in text]
    return f"response does not mention {missing}" if missing else None


def _response_excludes(o: TurnObservation, v: Any) -> str | None:
    text = o.response.lower()
    found = [w for w in _names(v) if w.lower() in text]
    return f"response should not mention {found}" if found else None


def _chart_any(o: TurnObservation, v: Any) -> str | None:
    prefixes = tuple(f"{name}_" for name in _names(v))
    if o.chart is None:
        return f"expected a chart ({', '.join(_names(v))}), none shown"
    return None if o.chart.startswith(prefixes) else f"chart {o.chart} is not one of {_names(v)}"


def _no_chart(o: TurnObservation, v: Any) -> str | None:
    return f"no chart expected, showed {o.chart}" if v and o.chart else None


TURN_CHECKS: dict[str, TurnCheck] = {
    "intent": _intent,
    "tools_include": _tools_include,
    "tools_include_any": _tools_include_any,
    "tools_exclude": _tools_exclude,
    "tools_in_order": _tools_in_order,
    "max_tool_calls": _max_tool_calls,
    "no_tool_errors": _no_tool_errors,
    "tool_summary_min": _tool_summary_min,
    "memory_reads_min": _memory_reads_min,
    "memory_writes_min": _memory_writes_min,
    "memory_writes_max": _memory_writes_max,
    "memory_write_kinds": _memory_write_kinds,
    "memory_write_relations": _memory_write_relations,
    "goals_extracted_min": _goals_extracted_min,
    "memories_archived_min": _memories_archived_min,
    "amounts_grounded": _amounts_grounded,
    "plain_text": _plain_text,
    "ends_with_question": _ends_with_question,
    "event_kinds_include": _event_kinds_include,
    "response_max_chars": _response_max_chars,
    "response_mentions_any": _response_mentions_any,
    "response_mentions_all": _response_mentions_all,
    "response_excludes": _response_excludes,
    "chart_any": _chart_any,
    "no_chart": _no_chart,
}


# (check key, message). The key "turn" means the turn itself crashed.
Failure = tuple[str, str]


def run_turn_checks(observation: TurnObservation, expect: dict[str, Any]) -> list[Failure]:
    failures: list[Failure] = []
    if observation.error:
        failures.append(("turn", f"turn failed: {observation.error}"))
    for key, value in expect.items():
        check = TURN_CHECKS.get(key)
        if check is None:
            raise ValueError(f"unknown turn check {key!r}; see evals/checks.py")
        failure = check(observation, value)
        if failure:
            failures.append((key, failure))
    return failures


@dataclass
class SessionState:
    """Database state after a session, for `after` checks."""

    active_goals: int
    active_memory_kinds: dict[str, int]
    budget_rupees: dict[str, int] = field(default_factory=dict)
    savings_target_rupees: int | None = None


def run_session_checks(state: SessionState, expect: dict[str, Any]) -> list[Failure]:
    failures: list[Failure] = []
    for key, value in expect.items():
        if key == "active_goals_min":
            if state.active_goals < int(value):
                failures.append((key, f"{state.active_goals} active goals < {value}"))
        elif key == "active_memories_by_kind":
            for kind, wanted in dict(value).items():
                actual = state.active_memory_kinds.get(str(kind), 0)
                if actual != int(wanted):
                    failures.append((key, f"{actual} active {kind} memories, wanted {wanted}"))
        elif key == "active_memory_kinds":
            missing = [k for k in _names(value) if not state.active_memory_kinds.get(k)]
            if missing:
                failures.append((key, f"no active memories of kind {missing}"))
        elif key == "budget_lines":
            for envelope, rupees in dict(value).items():
                saved = state.budget_rupees.get(str(envelope))
                if saved != int(rupees):
                    failures.append((key, f"budget for {envelope} is {saved}, wanted {rupees}"))
        elif key == "savings_target_rupees":
            if state.savings_target_rupees != int(value):
                failures.append((key, f"savings target is {state.savings_target_rupees}"))
        elif key == "budget_saved":
            if bool(state.budget_rupees) != bool(value):
                failures.append((key, f"budget saved: {bool(state.budget_rupees)}"))
        else:
            raise ValueError(f"unknown session check {key!r}; see evals/checks.py")
    return failures
