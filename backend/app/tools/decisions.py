"""Money decisions weighed in code: "prepay the loan or invest?", and the investments view.

The model words the answer; the arithmetic is here. Prepaying is costed on the loan's own
amortisation (same EMI, shorter loan), so interest saved and months saved are exact for the
data. Investing is shown at stated assumptions, never as a promise, and only by category (a
deposit, an equity index fund), never a product. Steps that come first on the priority ladder
(card debt, the emergency fund) are checked before either.
"""

import math
import uuid
from datetime import date
from typing import Literal

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Loan
from app.domain.clock import today_ist
from app.domain.loans import outstanding
from app.metrics.coverage import coverage
from app.services.protection import Protection, build_protection
from app.services.wealth import build_wealth
from app.tools.priorities import savings_priorities
from app.tools.savings import monthly_target
from app.tools.schemas import EmptyInput, ToolModel

# Assumptions, stated in every answer. Long-run, pre-tax, and not promises.
DEPOSIT_RETURN = 0.07  # a bank or post office deposit
EQUITY_RETURN_LOW, EQUITY_RETURN_HIGH = 0.08, 0.12  # broad equity, over five years or more
EQUITY_MIN_MONTHS = 60  # below five years, equity can easily be down when the money is needed
PREPAY_CLEAR_RATE = 0.10  # a loan at 10% or more: prepaying usually wins
INVEST_CLEAR_RATE = 0.075  # below this, investing can win over a long horizon


class PrepayOrInvestInput(ToolModel):
    amount_rupees: int | None = Field(
        default=None,
        ge=1_000,
        le=100_000_000,
        description="The lump sum the user is weighing, in rupees. Leave empty when they "
        "don't give one; a month of their savings target is used to illustrate.",
    )
    loan: str | None = Field(
        default=None,
        description="Which loan, in the user's words (e.g. 'personal loan', 'car loan'). Leave "
        "empty to use the loan with the highest interest rate.",
    )


class PrepayEffect(ToolModel):
    interest_saved_paise: int
    months_saved: int
    months_left_after: int
    # What prepaying is worth by the loan's original end: the money itself (paid off instead of
    # owed) plus the interest not paid. Compare this, not interest saved, with the invest side.
    worth_at_horizon_paise: int


class InvestEffect(ToolModel):
    horizon_months: int  # the loan's remaining term, so both options cover the same time
    deposit_value_paise: int  # the amount grown at DEPOSIT_RETURN
    equity_low_paise: int | None  # None when the horizon is too short for equity
    equity_high_paise: int | None


class PrepayOrInvest(ToolModel):
    """Prepay a loan or invest the money, computed from the data.

    verdict: prepay, invest, either (close call), no_interest (a 0% loan: nothing to save by
    prepaying), card_first or emergency_first (an earlier step on the priority ladder comes
    first), no_loan, or unknown (loans not shared). bottom_line is the answer in one
    sentence, computed here: lead with it and don't contradict it.
    """

    verdict: Literal[
        "prepay",
        "invest",
        "either",
        "no_interest",
        "card_first",
        "emergency_first",
        "no_loan",
        "unknown",
    ]
    bottom_line: str
    reasons: list[str]
    # Set when an earlier step blocks both options: what's in the way, in paise.
    card_balance_carried_paise: int | None = None
    emergency_gap_paise: int | None = None
    loan_name: str | None = None
    loan_rate_pct: float | None = None
    outstanding_paise: int | None = None
    emi_paise: int | None = None
    months_left: int | None = None
    amount_paise: int | None = None
    amount_source: Literal["asked", "a_month_of_savings_target", "whole_loan"] | None = None
    prepay: PrepayEffect | None = None
    invest: InvestEffect | None = None
    other_loans: list[str] = []
    assumptions: list[str]


ASSUMPTIONS = [
    f"Deposits at about {DEPOSIT_RETURN:.0%} a year before tax; deposit interest is taxed.",
    f"Broad equity at about {EQUITY_RETURN_LOW:.0%}-{EQUITY_RETURN_HIGH:.0%} a year over five "
    "years or more, with real ups and downs; not suitable for money needed sooner.",
    "Prepaying keeps the EMI the same and ends the loan sooner. Interest saved is certain and "
    "isn't taxed.",
]


def _months_to_clear(balance: int, rate: float, payment: int) -> int:
    if balance <= 0:
        return 0
    if rate == 0:
        return math.ceil(balance / payment)
    r = rate / 12
    if payment <= balance * r:
        return 10_000  # the EMI doesn't cover the interest; never clears
    return math.ceil(-math.log(1 - balance * r / payment) / math.log(1 + r))


def _interest_paid(balance: int, rate: float, payment: int) -> int:
    """Interest over the rest of the loan, paying `payment` a month until it's cleared."""
    months = _months_to_clear(balance, rate, payment)
    total = 0.0
    r = rate / 12
    remaining = float(balance)
    for _ in range(min(months, 600)):
        interest = remaining * r
        total += interest
        remaining = max(0.0, remaining + interest - payment)
    return round(total)


def _grow(amount: int, rate: float, months: int) -> int:
    return round(amount * (1 + rate / 12) ** months)


async def prepay_or_invest(
    user_id: uuid.UUID,
    request: PrepayOrInvestInput,
    session: AsyncSession,
    *,
    as_of: date | None = None,
) -> PrepayOrInvest:
    today = as_of or today_ist()
    loans = list(await session.scalars(select(Loan).where(Loan.user_id == user_id)))
    priorities = await savings_priorities(user_id, None, session, as_of=today)
    steps = {step.key: step for step in priorities.steps}

    if not loans:
        # "none": a full bank history with no EMIs. "missing": loans just haven't been shared.
        layers = {layer.key: layer for layer in (await coverage(user_id, session, today)).layers}
        known_none = layers["loans"].status == "none"
        return PrepayOrInvest(
            verdict="no_loan" if known_none else "unknown",
            bottom_line="There's no loan to prepay, so the question is only where to invest."
            if known_none
            else "Add your loan details and Vitta can weigh prepaying against investing.",
            reasons=[
                "There's no loan in your data, so there's nothing to prepay."
                if known_none
                else "Vitta can't see any loan details yet, so it can't weigh prepaying."
            ],
            assumptions=ASSUMPTIONS,
        )

    def rate(loan: Loan) -> float:
        return (loan.interest_rate_bps or 0) / 10_000

    chosen = None
    if request.loan:
        words = request.loan.lower().split()
        chosen = next(
            (
                loan
                for loan in loans
                if any(w in f"{loan.lender} {loan.kind}".lower().replace("_", " ") for w in words)
            ),
            None,
        )
    loan = chosen or max(loans, key=rate)
    annual = rate(loan)
    paid = (
        (today.year - loan.start_date.year) * 12 + today.month - loan.start_date.month
        if loan.start_date
        else 0
    )
    balance = (
        outstanding(loan.principal_paise, annual, loan.tenure_months, max(0, paid))
        if loan.tenure_months and loan.interest_rate_bps is not None
        else loan.outstanding_paise or 0
    )
    payment = loan.emi_paise or 0
    months_left = _months_to_clear(balance, annual, payment) if payment else None

    target, _ = await monthly_target(user_id, session, today)
    if request.amount_rupees:
        amount, source = request.amount_rupees * 100, "asked"
    else:
        amount, source = target, "a_month_of_savings_target"
    if amount >= balance:
        amount, source = balance, "whole_loan"

    base = {
        "loan_name": loan.lender,
        "loan_rate_pct": round(annual * 100, 2),
        "outstanding_paise": balance,
        "emi_paise": payment or None,
        "months_left": months_left,
        "amount_paise": amount,
        "amount_source": source,
        "other_loans": [other.lender for other in loans if other.id != loan.id],
        "assumptions": ASSUMPTIONS,
    }

    prepay = invest = None
    if payment and months_left is not None and balance > 0:
        after = _months_to_clear(balance - amount, annual, payment)
        saved = _interest_paid(balance, annual, payment) - _interest_paid(
            balance - amount, annual, payment
        )
        prepay = PrepayEffect(
            interest_saved_paise=saved,
            months_saved=max(0, months_left - after),
            months_left_after=after,
            worth_at_horizon_paise=amount + saved,
        )
        long_enough = months_left >= EQUITY_MIN_MONTHS
        invest = InvestEffect(
            horizon_months=months_left,
            deposit_value_paise=_grow(amount, DEPOSIT_RETURN, months_left),
            equity_low_paise=_grow(amount, EQUITY_RETURN_LOW, months_left) if long_enough else None,
            equity_high_paise=_grow(amount, EQUITY_RETURN_HIGH, months_left)
            if long_enough
            else None,
        )
    base |= {"prepay": prepay, "invest": invest}

    # Earlier steps on the ladder come first, whatever the loan.
    card = steps.get("high_interest_debt")
    if card is not None and card.status == "now":
        return PrepayOrInvest(
            verdict="card_first",
            bottom_line="Neither yet: put the money towards the credit card balance first. "
            "It costs far more than the loan, and more than investing is likely to earn.",
            reasons=[
                card.summary,
                "Card interest runs around 36-42% a year, far above this loan's "
                f"{annual:.1%} or any likely return.",
            ],
            card_balance_carried_paise=priorities.card_balance_carried_paise,
            **base,
        )
    emergency = steps.get("emergency_fund")
    starter = steps.get("starter_buffer")
    blocking = next((s for s in (starter, emergency) if s is not None and s.status == "now"), None)
    if blocking is not None:
        return PrepayOrInvest(
            verdict="emergency_first",
            bottom_line="Neither yet: keep the money as savings until the emergency fund covers "
            f"{priorities.emergency_target_months} months of essentials. Money put into the "
            "loan can't be drawn back in an emergency.",
            reasons=[blocking.summary],
            emergency_gap_paise=priorities.emergency_gap_paise,
            **base,
        )

    if annual == 0:
        return PrepayOrInvest(
            verdict="no_interest",
            bottom_line=f"Don't prepay: {loan.lender} charges no interest, so prepaying saves "
            "nothing. Keep paying the EMI and save or invest the money instead.",
            reasons=["The EMIs cost the same whether you prepay or not."],
            **base,
        )
    if annual >= PREPAY_CLEAR_RATE:
        verdict: Literal["prepay", "invest", "either"] = "prepay"
        bottom = (
            f"Prepay: it earns a certain {annual:.1%} a year in interest not paid, more than "
            "investing is likely to, without the risk."
        )
        reasons = [
            f"A deposit earns about {DEPOSIT_RETURN:.0%} before tax; broad equity is "
            "uncertain, and likely below the loan's rate after tax.",
        ]
    elif annual < INVEST_CLEAR_RATE and (months_left or 0) >= EQUITY_MIN_MONTHS:
        verdict = "invest"
        bottom = (
            f"Investing is likely the better use: the loan is cheap at {annual:.1%}, and over "
            f"{(months_left or 0) // 12} years broad equity has room to beat it, though not "
            "for certain. Keep paying the EMI as usual."
        )
        reasons = ["Home loans can also lower tax on interest paid, which narrows the gap."]
    else:
        verdict = "either"
        bottom = (
            f"It's a close call at {annual:.1%}: prepaying is certain, investing might do a "
            "little better but might not. Either is reasonable."
        )
        reasons = [
            "Prepaying suits someone who wants the loan gone; investing suits someone "
            "comfortable with ups and downs.",
        ]
    return PrepayOrInvest(verdict=verdict, bottom_line=bottom, reasons=reasons, **base)


# ---- investments, for the chat


class HoldingBrief(ToolModel):
    name: str
    kind: str
    value_paise: int
    invested_paise: int | None
    gain_pct: float | None  # in percent, e.g. 7.9
    goal: str | None


class InvestmentsBrief(ToolModel):
    """What the user holds, from their statements, with the mix and monthly flows.

    status: present (holdings statements), partial, told (only a total the user gave), or
    missing (unknown: never zero).
    """

    status: str
    total_value_paise: int | None
    told_estimate_paise: int | None
    total_invested_paise: int | None
    total_gain_paise: int | None
    equity_share_pct: int | None
    mix_pct: dict[str, int]  # bucket -> percent of the total
    holdings: list[HoldingBrief]
    monthly_flows: dict[str, int]  # recurring SIPs and savings transfers, paise a month
    linked_goals: dict[str, str]  # holding -> the goal it's for
    how_to_complete: str | None


async def investments_brief(
    user_id: uuid.UUID, _input: EmptyInput, session: AsyncSession, *, as_of: date | None = None
) -> InvestmentsBrief:
    wealth = await build_wealth(user_id, session, as_of=as_of or today_ist())
    return InvestmentsBrief(
        status=wealth.investments_status,
        total_value_paise=wealth.total_value_paise,
        told_estimate_paise=wealth.told_estimate_paise,
        total_invested_paise=wealth.total_invested_paise,
        total_gain_paise=wealth.total_gain_paise,
        equity_share_pct=round(wealth.equity_share * 100)
        if wealth.equity_share is not None
        else None,
        mix_pct={b.bucket: round(b.share * 100) for b in wealth.mix},
        holdings=[
            HoldingBrief(
                name=h.name,
                kind=h.class_label,
                value_paise=h.value_paise,
                invested_paise=h.invested_paise,
                gain_pct=round(h.gain_pct * 100, 1) if h.gain_pct is not None else None,
                goal=h.goal,
            )
            for h in wealth.holdings
        ],
        monthly_flows={f.name: f.monthly_paise for f in wealth.flows},
        linked_goals={h.name: h.goal for h in wealth.holdings if h.goal},
        how_to_complete=wealth.investments_unlock
        if wealth.investments_status != "present"
        else None,
    )


# ---- protection, for the chat


async def protection_view(
    user_id: uuid.UUID, _input: EmptyInput, session: AsyncSession, *, as_of: date | None = None
) -> Protection:
    """Life cover against need, health cover per person, each policy's cost per lakh of
    cover, gaps (most important first), renewals and nominees. Unknown stays unknown."""
    return await build_protection(user_id, session, as_of=as_of or today_ist())
