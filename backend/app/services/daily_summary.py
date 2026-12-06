"""The end-of-day note: facts computed in code, worded by the model, checked before it's shown.

After 6pm it covers today; before that, the morning shows yesterday's. The note is stored once
per day and written again only when new transactions change the facts, so opening the app ten
times costs one model call. No one reviews these notes, so the check is strict: if any amount
in the model's wording isn't in the facts, a plain template is shown instead.
"""

import hashlib
import json
import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.grounding import known_amounts, ungrounded_amounts
from app.agent.model import AgentModel
from app.agent.presentation import category_label, readable_dates, to_plain_text
from app.db.models import DailySummary, Transaction
from app.domain.clock import IST, now_ist
from app.domain.money import format_inr_whole
from app.tools.budget import budget_report
from app.tools.finance import NOT_SPENDING_CATEGORIES, card_dues, get_upcoming_bills
from app.tools.savings import SAVINGS_CATEGORIES
from app.tools.schemas import UpcomingBillsInput

EVENING_HOUR = 18
Source = Literal["model", "template"]
HISTORY_DAYS = 90


class DaySummary(BaseModel):
    day: date
    label: Literal["Today", "Yesterday"]
    text: str
    source: Source


def _bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tzinfo=IST).astimezone(UTC)
    return start, start + timedelta(days=1)


async def _transactions(
    user_id: uuid.UUID, session: AsyncSession, start: datetime, end: datetime
) -> list[Transaction]:
    return list(
        await session.scalars(
            select(Transaction).where(
                Transaction.user_id == user_id,
                Transaction.occurred_at >= start,
                Transaction.occurred_at < end,
                Transaction.category.not_in(NOT_SPENDING_CATEGORIES),
            )
        )
    )


async def day_facts(
    user_id: uuid.UUID, session: AsyncSession, day: date, *, is_today: bool
) -> dict[str, Any]:
    """Everything the note may say, computed in code. Amounts stay in paise here; the model
    sees them formatted as rupees (present_money)."""
    start, end = _bounds(day)
    rows = await _transactions(user_id, session, start, end)
    spending = [r for r in rows if r.amount_paise < 0 and r.category not in SAVINGS_CATEGORIES]
    everyday = [r for r in spending if not r.is_recurring]
    saved = sum(
        -r.amount_paise for r in rows if r.amount_paise < 0 and r.category in SAVINGS_CATEGORIES
    )
    income = sum(r.amount_paise for r in rows if r.amount_paise > 0)

    # A usual day: day-to-day (non-recurring) spending over the last 90 days, per day.
    history_start, _ = _bounds(day - timedelta(days=HISTORY_DAYS))
    history = await _transactions(user_id, session, history_start, start)
    usual_day = round(
        sum(-r.amount_paise for r in history if r.amount_paise < 0 and not r.is_recurring)
        / HISTORY_DAYS
    )

    by_category: dict[str, int] = {}
    for row in everyday:
        by_category[row.category or "other"] = (
            by_category.get(row.category or "other", 0) - row.amount_paise
        )
    top = sorted(by_category.items(), key=lambda kv: kv[1], reverse=True)[:2]
    biggest = max(everyday, key=lambda r: -r.amount_paise, default=None)
    regular = sorted((r for r in spending if r.is_recurring), key=lambda r: r.amount_paise)

    budget = await budget_report(user_id, None, session, as_of=day)
    budget_notes = budget.warnings[:1] if budget.status == "active" else []

    due_soon = []
    for bill in await get_upcoming_bills(
        user_id, UpcomingBillsInput(horizon_days=2), session, as_of=day
    ):
        days = (bill.next_expected_at.astimezone(IST).date() - day).days
        if days >= 1:
            due_soon.append({"name": bill.name, "amount_paise": bill.amount_paise, "in_days": days})
    for card in await card_dues(user_id, session, as_of=day):
        days = (card.due_date - day).days
        if card.status != "paid" and 0 <= days <= 2:
            due_soon.append(
                {
                    "name": card.card_name,
                    "amount_paise": card.still_due_paise,
                    "minimum_paise": card.minimum_due_paise,
                    "in_days": days,
                }
            )

    return {
        "when": "today" if is_today else "yesterday",
        # Day-to-day spending is what compares with a usual day; regular payments (rent,
        # EMIs, subscriptions) land on fixed dates and are listed on their own.
        "day_to_day_spent_paise": sum(-r.amount_paise for r in everyday),
        "day_to_day_payments": len(everyday),
        "usual_day_paise": usual_day,
        "compared_with_usual": _compare(sum(-r.amount_paise for r in everyday), usual_day),
        "regular_payments": [
            {"name": r.description_clean or r.merchant, "amount_paise": -r.amount_paise}
            for r in regular
        ],
        "top_categories": [
            {"category": category_label(c), "amount_paise": amount} for c, amount in top
        ],
        "biggest": {
            "merchant": biggest.description_clean or biggest.merchant,
            "amount_paise": -biggest.amount_paise,
        }
        if biggest
        else None,
        "saved_paise": saved,
        "money_in_paise": income,
        "budget_note": budget_notes[0] if budget_notes else None,
        "due_soon": due_soon,
    }


def _compare(spent: int, usual: int) -> str:
    if spent == 0:
        return "no day-to-day spending"
    if usual == 0:
        return "no usual day to compare with"
    ratio = spent / usual
    if ratio < 0.7:
        return "lighter than usual"
    if ratio <= 1.3:
        return "about usual"
    return "heavier than usual"


def template(facts: dict[str, Any]) -> str:
    """The plain version, used when no model is available or its wording didn't check out."""
    when = "Today" if facts["when"] == "today" else "Yesterday"
    count = facts["day_to_day_payments"]
    if count == 0:
        first = f"{when} was quiet, with no day-to-day spending."
    else:
        first = (
            f"{when} you spent {format_inr_whole(facts['day_to_day_spent_paise'])} across "
            f"{count} payment{'s' if count != 1 else ''}, {facts['compared_with_usual']}."
        )
    if facts["regular_payments"]:
        names = ", ".join(r["name"] for r in facts["regular_payments"][:2])
        if count == 0:
            first = f"{when} was quiet: only regular payments went out ({names})."
        else:
            first += f" Regular payments went out too: {names}."
    extra = ""
    if facts["budget_note"]:
        extra = f" {facts['budget_note']}"
    elif facts["due_soon"]:
        due = facts["due_soon"][0]
        when_due = "tomorrow" if due["in_days"] == 1 else f"in {due['in_days']} days"
        extra = f" {due['name']} of {format_inr_whole(due['amount_paise'])} is due {when_due}."
    elif facts["saved_paise"]:
        extra = f" {format_inr_whole(facts['saved_paise'])} went into savings."
    return first + extra


def _for_wording(facts: dict[str, Any]) -> dict[str, Any]:
    """Only what happened: zeros and empties are left out, so they can't be talked about. On a
    day with no day-to-day spending the usual-day figure goes too, or it gets read as the
    amount spent (the grounding check can't catch that: the number is in the facts)."""
    shown = {key: value for key, value in facts.items() if value not in (0, None, [], "")}
    if not facts.get("day_to_day_payments"):
        shown.pop("usual_day_paise", None)
    return shown


def _key(facts: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(facts, sort_keys=True, default=str).encode()).hexdigest()


async def daily_summary(
    user_id: uuid.UUID,
    session: AsyncSession,
    model: AgentModel,
    *,
    now: datetime | None = None,
) -> DaySummary:
    moment = (now or now_ist()).astimezone(IST)
    is_today = moment.hour >= EVENING_HOUR
    day = moment.date() if is_today else moment.date() - timedelta(days=1)
    label: Literal["Today", "Yesterday"] = "Today" if is_today else "Yesterday"

    facts = await day_facts(user_id, session, day, is_today=is_today)
    key = _key(facts)
    stored = await session.scalar(
        select(DailySummary).where(DailySummary.user_id == user_id, DailySummary.day == day)
    )
    if stored is not None and stored.facts_key == key:
        cached: Source = "model" if stored.source == "model" else "template"
        return DaySummary(day=day, label=label, text=stored.text, source=cached)

    text = template(facts)
    source: Source = "template"
    worded: str | None = None
    # A quiet day needs one plain sentence, which the template says best (the model, given
    # nothing to describe, wrote "you spent no day-to-day spending").
    if facts["day_to_day_payments"]:
        try:
            worded = (await model.summarize_day(_for_wording(facts))).value
        except Exception:  # noqa: BLE001 - the template is a fine answer; never an error
            worded = None
    if worded:
        plain, _ = to_plain_text(worded)
        plain = readable_dates(plain, day)
        if not ungrounded_amounts(plain, known_amounts([facts])):
            text, source = plain, "model"

    if stored is None:
        stored = DailySummary(
            user_id=user_id, day=day, text=text, source=source, facts=facts, facts_key=key
        )
        session.add(stored)
    else:
        stored.text, stored.source, stored.facts, stored.facts_key = text, source, facts, key
    await session.commit()
    return DaySummary(day=day, label=label, text=text, source=source)
