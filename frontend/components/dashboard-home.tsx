"use client";

import Link from "next/link";
import { ReactNode, useEffect, useState } from "react";

import { useAsk } from "@/components/app-shell";
import { Meter, PaceChart, WeekBars } from "@/components/charts";
import { Dashboard, DaySummary, getDashboard, getSummary } from "@/lib/api";
import { dayLabel, daysBetween, dueLabel, greeting, rupees } from "@/lib/format";

// Home: the analytical dashboard. Every figure comes from GET /v1/dashboard, computed in
// code, so it matches what Vitta says in chat. Each widget asks Vitta about itself, and a
// widget whose data layer is missing says what's missing and what would fill it in.

type Loaded = { data: Dashboard } | { error: string } | null;
type Tone = "good" | "warning" | "critical" | "neutral";

function StatusIcon({ tone }: { tone: Tone }) {
  const path = {
    good: <path d="M4.5 8.5 7 11l4.5-5.5" />,
    warning: <path d="M8 4.5v4.2M8 11.3v.2" />,
    critical: <path d="M5.5 5.5l5 5M10.5 5.5l-5 5" />,
    neutral: <path d="M6.2 6.2a1.9 1.9 0 1 1 2.6 1.8c-.5.2-.8.6-.8 1.1v.4M8 11.6v.1" />,
  }[tone];
  return (
    <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" className={`status-icon ${tone}`}>
      <circle cx="8" cy="8" r="7.25" />
      <g>{path}</g>
    </svg>
  );
}

function Status({ tone, label }: { tone: Tone; label: string }) {
  return (
    <span className={`status-chip ${tone}`}>
      <StatusIcon tone={tone} />
      {label}
    </span>
  );
}

function Widget({
  title,
  ask,
  className = "",
  aside,
  children,
}: {
  title: string;
  ask?: string;
  className?: string;
  aside?: ReactNode;
  children: ReactNode;
}) {
  const askVitta = useAsk();
  return (
    <section className={`widget ${className}`}>
      <header className="widget-head">
        <h2>{title}</h2>
        {aside}
      </header>
      <div className="widget-body">{children}</div>
      {ask ? (
        <button type="button" className="widget-ask" onClick={() => askVitta(ask)}>
          {ask} <span aria-hidden="true">→</span>
        </button>
      ) : null}
    </section>
  );
}

// What a missing layer would unlock, straight from the coverage map.
function Missing({ data, layer, fallback }: { data: Dashboard; layer: string; fallback: string }) {
  const item = data.coverage.find((c) => c.key === layer);
  return (
    <div className="widget-empty">
      <p>{fallback}</p>
      {item?.unlock ? <span>{item.unlock}.</span> : null}
    </div>
  );
}

function layerMissing(data: Dashboard, layer: string): boolean {
  return data.coverage.find((c) => c.key === layer)?.status === "missing";
}

function basisTag(basis: string, partly = false): string | null {
  if (basis === "user_stated") return partly ? "Partly what you told Vitta" : "You told Vitta";
  if (basis === "estimated") return "Estimate";
  return null;
}

// ---- widgets

function SafeToSpend({ data }: { data: Dashboard }) {
  const { glance } = data;
  const safe = glance.safe_to_spend;
  if (layerMissing(data, "bank")) {
    return (
      <Widget title="Safe to spend today" className="w-third hero-widget">
        <Missing data={data} layer="bank" fallback="Vitta can't see your bank account yet." />
      </Widget>
    );
  }
  if (safe.status === "no_income_yet") {
    return (
      <Widget title="Safe to spend today" ask={glance.asks.safe_to_spend} className="w-third hero-widget">
        <p className="hero-number muted">—</p>
        <p className="widget-note">{safe.note}</p>
      </Widget>
    );
  }
  const status: Record<string, [Tone, string]> = {
    ok: ["good", "On track"],
    tight: ["warning", "Tight"],
    over: ["critical", "Over for now"],
  };
  const [tone, label] = status[safe.status];
  return (
    <Widget
      title="Safe to spend today"
      ask={glance.asks.safe_to_spend}
      className="w-third hero-widget"
      aside={<Status tone={tone} label={label} />}
    >
      <p className="hero-number">{rupees(safe.today_paise)}</p>
      <dl className="hero-facts">
        <div>
          <dt>Rest of this week</dt>
          <dd>{rupees(safe.rest_of_week_paise)}</dd>
        </div>
        <div>
          <dt>Rest of the month</dt>
          <dd>{rupees(safe.rest_of_month_paise)}</dd>
        </div>
        <div>
          {/* Everyday spending, as in the week chart; bills and EMIs are already set aside. */}
          <dt>Spent today</dt>
          <dd>{rupees(data.week.find((point) => point.day === data.as_of)?.spent_paise ?? 0)}</dd>
        </div>
      </dl>
      <p className="widget-note">{safe.note}</p>
    </Widget>
  );
}

function ThisWeek({ data }: { data: Dashboard }) {
  if (layerMissing(data, "bank")) return null;
  const over = data.week_allowance_paise > 0 && data.week_spent_paise > data.week_allowance_paise;
  return (
    <Widget
      title="This week"
      ask="How is my spending going this week?"
      className="w-third"
      aside={
        data.week_allowance_paise > 0 ? (
          <span className="widget-stat">
            <strong>{rupees(data.week_spent_paise)}</strong> of {rupees(data.week_allowance_paise)}
          </span>
        ) : null
      }
    >
      <WeekBars days={data.week} today={data.as_of} allowancePaise={data.glance.safe_to_spend.daily_pace_paise} />
      {over ? <p className="widget-note">Over the week&apos;s allowance so far.</p> : null}
    </Widget>
  );
}

function NextStep({ data }: { data: Dashboard }) {
  const { glance } = data;
  return (
    <div className="w-third stack">
      {glance.next_step ? (
        <Widget title="Your next step" ask={glance.asks.next_step} className="next-widget">
          <p className="widget-title">
            {glance.next_step.status === "check" ? "Worth checking: " : ""}
            {glance.next_step.title}
          </p>
          <p className="widget-note">{glance.next_step.summary}</p>
        </Widget>
      ) : null}
      {glance.insight ? (
        <Widget title="Worth a look" ask={glance.asks.insight}>
          <p className="widget-title">{glance.insight.title}</p>
          <p className="widget-note">{glance.insight.detail}</p>
        </Widget>
      ) : null}
    </div>
  );
}

function MonthPace({ data }: { data: Dashboard }) {
  if (layerMissing(data, "bank")) return null;
  const daysLeft = data.glance.budget.days_left_in_month;
  return (
    <Widget
      title={`${data.glance.month.label} against your budget`}
      ask="Am I spending faster than my budget this month?"
      className="w-wide"
      aside={
        <span className="widget-stat">
          <strong>{rupees(data.month_spent_paise)}</strong> of {rupees(data.month_budget_paise)} ·{" "}
          {daysLeft} {daysLeft === 1 ? "day" : "days"} left
        </span>
      }
    >
      {data.month_budget_paise > 0 ? (
        <PaceChart points={data.pace} budgetPaise={data.month_budget_paise} />
      ) : (
        <div className="widget-empty">
          <p>No budget yet.</p>
        </div>
      )}
    </Widget>
  );
}

function BudgetLines({ data }: { data: Dashboard }) {
  if (layerMissing(data, "bank")) return null;
  const { budget } = data.glance;
  const proposed = budget.status === "proposed";
  const elapsed = Number(data.as_of.slice(8, 10)) / data.pace.length;
  return (
    <Widget
      title={proposed ? "Suggested budget" : "Budget by category"}
      ask={data.glance.asks.budget}
      className="w-narrow"
    >
      {proposed ? (
        <p className="widget-note">
          Built from what you usually spend. Fixed costs and savings aren&apos;t in it.
        </p>
      ) : null}
      <ul className="meter-list">
        {budget.lines.map((line) => (
          <li key={line.envelope}>
            <span className="meter-head">
              <span>
                {line.label}
                {/* A suggestion isn't something the person agreed to, so it isn't judged. */}
                {!proposed && line.status === "watch" ? <Status tone="warning" label="Watch" /> : null}
                {!proposed && line.status === "over" ? <Status tone="critical" label="Over" /> : null}
              </span>
              <span className="meter-value">
                {rupees(line.spent_this_month_paise)}
                <small> / {rupees(line.budget_paise)}</small>
              </span>
            </span>
            <Meter value={line.spent_this_month_paise} total={line.budget_paise} marker={elapsed} />
          </li>
        ))}
      </ul>
      <p className="chart-foot">
        <i className="key-marker" aria-hidden="true" /> where an even pace would be by today
      </p>
    </Widget>
  );
}

function MoneyTile({
  label,
  value,
  basis = "data",
  partly = false,
  sub,
  empty,
}: {
  label: string;
  value: number | null;
  basis?: string;
  partly?: boolean;
  sub?: ReactNode;
  empty: ReactNode;
}) {
  const tag = basisTag(basis, partly);
  return (
    <div className="money-tile">
      <span className="tile-label">{label}</span>
      {value === null ? (
        empty
      ) : (
        <>
          <span className="tile-value">{rupees(value)}</span>
          {tag ? <span className="basis-tag">{tag}</span> : null}
          {sub ? <span className="tile-sub">{sub}</span> : null}
        </>
      )}
    </div>
  );
}

function unlockFor(data: Dashboard, layer: string): ReactNode {
  const item = data.coverage.find((c) => c.key === layer);
  return (
    <span className="tile-empty">
      Not known yet
      {item?.unlock ? <small>{item.unlock}.</small> : null}
    </span>
  );
}

function MoneyRow({ data }: { data: Dashboard }) {
  const { money } = data;
  return (
    <Widget title="Your money" ask="What is my net worth made of?" className="w-full">
      <div className="money-tiles">
        <MoneyTile label="In the bank" value={money.savings_paise} empty={unlockFor(data, "bank")} />
        <MoneyTile
          label="Card balance"
          value={money.card_owed_paise}
          sub={
            money.card_available_paise !== null
              ? `${rupees(money.card_available_paise)} available`
              : null
          }
          empty={unlockFor(data, "cards")}
        />
        <MoneyTile
          label="Investments"
          value={money.investments_paise}
          basis={money.investments_basis}
          empty={unlockFor(data, "investments")}
        />
        <MoneyTile
          label="Net worth"
          value={money.net_worth_paise}
          basis={money.net_worth_basis}
          partly
          sub={
            money.net_worth_missing.length > 0
              ? `Leaves out ${money.net_worth_missing.join(", ")}`
              : `Counts ${money.net_worth_covers.join(", ")}`
          }
          empty={<span className="tile-empty">Not known yet</span>}
        />
      </div>
    </Widget>
  );
}

function ComingUp({ data }: { data: Dashboard }) {
  const planned = data.big_expenses.filter((item) => item.kind === "planned");
  return (
    <Widget title="Coming up this month" ask="What do I still have to pay this month?" className="w-third">
      {planned.length === 0 ? (
        <div className="widget-empty">
          <p>Nothing else due this month.</p>
        </div>
      ) : (
        <ul className="item-list">
          {planned.map((item) => {
            const days = daysBetween(data.as_of, item.day);
            return (
              <li key={`${item.name}-${item.day}`} className={days < 0 ? "overdue" : ""}>
                <span className="item-name">
                  {item.name}
                  <small>
                    {dayLabel(item.day)} · {dueLabel(days)}
                  </small>
                </span>
                <span className="item-amount">{rupees(item.amount_paise)}</span>
              </li>
            );
          })}
        </ul>
      )}
    </Widget>
  );
}

function BigExpenses({ data }: { data: Dashboard }) {
  const made = data.big_expenses.filter((item) => item.kind === "made");
  const largest = Math.max(1, ...made.map((item) => item.amount_paise));
  return (
    <Widget title="Biggest spends this month" ask="What were my biggest expenses this month?" className="w-third">
      {layerMissing(data, "bank") ? (
        <Missing data={data} layer="bank" fallback="No transactions yet." />
      ) : made.length === 0 ? (
        <div className="widget-empty">
          <p>No spending yet this month.</p>
        </div>
      ) : (
        <ul className="rank-list">
          {made.map((item) => (
            <li key={`${item.name}-${item.day}-${item.amount_paise}`}>
              <span className="item-name">
                {item.name}
                <small>
                  {item.category} · {dayLabel(item.day)}
                </small>
              </span>
              <span className="item-amount">{rupees(item.amount_paise)}</span>
              <span className="rank-track" aria-hidden="true">
                <span style={{ width: `${(item.amount_paise / largest) * 100}%` }} />
              </span>
            </li>
          ))}
        </ul>
      )}
    </Widget>
  );
}

const timeFormat = new Intl.DateTimeFormat("en-IN", {
  day: "numeric",
  month: "short",
  hour: "numeric",
  minute: "2-digit",
  timeZone: "Asia/Kolkata",
});

function Recent({ data }: { data: Dashboard }) {
  return (
    <Widget
      title="Recent transactions"
      className="w-third"
      aside={
        <Link href="/transactions" className="widget-link">
          See all
        </Link>
      }
    >
      {data.recent.length === 0 ? (
        <Missing data={data} layer="bank" fallback="No transactions yet." />
      ) : (
        <ul className="item-list">
          {data.recent.map((item) => (
            <li key={item.transaction_id}>
              <span className="item-name">
                {item.name}
                <small>
                  {item.category} · {timeFormat.format(new Date(item.occurred_at))}
                </small>
              </span>
              <span className={`item-amount ${item.amount_paise > 0 ? "money-in" : ""}`}>
                {item.amount_paise > 0 ? `+${rupees(item.amount_paise)}` : rupees(-item.amount_paise)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Widget>
  );
}

const TARGET_SOURCE: Record<string, string> = {
  user: "the one you set",
  suggested: "a suggested 20% of usual income",
};

const monthYear = new Intl.DateTimeFormat("en-IN", { month: "short", year: "numeric" });

function SavingsGoals({ data }: { data: Dashboard }) {
  const { savings, glance } = data;
  const elapsed = Number(data.as_of.slice(8, 10)) / data.pace.length;
  return (
    <Widget title="Savings and goals" ask={glance.asks.goals} className="w-third">
      <div className="meter-block">
        <span className="meter-head">
          <span>Saved this month</span>
          <span className="meter-value">
            {rupees(savings.saved_this_month_paise)}
            <small> / {rupees(savings.target_paise)}</small>
          </span>
        </span>
        <Meter value={savings.saved_this_month_paise} total={savings.target_paise} marker={elapsed} />
        <small className="meter-caption">
          Target: {TARGET_SOURCE[savings.target_source] ?? savings.target_source}
        </small>
      </div>
      {glance.goals.length === 0 ? (
        <div className="widget-empty">
          <p>No goals yet.</p>
          <span>Tell Vitta what you&apos;re saving for.</span>
        </div>
      ) : (
        <ul className="meter-list">
          {glance.goals.map((goal) => {
            const by = goal.target_date ? ` by ${monthYear.format(new Date(goal.target_date))}` : "";
            const [tone, label]: [Tone, string] =
              goal.status === "done"
                ? ["good", "Reached"]
                : goal.status === "on_track"
                  ? ["good", "On track"]
                  : goal.status === "behind"
                    ? ["warning", "Behind"]
                    : ["neutral", "No amount"];
            return (
              <li key={goal.goal_id}>
                <span className="meter-head">
                  <span>{goal.description}</span>
                  <span className="meter-value">
                    {rupees(goal.progress_paise ?? 0)}
                    {goal.target_paise ? <small> / {rupees(goal.target_paise)}</small> : null}
                  </span>
                </span>
                <Meter value={goal.progress_paise ?? 0} total={goal.target_paise ?? 0} />
                <small className="meter-caption">
                  <Status tone={tone} label={label} />
                  {goal.needed_per_month_paise && goal.status !== "done"
                    ? ` ${rupees(goal.needed_per_month_paise)} a month${by}`
                    : by}
                </small>
              </li>
            );
          })}
        </ul>
      )}
    </Widget>
  );
}

function Protection({ data }: { data: Dashboard }) {
  const { protection } = data;
  const [tone, label]: [Tone, string] =
    protection.status === "ok"
      ? ["good", "Covered"]
      : protection.status === "gaps"
        ? ["warning", "Gaps"]
        : ["neutral", "Not known"];
  return (
    <Widget
      title="Protection"
      ask="Is my insurance enough for my situation?"
      className="w-third"
      aside={<Status tone={tone} label={label} />}
    >
      {layerMissing(data, "insurance") ? (
        <Missing data={data} layer="insurance" fallback="Vitta doesn't know your policies yet." />
      ) : (
        <p className="widget-note strong">{protection.summary}</p>
      )}
      {protection.renewals.length > 0 ? (
        <>
          <h3 className="widget-sub">Renewing in the next 30 days</h3>
          <ul className="item-list">
            {protection.renewals.map((item) => (
              <li key={`${item.name}-${item.day}`}>
                <span className="item-name">
                  {item.name}
                  <small>{dayLabel(item.day)}</small>
                </span>
                <span className="item-amount">{rupees(item.amount_paise)}</span>
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </Widget>
  );
}

const COVERAGE: Record<string, [Tone, string]> = {
  present: ["good", "Seen"],
  partial: ["warning", "Partly seen"],
  told: ["neutral", "You told Vitta"],
  none: ["good", "None"],
  missing: ["neutral", "Not connected"],
};

function WhatVittaSees({ data }: { data: Dashboard }) {
  const layers = data.coverage.filter((item) => item.key !== "told");
  return (
    <Widget title="What Vitta can see" className="w-third">
      <ul className="coverage-list">
        {layers.map((item) => {
          const [tone, label] = COVERAGE[item.status] ?? ["neutral", item.status];
          return (
            <li key={item.key}>
              <span className="item-name">
                {item.label}
                {item.status !== "present" && item.status !== "none" && item.unlock ? (
                  <small>{item.unlock}</small>
                ) : null}
              </span>
              <Status tone={tone} label={label} />
            </li>
          );
        })}
      </ul>
    </Widget>
  );
}

// ---- page

export function DashboardHome() {
  const [loaded, setLoaded] = useState<Loaded>(null);
  // Loaded on its own: the note may need a model call, and the dashboard must not wait for it.
  const [summary, setSummary] = useState<DaySummary | null>(null);

  useEffect(() => {
    let cancelled = false;
    getDashboard()
      .then((data) => !cancelled && setLoaded({ data }))
      .catch(
        (caught) =>
          !cancelled &&
          setLoaded({ error: caught instanceof Error ? caught.message : "Couldn’t load your day." }),
      );
    getSummary()
      .then((value) => !cancelled && setSummary(value))
      .catch(() => undefined); // a missing note is fine; the dashboard stands on its own
    return () => {
      cancelled = true;
    };
  }, []);

  const data = loaded && "data" in loaded ? loaded.data : null;

  return (
    <main className="page dashboard">
      <header className="page-head">
        <div>
          <p className="eyebrow">{greeting()}</p>
          <h1>
            {data
              ? new Intl.DateTimeFormat("en-IN", { weekday: "long", day: "numeric", month: "long" }).format(
                  new Date(`${data.as_of}T12:00:00`),
                )
              : "Today"}
          </h1>
        </div>
        {summary ? (
          <p className="day-note">
            <strong>{summary.label}:</strong> {summary.text}
          </p>
        ) : null}
      </header>

      {loaded === null ? (
        <div className="dash-grid" aria-busy="true">
          {[0, 1, 2].map((key) => (
            <div key={key} className="widget skeleton w-third" />
          ))}
        </div>
      ) : "error" in loaded ? (
        <div className="error-banner" role="alert">
          {loaded.error}
        </div>
      ) : (
        <div className="dash-grid">
          <SafeToSpend data={loaded.data} />
          <ThisWeek data={loaded.data} />
          <NextStep data={loaded.data} />
          <MonthPace data={loaded.data} />
          <BudgetLines data={loaded.data} />
          <MoneyRow data={loaded.data} />
          <ComingUp data={loaded.data} />
          <BigExpenses data={loaded.data} />
          <Recent data={loaded.data} />
          <SavingsGoals data={loaded.data} />
          <Protection data={loaded.data} />
          <WhatVittaSees data={loaded.data} />
        </div>
      )}
    </main>
  );
}
