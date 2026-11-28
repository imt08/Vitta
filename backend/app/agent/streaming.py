"""Streaming a reply while it's being written, with the same clean-up as the saved reply.

The saved reply goes through `to_plain_text` and `readable_dates`. Streamed text must not show
something the saved one won't (a "**" or a raw "2026-12-25"), so the cleaner holds back any
tail that might still turn into markup or a date (digits, hyphens, asterisks, underscores,
hashes, whitespace) until the next characters settle it. The `done` event still carries the
saved reply, which the client treats as the final word.
"""

import re
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Any

from app.agent.presentation import readable_dates, to_plain_text

StreamEvent = dict[str, Any]
EventSink = Callable[[StreamEvent], Awaitable[None]]

_UNSETTLED_TAIL = re.compile(r"[\s*_#\d-]*$")


class StreamCleaner:
    def __init__(self, today: date) -> None:
        self.today = today
        self.raw = ""
        self.sent = ""

    def _clean(self, text: str) -> str:
        plain, _ = to_plain_text(text)
        return readable_dates(plain, self.today)

    def _emit(self, settled: str) -> str:
        cleaned = self._clean(settled)
        if not cleaned.startswith(self.sent):
            # Clean-up of a longer prefix rewrote text already sent (rare: markup spanning the
            # boundary). Send nothing more; `done` replaces the text with the saved reply.
            return ""
        new = cleaned[len(self.sent) :]
        self.sent = cleaned
        return new

    def feed(self, chunk: str) -> str:
        """Text that is safe to show now (possibly empty)."""
        self.raw += chunk
        tail = _UNSETTLED_TAIL.search(self.raw)
        settled = self.raw[: tail.start()] if tail else self.raw
        return self._emit(settled) if settled else ""

    def flush(self) -> str:
        """Everything still held back, once the model has finished."""
        return self._emit(self.raw)


# What the person sees while a tool runs. Plain words, no tool names.
TOOL_STATUS = {
    "get_balance": "Checking your balance",
    "get_transactions": "Looking through your transactions",
    "get_upcoming_bills": "Checking your upcoming bills",
    "get_goals": "Checking your goals",
    "analyze_spending": "Looking through your spending",
    "compare_periods": "Comparing the two periods",
    "simulate_purchase": "Checking it against your bills and goals",
    "estimate_savings_room": "Working out this month's savings room",
    "search_memories": "Remembering what you've told me",
}


def tool_status(name: str) -> str:
    return TOOL_STATUS.get(name, "Checking your finances")
