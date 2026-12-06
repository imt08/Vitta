"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { ReactNode, useEffect, useState } from "react";

import { DaySummary, getGlance, getSummary, Glance } from "@/lib/api";
import { dueLabel, greeting, rupees } from "@/lib/format";

type Loaded = { glance: Glance } | { error: string } | null;

function Card({
  ask,
  className = "",
  label,
  children,
}: {
  ask: string;
  className?: string;
  label: string;
  children: ReactNode;
}) {
  const router = useRouter();
  return (
    <button
      type="button"
      className={`glance-card ${className}`}
      onClick={() => router.push(`/chat?ask=${encodeURIComponent(ask)}`)}
    >
      <span className="glance-label">{label}</span>
      {children}
      <span className="glance-ask">
        {ask} <span aria-hidden="true">→</span>
      </span>
    </button>
  );
}

function SafeToSpend({ glance }: { glance: Glance }) {
  const safe = glance.safe_to_spend;
  if (safe.status === "no_income_yet") {
    return (
      <Card ask={glance.asks.safe_to_spend} className="glance-hero" label="Safe to spend">
        <p className="glance-big muted">Waiting for income</p>
        <p className="glance-note">{safe.note}</p>
      </Card>
    );
  }
  return (
    <Card ask={glance.asks.safe_to_spend} className={`glance-hero status-${safe.status}`} label="Safe to spend today">
      <p className="glance-big">{rupees(safe.today_paise)}</p>
      <p className="glance-sub">
        {rupees(safe.rest_of_week_paise)} for the rest of this week ·{" "}
        {rupees(safe.rest_of_month_paise)} left this month
      </p>
      <p className="glance-note">{safe.note}</p>
    </Card>
  );
}

function Dues({ glance }: { glance: Glance }) {
  return (
    <Card ask={glance.asks.dues} label="Coming up · next 7 days">
      {glance.dues.length === 0 ? (
        <p className="glance-empty">Nothing due this week.</p>
      ) : (
        <ul className="due-list">
          {glance.dues.map((due) => (
            <li key={`${due.kind}-${due.name}-${due.due_date}`} className={due.days_until < 0 ? "overdue" : ""}>
              <span className="due-name">
                {due.name}
                <small>{dueLabel(due.days_until)}</small>
              </span>
              <span className="due-amount">
                {rupees(due.amount_paise)}
                {due.minimum_paise ? <small>min {rupees(due.minimum_paise)}</small> : null}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Budget({ glance }: { glance: Glance }) {
  const { budget, month } = glance;
  const spent = budget.lines.reduce((sum, line) => sum + line.spent_this_month_paise, 0);
  const proposed = budget.status === "proposed";
  return (
    <Card
      ask={glance.asks.budget}
      label={`${proposed ? "Suggested budget" : "Budget"} · ${month.label}`}
    >
      <p className="glance-sub strong">
        {rupees(spent)} of {rupees(budget.total_budget_paise)} · {budget.days_left_in_month}{" "}
        {budget.days_left_in_month === 1 ? "day" : "days"} left
      </p>
      {proposed ? (
        <p className="glance-note">
          Built from what you usually spend. Fixed costs and savings aren&apos;t in it.
        </p>
      ) : null}
      <ul className="bucket-list">
        {budget.lines.map((line) => (
          // A suggestion isn't something the person agreed to, so it isn't marked over or under.
          <li key={line.envelope} className={proposed ? "" : `budget-${line.status}`}>
            <span className="bucket-head">
              <span>{line.label}</span>
              <span>
                {rupees(line.spent_this_month_paise)}
                <small> / {rupees(line.budget_paise)}</small>
              </span>
            </span>
            <span className="bucket-track" aria-hidden="true">
              <span
                className="bucket-bar budget"
                style={{ width: `${Math.min(100, line.used_pct)}%` }}
              />
            </span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function goalCaption(goal: Glance["goals"][number]): string {
  const by = goal.target_date
    ? ` by ${new Intl.DateTimeFormat("en-IN", { month: "short", year: "numeric" }).format(new Date(goal.target_date))}`
    : "";
  if (goal.status === "done") return "Reached. Well done.";
  if (goal.status === "no_target") return "No amount set yet";
  const needed = goal.needed_per_month_paise ? `${rupees(goal.needed_per_month_paise)} a month needed${by}` : by;
  return goal.status === "on_track" ? `On track · ${needed}` : `Behind · ${needed}`;
}

function Goals({ glance }: { glance: Glance }) {
  return (
    <Card ask={glance.asks.goals} label="Goals">
      {glance.goals.length === 0 ? (
        <p className="glance-empty">No goals yet. Tell Vitta what you&apos;re saving for.</p>
      ) : (
        <ul className="goal-list">
          {glance.goals.map((goal) => {
            const share =
              goal.target_paise && goal.progress_paise
                ? Math.min(100, (goal.progress_paise / goal.target_paise) * 100)
                : 0;
            return (
              <li key={goal.goal_id}>
                <span className="bucket-head">
                  <span>{goal.description}</span>
                  <span>
                    {rupees(goal.progress_paise ?? 0)}
                    {goal.target_paise ? <small> / {rupees(goal.target_paise)}</small> : null}
                  </span>
                </span>
                <span className="bucket-track" aria-hidden="true">
                  <span className="bucket-bar savings" style={{ width: `${share}%` }} />
                </span>
                <small className={`bucket-caption goal-${goal.status}`}>
                  {goalCaption(goal)}
                </small>
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}

export function GlanceHome() {
  const [loaded, setLoaded] = useState<Loaded>(null);
  // Loaded on its own: the note may need a model call, and the glance must not wait for it.
  const [summary, setSummary] = useState<DaySummary | null>(null);

  useEffect(() => {
    let cancelled = false;
    getSummary()
      .then((value) => !cancelled && setSummary(value))
      .catch(() => undefined); // a missing note is fine; the glance stands on its own
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    getGlance()
      .then((glance) => !cancelled && setLoaded({ glance }))
      .catch(
        (caught) =>
          !cancelled &&
          setLoaded({ error: caught instanceof Error ? caught.message : "Couldn’t load your day." }),
      );
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <main className="glance-shell">
      <header className="glance-header">
        <span className="app-brand">
          <span className="brand-mark small" aria-hidden="true">V</span>
          <span>Vitta</span>
        </span>
        <Link href="/chat" className="glance-chat-link">
          Ask Vitta <span aria-hidden="true">→</span>
        </Link>
      </header>

      <section className="glance-greeting">
        <p className="eyebrow">{greeting()}</p>
        <h1>Here&apos;s where you stand.</h1>
      </section>

      {summary ? (
        <Card
          ask={summary.label === "Today" ? "How did today go?" : "How did yesterday go?"}
          className="glance-summary"
          label={summary.label}
        >
          <p className="glance-summary-text">{summary.text}</p>
        </Card>
      ) : null}

      {loaded === null ? (
        <div className="glance-grid" aria-busy="true">
          {[0, 1, 2].map((key) => (
            <div key={key} className="glance-card skeleton" />
          ))}
        </div>
      ) : "error" in loaded ? (
        <div className="error-banner" role="alert">
          {loaded.error}
        </div>
      ) : (
        <div className="glance-grid">
          <SafeToSpend glance={loaded.glance} />
          {loaded.glance.insight ? (
            <Card ask={loaded.glance.asks.insight} className="glance-insight" label="Worth a look">
              <p className="glance-title">{loaded.glance.insight.title}</p>
              <p className="glance-note">{loaded.glance.insight.detail}</p>
            </Card>
          ) : null}
          {loaded.glance.next_step ? (
            <Card ask={loaded.glance.asks.next_step} className="glance-next" label="Next step">
              <p className="glance-title">
                {loaded.glance.next_step.status === "check" ? "Worth checking: " : ""}
                {loaded.glance.next_step.title}
              </p>
              <p className="glance-note">{loaded.glance.next_step.summary}</p>
            </Card>
          ) : null}
          <Dues glance={loaded.glance} />
          <Budget glance={loaded.glance} />
          <Goals glance={loaded.glance} />
        </div>
      )}
    </main>
  );
}
