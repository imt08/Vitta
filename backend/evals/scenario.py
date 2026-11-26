"""Scenario file format (YAML) and loader.

A scenario seeds one persona, then plays one or more sessions. Each session is a new
conversation, so cross-session behaviour is exercised exactly like a returning user.

    name: flow4_cross_session
    description: Commitment stated in session 1 is recalled in session 2.
    personas: [A]                 # one run per persona
    sessions:
      - name: first
        opener: false             # true = create the conversation with the Flow 0 opener
        opener_expect: {...}      # checks on the opener turn (only when opener: true)
        turns:
          - user: "I'm going to put ₹30,000 into my house fund on the 25th."
            expect: {...}         # checked with every model
            expect_openai: {...}  # checked only with the real model (judgment-dependent)
            known_gaps:           # these checks are expected to fail until the gap is fixed
              G1: [goals_extracted_min]
        after:                    # checks on DB state once the session ends
          expect: {...}
          expect_openai: {...}
          known_gaps: {G1: [active_goals_min]}

Gap IDs refer to the gaps table in docs/plan.md. A known gap marks individual checks, so any
other check that fails in the same turn is still reported as a real FAIL.

Check keys are documented in `evals/checks.py`.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

SCENARIO_DIR = Path(__file__).parent / "scenarios"


# check key -> gap ID that currently makes it fail
KnownGaps = dict[str, str]


@dataclass(frozen=True)
class TurnSpec:
    user: str
    expect: dict[str, Any] = field(default_factory=dict)
    expect_openai: dict[str, Any] = field(default_factory=dict)
    known_gaps: KnownGaps = field(default_factory=dict)


@dataclass(frozen=True)
class AfterSpec:
    expect: dict[str, Any] = field(default_factory=dict)
    expect_openai: dict[str, Any] = field(default_factory=dict)
    known_gaps: KnownGaps = field(default_factory=dict)


@dataclass(frozen=True)
class SessionSpec:
    name: str
    opener: bool
    opener_expect: dict[str, Any]
    opener_known_gaps: KnownGaps
    turns: list[TurnSpec]
    after: AfterSpec | None


@dataclass(frozen=True)
class Scenario:
    name: str
    description: str
    personas: list[str]
    sessions: list[SessionSpec]
    path: Path


def _as_dict(value: Any, where: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{where}: expected a mapping, got {type(value).__name__}")
    return value


def _as_list(value: Any, where: str) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{where}: expected a list, got {type(value).__name__}")
    return value


def _known_gaps(value: Any, where: str, *expects: dict[str, Any]) -> KnownGaps:
    """`{G1: [check, ...]}` -> `{check: "G1"}`, rejecting checks that aren't declared."""
    declared = {key for expect in expects for key in expect}
    gaps: KnownGaps = {}
    for gap, checks in _as_dict(value, f"{where}.known_gaps").items():
        for check in _as_list(checks, f"{where}.known_gaps.{gap}"):
            if check not in declared:
                raise ValueError(f"{where}.known_gaps.{gap}: {check!r} is not an expected check")
            gaps[str(check)] = str(gap)
    return gaps


def _turn(raw: Any, where: str) -> TurnSpec:
    turn = _as_dict(raw, where)
    expect = _as_dict(turn.get("expect"), f"{where}.expect")
    expect_openai = _as_dict(turn.get("expect_openai"), f"{where}.expect_openai")
    return TurnSpec(
        user=str(turn["user"]),
        expect=expect,
        expect_openai=expect_openai,
        known_gaps=_known_gaps(turn.get("known_gaps"), where, expect, expect_openai),
    )


def _after(raw: Any, where: str) -> AfterSpec | None:
    if raw is None:
        return None
    after = _as_dict(raw, where)
    expect = _as_dict(after.get("expect"), f"{where}.expect")
    expect_openai = _as_dict(after.get("expect_openai"), f"{where}.expect_openai")
    return AfterSpec(
        expect=expect,
        expect_openai=expect_openai,
        known_gaps=_known_gaps(after.get("known_gaps"), where, expect, expect_openai),
    )


def load_scenario(path: Path) -> Scenario:
    raw = _as_dict(yaml.safe_load(path.read_text(encoding="utf-8")), str(path))
    name = str(raw.get("name") or path.stem)
    sessions: list[SessionSpec] = []
    for index, session_raw in enumerate(_as_list(raw.get("sessions"), f"{name}.sessions")):
        where = f"{name}.sessions[{index}]"
        session = _as_dict(session_raw, where)
        opener_expect = _as_dict(session.get("opener_expect"), f"{where}.opener_expect")
        sessions.append(
            SessionSpec(
                name=str(session.get("name") or f"session_{index + 1}"),
                opener=bool(session.get("opener", False)),
                opener_expect=opener_expect,
                opener_known_gaps=_known_gaps(
                    session.get("opener_known_gaps"), f"{where}.opener", opener_expect
                ),
                turns=[
                    _turn(turn, f"{where}.turns[{t}]")
                    for t, turn in enumerate(_as_list(session.get("turns"), f"{where}.turns"))
                ],
                after=_after(session.get("after"), f"{where}.after"),
            )
        )
    if not sessions:
        raise ValueError(f"{name}: a scenario needs at least one session")
    personas = [str(p).upper() for p in _as_list(raw.get("personas"), name)] or ["A"]
    return Scenario(
        name=name,
        description=str(raw.get("description", "")),
        personas=personas,
        sessions=sessions,
        path=path,
    )


def load_scenarios(selected: list[str] | None = None) -> list[Scenario]:
    scenarios = [load_scenario(path) for path in sorted(SCENARIO_DIR.glob("*.yaml"))]
    if selected:
        wanted = set(selected)
        scenarios = [s for s in scenarios if s.name in wanted or s.path.stem in wanted]
        missing = wanted - {s.name for s in scenarios} - {s.path.stem for s in scenarios}
        if missing:
            raise ValueError(f"unknown scenario(s): {', '.join(sorted(missing))}")
    return scenarios
