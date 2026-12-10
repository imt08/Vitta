"""Investments and net worth: what the person owns and owes, and how it has moved.

Holdings come from the processed statements (CAS, broker, EPF passbook, bank). Each has its
latest value, its cost where the source gives one, its last twelve month-end values and any
goal it is meant for. The asset mix groups them into plain buckets. Net worth now and month by
month comes from the financial profile, so it matches Home, Analysis and the chat. When
investments are only something the person told Vitta, the total is shown as theirs, with no
made-up breakdown; when they're unknown, they stay unknown.
"""

import statistics
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Goal, Holding, HoldingValue, Transaction
from app.domain.clock import IST
from app.metrics.profile import EQUITY_CLASSES, MonthPoint, financial_profile
from app.tools.savings import SAVINGS_CATEGORIES

RECENT_MONTHS = 3

# Asset classes in buckets a person recognises. Equity matches the profile's equity share.
BUCKETS: dict[str, str] = {
    "equity_mutual_fund": "Equity",
    "stock": "Equity",
    "etf": "Equity",
    "hybrid_mutual_fund": "Hybrid funds",
    "debt_mutual_fund": "Debt and deposits",
    "fixed_deposit": "Debt and deposits",
    "recurring_deposit": "Debt and deposits",
    "epf": "Retirement (EPF, PPF, NPS)",
    "ppf": "Retirement (EPF, PPF, NPS)",
    "nps": "Retirement (EPF, PPF, NPS)",
    "gold": "Gold",
    "other": "Other",
}
BUCKET_ORDER = (
    "Equity",
    "Hybrid funds",
    "Debt and deposits",
    "Retirement (EPF, PPF, NPS)",
    "Gold",
    "Other",
)
CLASS_LABELS: dict[str, str] = {
    "equity_mutual_fund": "Equity mutual fund",
    "debt_mutual_fund": "Debt mutual fund",
    "hybrid_mutual_fund": "Hybrid mutual fund",
    "stock": "Shares",
    "etf": "ETF",
    "fixed_deposit": "Fixed deposit",
    "recurring_deposit": "Recurring deposit",
    "epf": "EPF",
    "ppf": "PPF",
    "nps": "NPS",
    "gold": "Gold",
    "other": "Other",
}
SOURCE_LABELS: dict[str, str] = {
    "cas_cams": "CAS (CAMS)",
    "cas_nsdl": "CAS (NSDL)",
    "broker_statement": "Broker statement",
    "epf_passbook": "EPF passbook",
    "bank_statement": "Bank statement",
    "user_stated": "You told Vitta",
}


class HoldingView(BaseModel):
    id: uuid.UUID
    name: str
    asset_class: str
    class_label: str
    bucket: str
    value_paise: int
    invested_paise: int | None
    gain_paise: int | None
    gain_pct: float | None
    as_of: date
    source: str
    goal: str | None
    history: list[int | None]  # month-end values, aligned with `months`


class BucketView(BaseModel):
    bucket: str
    value_paise: int
    share: float


class FlowView(BaseModel):
    name: str
    category: str  # investment_sip, investment_other, savings_transfer
    monthly_paise: int  # median of the recent months it ran in
    months_seen: int


class GoalLink(BaseModel):
    goal_id: uuid.UUID
    description: str
    holdings: list[str]
    holdings_value_paise: int


class NetWorthPart(BaseModel):
    key: str  # bank, investments, cards, loans
    label: str
    value_paise: int | None  # owed parts are negative; None when unknown
    basis: str


class Wealth(BaseModel):
    as_of: date
    months: list[date]
    investments_status: str  # the coverage layer: present, partial, told, missing
    investments_unlock: str | None
    told_estimate_paise: int | None  # when the only figure is what the person said
    holdings: list[HoldingView]
    total_value_paise: int | None
    total_invested_paise: int | None  # only over holdings whose cost is known
    total_gain_paise: int | None
    cost_known_for_all: bool
    mix: list[BucketView]
    equity_share: float | None
    flows: list[FlowView]
    monthly_investing_paise: int | None
    goal_links: list[GoalLink]
    net_worth_paise: int | None
    net_worth_basis: str
    net_worth_parts: list[NetWorthPart]
    net_worth_missing: list[str]
    history: list[MonthPoint]


def _utc(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=IST).astimezone(UTC)


def _ist_month(moment: datetime) -> date:
    aware = moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
    return aware.astimezone(IST).date().replace(day=1)


def _month_end(month: date) -> date:
    return (month.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


async def build_wealth(user_id: uuid.UUID, session: AsyncSession, *, as_of: date) -> Wealth:
    today = as_of
    profile = await financial_profile(user_id, session, as_of=today)
    history = profile.history
    months = [point.month for point in history]
    layer = next(item for item in profile.coverage.layers if item.key == "investments")

    # ---- holdings and their month-end values
    holdings = list(
        await session.scalars(
            select(Holding).where(Holding.user_id == user_id).order_by(Holding.name)
        )
    )
    values: dict[uuid.UUID, list[HoldingValue]] = defaultdict(list)
    if holdings:
        for row in await session.scalars(
            select(HoldingValue)
            .where(HoldingValue.holding_id.in_([h.id for h in holdings]))
            .order_by(HoldingValue.as_of)
        ):
            values[row.holding_id].append(row)
    goals = {
        g.id: g.description
        for g in await session.scalars(select(Goal).where(Goal.user_id == user_id))
    }

    views: list[HoldingView] = []
    for holding in holdings:
        rows = [v for v in values[holding.id] if v.as_of <= today]
        if not rows:
            continue
        latest = rows[-1]
        series: list[int | None] = []
        for month in months:
            end = min(_month_end(month), today)
            known = [v for v in rows if v.as_of <= end]
            series.append(known[-1].value_paise if known else None)
        gain = latest.value_paise - latest.invested_paise if latest.invested_paise else None
        views.append(
            HoldingView(
                id=holding.id,
                name=holding.name,
                asset_class=holding.asset_class,
                class_label=CLASS_LABELS.get(holding.asset_class, holding.asset_class),
                bucket=BUCKETS.get(holding.asset_class, "Other"),
                value_paise=latest.value_paise,
                invested_paise=latest.invested_paise,
                gain_paise=gain,
                gain_pct=round(gain / latest.invested_paise, 4)
                if gain is not None and latest.invested_paise
                else None,
                as_of=latest.as_of,
                source=SOURCE_LABELS.get(holding.source, holding.source),
                goal=goals.get(holding.goal_id) if holding.goal_id else None,
                history=series,
            )
        )
    views.sort(key=lambda h: h.value_paise, reverse=True)

    total = sum(h.value_paise for h in views) if views else None
    with_cost = [h for h in views if h.invested_paise is not None]
    invested = sum(h.invested_paise or 0 for h in with_cost) if with_cost else None
    gain = sum(h.gain_paise or 0 for h in with_cost) if with_cost else None

    by_bucket: dict[str, int] = defaultdict(int)
    for h in views:
        by_bucket[h.bucket] += h.value_paise
    mix = [
        BucketView(bucket=b, value_paise=by_bucket[b], share=round(by_bucket[b] / total, 4))
        for b in BUCKET_ORDER
        if total and by_bucket.get(b)
    ]
    equity = sum(h.value_paise for h in views if h.asset_class in EQUITY_CLASSES)

    # ---- what goes in each month: recurring SIPs and transfers into savings
    recent_start = _add_months(today.replace(day=1), -RECENT_MONTHS)
    flows_by_name: dict[str, list[Transaction]] = defaultdict(list)
    for tx in await session.scalars(
        select(Transaction).where(
            Transaction.user_id == user_id,
            Transaction.amount_paise < 0,
            Transaction.category.in_(SAVINGS_CATEGORIES),
            Transaction.occurred_at >= _utc(recent_start),
            Transaction.occurred_at < _utc(today + timedelta(days=1)),
        )
    ):
        flows_by_name[tx.merchant or tx.description_clean or tx.description_raw].append(tx)
    flows = sorted(
        (
            FlowView(
                name=rows[-1].description_clean or name,
                category=rows[-1].category or "savings_transfer",
                monthly_paise=round(statistics.median(-r.amount_paise for r in rows)),
                months_seen=len({_ist_month(r.occurred_at) for r in rows}),
            )
            for name, rows in flows_by_name.items()
            if any(r.is_recurring for r in rows)
        ),
        key=lambda f: f.monthly_paise,
        reverse=True,
    )

    # ---- goals backed by a holding
    view_by_id = {view.id: view for view in views}
    links: dict[uuid.UUID, list[HoldingView]] = defaultdict(list)
    for holding in holdings:
        if holding.goal_id and holding.id in view_by_id:
            links[holding.goal_id].append(view_by_id[holding.id])
    goal_links = [
        GoalLink(
            goal_id=goal_id,
            description=goals[goal_id],
            holdings=[v.name for v in linked],
            holdings_value_paise=sum(v.value_paise for v in linked),
        )
        for goal_id, linked in links.items()
        if goal_id in goals
    ]

    # ---- net worth now, by part, as the profile sees it
    def metric(key: str) -> tuple[int | None, str]:
        m = profile.get(key)
        return (round(m.value) if m.value is not None else None), m.basis.value

    bank, bank_basis = metric("liquid_savings")
    inv_value, inv_basis = metric("investments_value")
    cards, cards_basis = metric("card_outstanding")
    loans, loans_basis = metric("loans_outstanding")
    net, net_basis = metric("net_worth")
    monthly_investing, _ = metric("monthly_investing")
    parts = [
        NetWorthPart(key="bank", label="Bank accounts", value_paise=bank, basis=bank_basis),
        NetWorthPart(
            key="investments", label="Investments", value_paise=inv_value, basis=inv_basis
        ),
        NetWorthPart(
            key="cards",
            label="Credit cards",
            value_paise=-cards if cards is not None else None,
            basis=cards_basis,
        ),
        NetWorthPart(
            key="loans",
            label="Loans",
            value_paise=-loans if loans is not None else None,
            basis=loans_basis,
        ),
    ]

    return Wealth(
        as_of=today,
        months=months,
        investments_status=layer.status,
        investments_unlock=layer.unlock,
        told_estimate_paise=inv_value if inv_basis == "user_stated" else None,
        holdings=views,
        total_value_paise=total,
        total_invested_paise=invested,
        total_gain_paise=gain,
        cost_known_for_all=bool(views) and len(with_cost) == len(views),
        mix=mix,
        equity_share=round(equity / total, 4) if total else None,
        flows=flows,
        monthly_investing_paise=monthly_investing,
        goal_links=goal_links,
        net_worth_paise=net,
        net_worth_basis=net_basis,
        net_worth_parts=parts,
        net_worth_missing=profile.get("net_worth").missing,
        history=history,
    )
