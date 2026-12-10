"use client";

import { ReactNode, useEffect, useState } from "react";

import {
  CalendarHeatmap,
  Changes,
  HeatTable,
  monthName,
  MonthColumns,
  Stat,
  TrendLine,
  WeekdayBars,
} from "@/components/analysis-charts";
import { useAsk } from "@/components/app-shell";
import { Meter } from "@/components/charts";
import { Status, Tone } from "@/components/status";
import { Analysis, getAnalysis } from "@/lib/api";
import { compactRupees, parseDay, rupees } from "@/lib/format";

// Analysis: the last 3, 6 or 12 months, every figure from GET /v1/analysis. It opens on the
// last complete month's review, then the trends behind it. Each widget can ask Vitta about
// itself; a month still in progress is always marked "so far".

type Period = 3 | 6 | 12;
type Loaded = { data: Analysis } | { error: string } | null;

const HEAT_ROWS = 12;
const CHANGE_ROWS = 6;
const MATERIAL_CHANGE = 50_000; // ₹500

const percent = (v: number) => `${Math.round(v * 100)}%`;
const dayShort = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short" });
const monthOnly = new Intl.DateTimeFormat("en-IN", { month: "long" });
const monthYear = new Intl.DateTimeFormat("en-IN", { month: "short", year: "numeric" });

function Section({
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

function Empty({ title, detail }: { title: string; detail?: string }) {
  return (
    <div className="widget-empty">
      <p>{title}</p>
      {detail ? <span>{detail}</span> : null}
    </div>
  );
}

// ---- sections

function Review({ data }: { data: Analysis }) {
  const review = data.review;
  if (!review) return null;
  const name = monthOnly.format(parseDay(review.month));
  const kept = review.income_paise - review.spending_paise;
  return (
    <Section title={`${name} in review`} ask={`How did ${name} go for me?`} className="w-full review-widget">
      <dl className="stat-row">
        <Stat label="Came in" value={rupees(review.income_paise)} />
        <Stat
          label="Spent"
          value={rupees(review.spending_paise)}
          sub={review.usual_spending_paise !== null ? `usually ${rupees(review.usual_spending_paise)}` : undefined}
        />
        <Stat
          label={kept >= 0 ? "Kept" : "Overspent"}
          value={rupees(Math.abs(kept))}
          sub={
            review.savings_rate !== null && review.savings_rate >= 0
              ? `${percent(review.savings_rate)} of income${
                  review.usual_savings_rate !== null && review.usual_savings_rate > 0
                    ? `, usually ${percent(review.usual_savings_rate)}`
                    : ""
                }`
              : undefined
          }
        />
        <Stat label="Into savings and investments" value={rupees(review.invested_paise)} />
        {review.net_worth_change_paise !== null ? (
          <Stat
            label="Net worth"
            value={`${review.net_worth_change_paise >= 0 ? "+" : "−"}${rupees(Math.abs(review.net_worth_change_paise))}`}
            sub="over the month"
          />
        ) : null}
      </dl>
      <ul className="review-points">
        {review.highlights.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
      {review.top_categories.length ? (
        <p className="widget-note">
          Biggest costs: {review.top_categories.map((c) => `${c.label} ${rupees(c.to_paise)}`).join(" · ")}
        </p>
      ) : null}
    </Section>
  );
}

function MoneyInOut({ data, months, partial }: { data: Analysis; months: string[]; partial: boolean[] }) {
  return (
    <Section title="Money in and out" ask="How have my income and spending changed this year?" className="w-wide">
      <MonthColumns
        months={months}
        partial={partial}
        caption="Income and spending by month"
        series={[
          { label: "Came in", color: "var(--chart-2)", values: data.months.map((m) => m.income_paise) },
          { label: "Spent", color: "var(--chart-1)", values: data.months.map((m) => m.spending_paise) },
        ]}
      />
      <p className="chart-foot">Spending leaves out saving, investing and card bill payments.</p>
    </Section>
  );
}

function SavingsRate({ data, months }: { data: Analysis; months: string[] }) {
  const complete = data.months.filter((m) => m.savings_rate !== null);
  const avg = complete.length
    ? complete.reduce((sum, m) => sum + (m.savings_rate ?? 0), 0) / complete.length
    : null;
  return (
    <Section
      title="Share of income kept"
      ask="Is my savings rate good for my situation?"
      className="w-narrow"
      aside={avg !== null ? <span className="widget-stat">average <strong>{percent(avg)}</strong></span> : null}
    >
      <TrendLine
        months={months}
        values={data.months.map((m) => m.savings_rate)}
        format={percent}
        tipFormat={(v) => `${percent(v)} of income kept`}
        caption="Share of income kept, by month"
        label="Kept"
      />
      <p className="chart-foot">Income minus spending, over income. The month in progress isn&apos;t counted yet.</p>
    </Section>
  );
}

function FixedFlexible({ data, months, partial }: { data: Analysis; months: string[]; partial: boolean[] }) {
  return (
    <Section title="Fixed and everyday costs" ask="How much of my spending is fixed, and what could I change?" className="w-half">
      <MonthColumns
        stacked
        months={months}
        partial={partial}
        caption="Fixed and everyday spending by month"
        series={[
          { label: "Fixed (rent, bills, EMIs, family)", color: "var(--chart-2)", values: data.months.map((m) => m.fixed_paise) },
          { label: "Everyday (your budget)", color: "var(--chart-1)", values: data.months.map((m) => m.flexible_paise) },
        ]}
      />
    </Section>
  );
}

function NetWorth({ data, months }: { data: Analysis; months: string[] }) {
  const latest = [...data.months].reverse().find((m) => m.net_worth_paise !== null);
  const unknown = data.net_worth_parts.filter(([, v]) => v === null).map(([k]) => k.toLowerCase());
  return (
    <Section title="Net worth" ask="What is my net worth made of, and how is it changing?" className="w-half">
      {latest ? (
        <>
          <TrendLine
            wash
            months={months}
            values={data.months.map((m) => m.net_worth_paise)}
            format={compactRupees}
            tipFormat={rupees}
            caption="Net worth at each month end"
            label="Net worth"
          />
          <dl className="part-list">
            {data.net_worth_parts.map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd className={value === null ? "unknown" : ""}>
                  {value === null ? "Not known" : `${value < 0 ? "−" : ""}${rupees(Math.abs(value))}`}
                </dd>
              </div>
            ))}
          </dl>
          {unknown.length ? (
            <p className="chart-foot">Leaves out {unknown.join(" and ")}: Vitta can&apos;t see them yet.</p>
          ) : null}
        </>
      ) : (
        <Empty title="Not known yet." detail="Vitta needs your bank balance to work out net worth." />
      )}
    </Section>
  );
}

function Categories({ data, months, partial }: { data: Analysis; months: string[]; partial: boolean[] }) {
  const rows = data.categories.slice(0, HEAT_ROWS).map((c) => ({ label: c.label, values: c.by_month, total: c.total_paise }));
  return (
    <Section
      title="Where the money went"
      ask="Which categories should I look at first?"
      className="w-full"
      aside={<span className="widget-stat">top {rows.length} categories, darker means more</span>}
    >
      <HeatTable months={months} partial={partial} rows={rows} />
    </Section>
  );
}

function WhatChanged({ data }: { data: Analysis }) {
  const complete = data.months.filter((m) => !m.partial);
  if (complete.length < 2) return null;
  const to = complete[complete.length - 1].month;
  const from = complete[complete.length - 2].month;
  const rows = data.categories
    .filter((c) => Math.abs(c.change_paise) >= MATERIAL_CHANGE)
    .sort((a, b) => Math.abs(b.change_paise) - Math.abs(a.change_paise))
    .slice(0, CHANGE_ROWS)
    .map((c) => ({ label: c.label, from: c.previous_month_paise, to: c.last_month_paise }));
  const toName = monthOnly.format(parseDay(to));
  const fromName = monthOnly.format(parseDay(from));
  return (
    <Section title={`${toName} against ${fromName}`} ask={`What changed in my spending in ${toName}?`}>
      {rows.length ? (
        <Changes rows={rows} fromLabel={fromName} toLabel={toName} />
      ) : (
        <Empty title="Nothing moved by more than ₹500." />
      )}
    </Section>
  );
}

function Merchants({ data }: { data: Analysis }) {
  const largest = Math.max(1, ...data.merchants.map((m) => m.total_paise));
  return (
    <Section title="Where you spend most" ask="Which merchants am I spending too much at?" className="w-wide">
      {data.merchants.length ? (
        <ul className="rank-list">
          {data.merchants.map((m) => (
            <li key={m.name}>
              <span className="item-name">
                {m.name}
                <small>
                  {m.category_label} · {m.count} {m.count === 1 ? "payment" : "payments"}
                  {m.count > 1 ? `, about ${rupees(m.average_paise)} each` : ""}
                </small>
              </span>
              <span className="item-amount">{rupees(m.total_paise)}</span>
              <span className="rank-track" aria-hidden="true">
                <span style={{ width: `${(m.total_paise / largest) * 100}%` }} />
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <Empty title="No spending in this period." />
      )}
    </Section>
  );
}

function Recurring({ data }: { data: Analysis }) {
  const monthly = data.recurring.reduce((sum, r) => sum + r.typical_paise, 0);
  return (
    <Section
      title="Regular payments"
      ask="Which of my regular payments could I cut?"
      className="w-half"
      aside={data.recurring.length ? <span className="widget-stat">about <strong>{rupees(monthly)}</strong> a month</span> : null}
    >
      {data.recurring.length ? (
        <ul className="item-list">
          {data.recurring.map((r) => (
            <li key={r.name}>
              <span className="item-name">
                {r.name}
                <small>
                  {r.category_label} · last {dayShort.format(parseDay(r.last_day))} · {rupees(r.yearly_paise)} a year
                </small>
              </span>
              <span className="item-amount">{rupees(r.typical_paise)}</span>
            </li>
          ))}
        </ul>
      ) : (
        <Empty title="No regular payments seen." />
      )}
    </Section>
  );
}

function Calendar({ data }: { data: Analysis }) {
  return (
    <Section title="Everyday spending, day by day" ask="Are there days when I overspend?" className="w-full">
      <CalendarHeatmap days={data.calendar} />
    </Section>
  );
}

function Weekdays({ data }: { data: Analysis }) {
  const ratio = data.weekend_ratio;
  return (
    <Section
      title="By day of the week"
      ask="Do I spend more at weekends?"
      aside={
        ratio !== null ? (
          <span className="widget-stat">
            weekends <strong>{ratio}×</strong> a weekday
          </span>
        ) : null
      }
    >
      <WeekdayBars rows={data.weekdays} />
    </Section>
  );
}

const PAID: Record<Analysis["card"][number]["paid_status"], [Tone, string]> = {
  full: ["good", "Paid in full"],
  part: ["warning", "Part paid"],
  minimum: ["warning", "Minimum only"],
  unpaid: ["critical", "Unpaid"],
  pending: ["neutral", "Due soon"],
};

function Card({ data }: { data: Analysis }) {
  const statements = [...data.card].reverse().slice(0, 6);
  const interest = data.card.reduce((sum, c) => sum + c.interest_paise, 0);
  return (
    <Section
      title="Credit card"
      ask="How should I handle my credit card?"
      aside={interest > 0 ? <span className="widget-stat"><strong>{rupees(interest)}</strong> in interest and fees</span> : null}
    >
      {statements.length ? (
        <ul className="meter-list card-list">
          {statements.map((c) => {
            const [tone, label] = PAID[c.paid_status];
            return (
              <li key={`${c.card_name}-${c.statement_date}`}>
                <span className="meter-head">
                  <span>
                    {dayShort.format(parseDay(c.statement_date))} statement
                    <small className="card-name"> · {c.card_name}</small>
                  </span>
                  <span className="meter-value">{rupees(c.statement_paise)}</span>
                </span>
                <Meter value={c.paid_paise} total={c.statement_paise} />
                <small className="meter-caption">
                  <Status tone={tone} label={label} />
                  {c.paid_status !== "pending" ? ` ${rupees(c.paid_paise)} paid` : ""}
                  {c.utilisation !== null ? ` · ${percent(c.utilisation)} of the limit` : ""}
                  {c.interest_paise > 0 ? ` · ${rupees(c.interest_paise)} interest after` : ""}
                </small>
              </li>
            );
          })}
        </ul>
      ) : (
        <Empty title="No credit card seen." detail="Upload a card statement to see dues and interest." />
      )}
    </Section>
  );
}

function Goals({ data }: { data: Analysis }) {
  return (
    <Section title="Goals" ask="Am I on track for my goals?">
      {data.goals.length ? (
        <ul className="meter-list">
          {data.goals.map((g) => {
            const [tone, label]: [Tone, string] =
              g.status === "done"
                ? ["good", "Reached"]
                : g.status === "on_track"
                  ? ["good", "On track"]
                  : g.status === "behind"
                    ? ["warning", "Behind"]
                    : ["neutral", "No amount"];
            return (
              <li key={g.description}>
                <span className="meter-head">
                  <span>{g.description}</span>
                  <span className="meter-value">
                    {rupees(g.saved_paise)}
                    {g.target_paise ? <small> / {rupees(g.target_paise)}</small> : null}
                  </span>
                </span>
                <Meter value={g.saved_paise} total={g.target_paise ?? 0} />
                <small className="meter-caption">
                  <Status tone={tone} label={label} />
                  {g.needed_per_month_paise ? ` needs ${rupees(g.needed_per_month_paise)} a month` : ""}
                  {g.target_date ? ` by ${monthYear.format(parseDay(g.target_date))}` : ""}
                  {` · recently ${rupees(g.recent_monthly_paise)} a month`}
                </small>
              </li>
            );
          })}
        </ul>
      ) : (
        <Empty title="No goals yet." detail="Tell Vitta what you're saving for, and its progress shows here." />
      )}
    </Section>
  );
}

// ---- the page

export function AnalysisPage() {
  const [period, setPeriod] = useState<Period>(12);
  const [loaded, setLoaded] = useState<Loaded>(null);

  useEffect(() => {
    let cancelled = false;
    getAnalysis(period)
      .then((data) => !cancelled && setLoaded({ data }))
      .catch(
        (caught) =>
          !cancelled && setLoaded({ error: caught instanceof Error ? caught.message : "Couldn't load the analysis." }),
      );
    return () => {
      cancelled = true;
    };
  }, [period]);

  const data = loaded && "data" in loaded ? loaded.data : null;
  const months = data?.months.map((m) => m.month) ?? [];
  const partial = data?.months.map((m) => m.partial) ?? [];

  return (
    <main className="page analysis">
      <header className="page-head">
        <div>
          <p className="eyebrow">Analysis</p>
          <h1>
            {data && months.length
              ? `${monthName(months[0])} to ${monthOnly.format(parseDay(months[months.length - 1]))}`
              : "Your money over time"}
          </h1>
        </div>
        <div className="segmented" role="radiogroup" aria-label="Period">
          {([3, 6, 12] as const).map((value) => (
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={period === value}
              className={period === value ? "active" : ""}
              onClick={() => setPeriod(value)}
            >
              {value === 12 ? "12 months" : `${value} months`}
            </button>
          ))}
        </div>
      </header>

      {loaded === null ? (
        <div className="dash-grid" aria-busy="true">
          <div className="widget skeleton w-full" />
          <div className="widget skeleton w-wide" />
          <div className="widget skeleton w-narrow" />
        </div>
      ) : "error" in loaded ? (
        <div className="error-banner" role="alert">
          {loaded.error}
        </div>
      ) : loaded.data.bank_missing ? (
        <div className="widget">
          <Empty
            title="Vitta can't see your bank account yet."
            detail="Upload a bank statement to see your spending over time."
          />
        </div>
      ) : (
        <div className="dash-grid">
          <Review data={loaded.data} />
          <MoneyInOut data={loaded.data} months={months} partial={partial} />
          <SavingsRate data={loaded.data} months={months} />
          <Categories data={loaded.data} months={months} partial={partial} />
          <Merchants data={loaded.data} />
          <div className="w-narrow stack">
            <WhatChanged data={loaded.data} />
            <Weekdays data={loaded.data} />
          </div>
          <FixedFlexible data={loaded.data} months={months} partial={partial} />
          <NetWorth data={loaded.data} months={months} />
          <Calendar data={loaded.data} />
          <Recurring data={loaded.data} />
          <div className="w-half stack">
            <Card data={loaded.data} />
            <Goals data={loaded.data} />
          </div>
        </div>
      )}
    </main>
  );
}
