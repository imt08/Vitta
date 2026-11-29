"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { ReactNode, useEffect, useState } from "react";

import { getGlance, Glance } from "@/lib/api";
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

function Month({ glance }: { glance: Glance }) {
  const month = glance.month;
  return (
    <Card ask={glance.asks.month} label={`${month.label} so far`}>
      <p className="glance-sub strong">
        {rupees(month.spent_paise)} spent
        {month.income_paise > 0 ? ` · ${rupees(month.income_paise)} came in` : ""}
        {month.spent_today_paise > 0 ? ` · ${rupees(month.spent_today_paise)} today` : ""}
      </p>
      <ul className="bucket-list">
        {month.buckets.map((bucket) => {
          const scale = Math.max(bucket.spent_paise, bucket.typical_month_paise, 1);
          return (
            <li key={bucket.key}>
              <span className="bucket-head">
                <span>{bucket.label}</span>
                <span>{rupees(bucket.spent_paise)}</span>
              </span>
              <span className="bucket-track" aria-hidden="true">
                <span
                  className={`bucket-bar ${bucket.key}`}
                  style={{ width: `${(bucket.spent_paise / scale) * 100}%` }}
                />
                {bucket.typical_month_paise > 0 ? (
                  <span
                    className="bucket-typical"
                    style={{ left: `${(bucket.typical_month_paise / scale) * 100}%` }}
                  />
                ) : null}
              </span>
              {bucket.typical_month_paise > 0 ? (
                <small className="bucket-caption">
                  usually {rupees(bucket.typical_month_paise)} a month
                </small>
              ) : null}
            </li>
          );
        })}
      </ul>
    </Card>
  );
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
                  <span>{goal.target_paise ? rupees(goal.target_paise) : ""}</span>
                </span>
                <span className="bucket-track" aria-hidden="true">
                  <span className="bucket-bar savings" style={{ width: `${share}%` }} />
                </span>
                {goal.target_date ? (
                  <small className="bucket-caption">
                    by{" "}
                    {new Intl.DateTimeFormat("en-IN", { month: "short", year: "numeric" }).format(
                      new Date(goal.target_date),
                    )}
                  </small>
                ) : null}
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
          <Dues glance={loaded.glance} />
          <Month glance={loaded.glance} />
          <Goals glance={loaded.glance} />
        </div>
      )}
    </main>
  );
}
