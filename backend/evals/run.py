"""Run the agent evals.

    uv run python -m evals.run                      # all scenarios, deterministic local model
    uv run python -m evals.run --model openai -v    # real model, cheap profile (default)
    uv run python -m evals.run --model openai --profile quality -v  # evaluate the product
    uv run python -m evals.run flow2_affordability  # selected scenarios

Each persona run gets a fresh in-memory SQLite database and an in-memory vector store, so the
only external dependency is the LLM in `--model openai` mode.

Outcomes per turn: PASS, FAIL, XFAIL (only checks marked as a known gap failed) and XPASS
(a check marked as a known gap passed, so the gap may be fixed and the marker can go).
The process exits non-zero on any FAIL, and on XPASS with `--strict`.
"""

import argparse
import asyncio
import json
import math
import sys
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.agent.graph import AgentGraphRunner
from app.agent.model import AgentModel, LocalAgentModel, OpenAIAgentModel
from app.config import MODEL_PROFILES, TUNING, Tuning, get_settings
from app.db.base import Base
from app.db.models import BudgetLine, Goal, Memory, User
from app.domain.enums import GoalStatus, MemoryStatus
from app.memory.vector_store import VectorMatch
from app.repositories.decision_logs import DecisionLogRepository
from app.seed.service import seed_user
from app.services.conversations import ConversationService, TurnResult
from evals.checks import (
    Failure,
    SessionState,
    TurnObservation,
    run_session_checks,
    run_turn_checks,
)
from evals.scenario import KnownGaps, Scenario, load_scenarios

RESULTS_DIR = Path(__file__).parent / "results"

# Applied to every turn and opener unless a scenario overrides the key. A wrong rupee amount
# is never acceptable, so this doesn't rely on each scenario remembering to ask for it.
DEFAULT_TURN_CHECKS: dict[str, Any] = {
    "amounts_grounded": True,
    "plain_text": True,  # the app shows replies as plain text, so markdown leaks through
    "ends_with_question": True,  # product.md: one offered next step, every reply
}


class InMemoryVectorStore:
    """Cosine-similarity store with the same contract as `QdrantMemoryStore`."""

    def __init__(self) -> None:
        self.points: dict[uuid.UUID, tuple[uuid.UUID, list[float]]] = {}

    async def upsert(self, memory_id: uuid.UUID, user_id: uuid.UUID, vector: list[float]) -> str:
        self.points[memory_id] = (user_id, vector)
        return str(memory_id)

    async def search(
        self, user_id: uuid.UUID, vector: list[float], limit: int
    ) -> list[VectorMatch]:
        def cosine(a: list[float], b: list[float]) -> float:
            norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
            return sum(x * y for x, y in zip(a, b, strict=True)) / norm if norm else 0.0

        matches = [
            VectorMatch(memory_id, cosine(stored, vector))
            for memory_id, (owner, stored) in self.points.items()
            if owner == user_id
        ]
        return sorted(matches, key=lambda m: m.score, reverse=True)[:limit]


def build_model(kind: str, profile: str | None, tuning: Tuning) -> tuple[AgentModel, str]:
    """The model to run, plus a label naming the exact models for the summary line."""
    if kind == "local":
        return LocalAgentModel(256), "local"
    settings = get_settings()
    profile = profile or settings.model_profile
    heavy, fast = MODEL_PROFILES[profile]
    api_key = settings.openai_key()
    if not api_key:
        raise SystemExit("--model openai needs OPENAI_API_KEY (env var or backend/.env.local)")
    model = OpenAIAgentModel(
        api_key,
        heavy,
        fast,
        tuning.embedding_model,
        tuning.embedding_dimensions,
        tuning.llm_timeout_seconds,
        tuning.llm_max_retries,
        prompt_version=tuning.prompt_version,
    )
    label = f"openai/{profile} ({heavy} + {fast}, prompt {tuning.prompt_version})"
    return model, label


@dataclass
class Outcome:
    scenario: str
    persona: str
    session: str
    label: str
    user: str
    status: str  # PASS | FAIL | XFAIL | XPASS
    failures: list[str] = field(default_factory=list)
    known_gaps: list[str] = field(default_factory=list)
    response: str = ""
    tools: list[str] = field(default_factory=list)
    intent: str | None = None
    tokens: int = 0
    duration_ms: int = 0
    chart: str | None = None


def _judge(failures: list[Failure], gaps: KnownGaps, expect: dict[str, Any]) -> dict[str, Any]:
    """Status, readable failures and the known gaps that were in play for this check set."""
    active = {key: gap for key, gap in gaps.items() if key in expect}
    real = [(key, msg) for key, msg in failures if key not in active]
    expected = [(key, msg) for key, msg in failures if key in active]
    if real:
        status = "FAIL"
    elif expected:
        status = "XFAIL"
    elif active:
        status = "XPASS"
    else:
        status = "PASS"
    rendered = [f"{key}: {msg}" for key, msg in real] + [
        f"[{active[key]}] {key}: {msg}" for key, msg in expected
    ]
    if status == "XPASS":
        rendered.append(f"known gap(s) {sorted(set(active.values()))} now pass: remove the marker")
    return {"status": status, "failures": rendered, "known_gaps": sorted(set(active.values()))}


def _observed_fields(observed: TurnObservation, duration_ms: int) -> dict[str, Any]:
    return {
        "response": observed.response,
        "tools": observed.tools,
        "intent": observed.intent,
        "tokens": observed.tokens,
        "duration_ms": duration_ms,
        "chart": observed.chart,
    }


async def _observe(
    session: AsyncSession, user_id: uuid.UUID, result: TurnResult
) -> TurnObservation:
    events = await DecisionLogRepository(session, user_id).for_turn(result.turn.id)
    return TurnObservation.from_events(events, result.assistant_message.content)


async def _session_state(session: AsyncSession, user_id: uuid.UUID) -> SessionState:
    goals = await session.scalar(
        select(func.count(Goal.id)).where(Goal.user_id == user_id, Goal.status == GoalStatus.ACTIVE)
    )
    rows = await session.execute(
        select(Memory.kind, func.count(Memory.id))
        .where(Memory.user_id == user_id, Memory.status == MemoryStatus.ACTIVE)
        .group_by(Memory.kind)
    )
    budget = await session.scalars(select(BudgetLine).where(BudgetLine.user_id == user_id))
    user = await session.get(User, user_id)
    target = user.savings_target_paise if user is not None else None
    return SessionState(
        active_goals=int(goals or 0),
        active_memory_kinds={str(kind.value): int(count) for kind, count in rows.all()},
        budget_rupees={line.envelope: line.amount_paise // 100 for line in budget},
        savings_target_rupees=target // 100 if target is not None else None,
    )


async def run_persona(
    scenario: Scenario, persona: str, model: AgentModel, real_model: bool
) -> list[Outcome]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    outcomes: list[Outcome] = []
    try:
        async with factory() as session:
            user = User(auth0_id=f"eval|{scenario.name}|{persona}", email=f"{persona}@evals.local")
            session.add(user)
            await session.flush()
            await seed_user(
                session, user.id, persona, seed=f"eval-{scenario.name}", as_of=date.today()
            )
            await session.commit()

            runner = AgentGraphRunner(
                model,
                InMemoryVectorStore(),
                TUNING.memory_top_k,
                TUNING.memory_duplicate_threshold,
            )
            # A plain value: a failed turn rolls the session back, which expires `user`.
            user_id = user.id
            service = ConversationService(session, user_id, runner)

            for spec in scenario.sessions:
                base: dict[str, Any] = {
                    "scenario": scenario.name,
                    "persona": persona,
                    "session": spec.name,
                }

                if spec.opener:
                    started = perf_counter()
                    conversation, opener = await service.create_with_opener()
                    conversation_id = conversation.id
                    elapsed = round((perf_counter() - started) * 1000)
                    if opener is None:
                        observed = TurnObservation(error="opener generation failed")
                    else:
                        observed = await _observe(session, user_id, opener)
                    opener_expect = {**DEFAULT_TURN_CHECKS, **spec.opener_expect}
                    failures = run_turn_checks(observed, opener_expect)
                    outcomes.append(
                        Outcome(
                            **base,
                            label="opener",
                            user="(cold start)",
                            **_judge(failures, spec.opener_known_gaps, opener_expect),
                            **_observed_fields(observed, elapsed),
                        )
                    )
                else:
                    conversation = await service.conversations.create()
                    await session.commit()
                    conversation_id = conversation.id

                for index, turn in enumerate(spec.turns, start=1):
                    expect = {
                        **DEFAULT_TURN_CHECKS,
                        **turn.expect,
                        **(turn.expect_openai if real_model else {}),
                    }
                    started = perf_counter()
                    try:
                        result = await service.run_turn(
                            conversation_id, turn.user, idempotency_key=uuid.uuid4()
                        )
                        observed = await _observe(session, user_id, result)
                    except Exception as exc:  # A crashing turn is a result, not a harness error.
                        await session.rollback()
                        observed = TurnObservation(error=f"{type(exc).__name__}: {exc}")
                    elapsed = round((perf_counter() - started) * 1000)
                    failures = run_turn_checks(observed, expect)
                    outcomes.append(
                        Outcome(
                            **base,
                            label=f"turn {index}",
                            user=turn.user,
                            **_judge(failures, turn.known_gaps, expect),
                            **_observed_fields(observed, elapsed),
                        )
                    )

                if spec.after is not None:
                    expect = {
                        **spec.after.expect,
                        **(spec.after.expect_openai if real_model else {}),
                    }
                    state = await _session_state(session, user_id)
                    failures = run_session_checks(state, expect)
                    outcomes.append(
                        Outcome(
                            **base,
                            label="after",
                            user="(session state)",
                            **_judge(failures, spec.after.known_gaps, expect),
                        )
                    )
    finally:
        await engine.dispose()
    return outcomes


COLOURS = {"PASS": "\033[32m", "FAIL": "\033[31m", "XFAIL": "\033[33m", "XPASS": "\033[36m"}


def _print(outcomes: list[Outcome], verbose: bool, colour: bool) -> None:
    current = None
    for item in outcomes:
        header = f"{item.scenario} [{item.persona}]"
        if header != current:
            print(f"\n{header}")
            current = header
        status = f"{COLOURS[item.status]}{item.status:<5}\033[0m" if colour else f"{item.status:<5}"
        gaps = f"  (known: {', '.join(item.known_gaps)})" if item.known_gaps else ""
        print(f"  {status}  {item.session} / {item.label}: {item.user[:70]}{gaps}")
        if item.label != "after" and (verbose or item.status != "PASS"):
            print(
                f"         intent={item.intent} tools={item.tools} chart={item.chart} "
                f"tokens={item.tokens} {item.duration_ms}ms"
            )
        for failure in item.failures:
            print(f"         - {failure}")
        if verbose and item.response:
            print(f"         > {item.response}")


async def main(argv: list[str] | None = None) -> int:
    # Windows consoles default to cp1252, which can't print ₹.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Run Vitta agent evals.")
    parser.add_argument("scenarios", nargs="*", help="scenario names (default: all)")
    parser.add_argument("--model", choices=["local", "openai"], default="local")
    parser.add_argument(
        "--profile",
        choices=["cheap", "quality"],
        help="OpenAI model profile (default: MODEL_PROFILE setting, which defaults to cheap)",
    )
    parser.add_argument(
        "--prompt",
        help=f"system prompt version to try, e.g. v0.1 (default: {TUNING.prompt_version}, "
        "from app/config.py)",
    )
    parser.add_argument("--persona", help="only run this persona (A-E)")
    parser.add_argument("-v", "--verbose", action="store_true", help="print every response")
    parser.add_argument("--strict", action="store_true", help="treat XPASS as a failure")
    parser.add_argument("--no-save", action="store_true", help="don't write results JSON")
    args = parser.parse_args(argv)

    scenarios = load_scenarios(args.scenarios or None)
    tuning = TUNING if args.prompt is None else Tuning(prompt_version=args.prompt)
    model, model_label = build_model(args.model, args.profile, tuning)
    outcomes: list[Outcome] = []
    try:
        for scenario in scenarios:
            for persona in scenario.personas:
                if args.persona and persona != args.persona.upper():
                    continue
                outcomes += await run_persona(scenario, persona, model, args.model == "openai")
    finally:
        await model.close()

    _print(outcomes, args.verbose, colour=sys.stdout.isatty())
    counts = {status: sum(o.status == status for o in outcomes) for status in COLOURS}
    tokens = sum(o.tokens for o in outcomes)
    print(
        f"\n{len(outcomes)} checks · "
        + " · ".join(f"{k} {v}" for k, v in counts.items())
        + f" · model={model_label} · tokens={tokens}"
    )

    if not args.no_save:
        RESULTS_DIR.mkdir(exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        profile = args.profile or get_settings().model_profile
        suffix = "local" if args.model == "local" else f"openai-{profile}"
        path = RESULTS_DIR / f"{stamp}-{suffix}.json"
        path.write_text(
            json.dumps([asdict(o) for o in outcomes], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"results: {path}")

    failed = counts["FAIL"] > 0 or (args.strict and counts["XPASS"] > 0)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
