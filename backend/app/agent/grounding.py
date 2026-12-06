"""Keep the LLM from inventing or mis-converting money.

Two halves:

* `present_money` rewrites data before the LLM sees it: every `<name>_paise` integer becomes
  `<name>_inr`, a rupee string formatted in code ("₹35,000"). The model never converts units.
* `ungrounded_amounts` checks the reply afterwards: every ₹ amount it mentions must match an
  amount the model was given (tool results, goals, memories, or what the user said). Anything
  else, such as a 10× slip or a sum it worked out itself, is reported for the decision log.
"""

import re
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation
from typing import Any

from app.agent.presentation import category_label
from app.domain.money import format_inr

# Relative slack when matching, so "about ₹35,000" still matches ₹34,850. Far below a 10× error.
TOLERANCE = 0.02

_MULTIPLIERS = {
    "k": 1_000,
    "l": 100_000,
    "lac": 100_000,
    "lakh": 100_000,
    "lakhs": 100_000,
    "cr": 10_000_000,
    "crore": 10_000_000,
    "crores": 10_000_000,
}
_AMOUNT = re.compile(
    r"(?:₹|\brs\.?|\binr)\s*(?P<number>\d+(?:,\d+)*(?:\.\d+)?)"
    r"(?:\s*(?P<unit>crores?|cr|lakhs?|lac|k|l)\b)?",
    re.IGNORECASE,
)


def _round_for_people(paise: int) -> int:
    """₹100 and up: whole rupees (₹2,59,475, not ₹2,59,474.75). Small amounts stay exact."""
    if abs(paise) < 10_000:
        return paise
    sign = -1 if paise < 0 else 1
    return sign * ((abs(paise) + 50) // 100 * 100)


def _as_money_fields(value: dict[str, Any]) -> dict[str, Any]:
    """A metric shaped {"unit": "paise", "value": n} (app/metrics) reads like a `*_paise`
    field, so it's formatted and grounded the same way; ratios are rounded for people."""
    number = value.get("value")
    if isinstance(number, bool) or not isinstance(number, int | float):
        return value
    if value.get("unit") == "paise":
        converted = {k: v for k, v in value.items() if k != "value"}
        converted["value_paise"] = round(number)
        return converted
    if value.get("unit") == "ratio":
        return {**value, "value": round(number, 2)}
    return value


def present_money(value: Any) -> Any:
    """Copy of `value` ready for a prompt: every `*_paise` int becomes a formatted `*_inr`
    string (whole rupees from ₹100 up), and category codes become words."""
    if isinstance(value, dict):
        value = _as_money_fields(value)
        presented: dict[str, Any] = {}
        for key, item in value.items():
            if (
                isinstance(key, str)
                and key.endswith("_paise")
                and isinstance(item, int)
                and not isinstance(item, bool)
            ):
                presented[f"{key[: -len('_paise')]}_inr"] = format_inr(
                    _round_for_people(item), compact=True
                )
            elif key == "category" and isinstance(item, str):
                presented[key] = category_label(item)
            elif key in {"status", "verdict", "target_source"} and isinstance(item, str):
                # Words, not codes: otherwise a reply can say 'the status is "on_track"'.
                presented[key] = item.replace("_", " ")
            else:
                presented[key] = present_money(item)
        return presented
    if isinstance(value, list):
        return [present_money(item) for item in value]
    return value


def amounts_in_text(text: str) -> list[tuple[str, int]]:
    """Every rupee amount written in `text`, as (as written, absolute value in paise)."""
    found: list[tuple[str, int]] = []
    for match in _AMOUNT.finditer(text):
        try:
            number = Decimal(match.group("number").replace(",", ""))
        except InvalidOperation:
            continue
        unit = (match.group("unit") or "").lower()
        paise = int(number * _MULTIPLIERS.get(unit, 1) * 100)
        found.append((match.group(0).strip(), abs(paise)))
    return found


def known_amounts(sources: Iterable[Any]) -> set[int]:
    """Absolute paise values present in the data: `*_paise` ints and ₹ amounts in any text."""
    amounts: set[int] = set()

    def walk(value: Any, key: str = "") -> None:
        if isinstance(value, dict):
            for child_key, child in _as_money_fields(value).items():
                walk(child, str(child_key))
        elif isinstance(value, list):
            for child in value:
                walk(child, key)
        elif isinstance(value, bool):
            return
        elif isinstance(value, int) and key.endswith("_paise"):
            amounts.add(abs(value))
        elif isinstance(value, str):
            amounts.update(paise for _, paise in amounts_in_text(value))

    for source in sources:
        walk(source)
    return amounts


def ungrounded_amounts(response: str, known: set[int]) -> list[str]:
    """Amounts in `response` that match nothing in `known`, as written in the response."""
    misses: list[str] = []
    for written, paise in amounts_in_text(response):
        if paise == 0:
            continue
        if not any(abs(paise - value) <= TOLERANCE * value for value in known if value):
            misses.append(written)
    return misses
