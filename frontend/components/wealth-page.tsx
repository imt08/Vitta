"use client";

import { ReactNode, useEffect, useState } from "react";

import { monthName, MonthColumns, TrendLine } from "@/components/analysis-charts";
import { useAsk } from "@/components/app-shell";
import { TableView } from "@/components/charts";
import { ProtectionSections } from "@/components/protection-sections";
import { getProtection, getWealth, Protection, Wealth } from "@/lib/api";
import { compactRupees, parseDay, rupees } from "@/lib/format";

// Wealth: what the person owns and owes. Net worth now and over the year, by part; then
// investments: the total, what went in and the gain, the mix, each holding with its year,
// what goes in each month, and the goals a holding is for. Everything from GET /v1/wealth.
// A part Vitta can't see says so and what would fill it in; it's never shown as ₹0.

type Loaded = { data: Wealth } | { error: string } | null;

const percent = (v: number) => `${Math.round(v * 100)}%`;
const signedPercent = (v: number) => `${v >= 0 ? "+" : "−"}${Math.abs(v * 100).toFixed(1)}%`;
const signed = (paise: number) => `${paise >= 0 ? "+" : "−"}${rupees(Math.abs(paise))}`;
const dayMonth = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric" });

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

// A holding's year as a small line: no axes, the shape is the point. The table has the numbers.
function Sparkline({ values }: { values: (number | null)[] }) {
  const known = values.map((v, i) => ({ v, i })).filter((p): p is { v: number; i: number } => p.v !== null);
  if (known.length < 2) return <span className="spark empty" aria-hidden="true" />;
  const low = Math.min(...known.map((p) => p.v));
  const high = Math.max(...known.map((p) => p.v));
  const span = high - low || 1;
  const n = values.length - 1 || 1;
  const points = known.map((p) => `${(p.i / n) * 100},${100 - ((p.v - low) / span) * 100}`).join(" ");
  return (
    <svg className="spark" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
      <polyline points={points} vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

// ---- net worth

function NetWorth({ data }: { data: Wealth }) {
  const months = data.history.map((m) => m.month);
  const first = data.history.find((m) => m.net_worth_paise !== null);
  const last = [...data.history].reverse().find((m) => m.net_worth_paise !== null);
  const change =
    first && last && first !== last && first.net_worth_covers.join() === last.net_worth_covers.join()
      ? (last.net_worth_paise ?? 0) - (first.net_worth_paise ?? 0)
      : null;
  const told = data.net_worth_basis === "user_stated";
  return (
    <Section title="Net worth" ask="How is my net worth changing, and what's driving it?" className="w-full">
      {data.net_worth_paise === null ? (
        <div className="widget-empty">
          <p>Not known yet.</p>
          <span>Vitta needs your bank balance to work out net worth.</span>
        </div>
      ) : (
        <div className="networth">
          <div className="networth-head">
            <p className="hero-number">{rupees(data.net_worth_paise)}</p>
            {told ? <span className="basis-tag">Includes what you told Vitta</span> : null}
            {change !== null && first ? (
              <p className="widget-note">
                {signed(change)} since {monthName(first.month)}
              </p>
            ) : null}
            <dl className="part-list networth-parts">
              {data.net_worth_parts.map((part) => (
                <div key={part.key}>
                  <dt>{part.label}</dt>
                  <dd className={part.value_paise === null ? "unknown" : ""}>
                    {part.value_paise === null
                      ? "Not known"
                      : `${part.value_paise < 0 ? "−" : ""}${rupees(Math.abs(part.value_paise))}`}
                  </dd>
                  {part.basis === "user_stated" ? <span className="stat-sub">you told Vitta</span> : null}
                </div>
              ))}
            </dl>
            {data.net_worth_missing.length ? (
              <p className="chart-foot">Leaves out {data.net_worth_missing.join(" and ")}: Vitta can&apos;t see them yet.</p>
            ) : null}
          </div>
          <div className="networth-chart">
            <TrendLine
              wash
              months={months}
              values={data.history.map((m) => m.net_worth_paise)}
              format={compactRupees}
              tipFormat={rupees}
              caption="Net worth at each month end"
              label="Net worth"
            />
          </div>
        </div>
      )}
    </Section>
  );
}

function OwnOwe({ data }: { data: Wealth }) {
  const months = data.history.map((m) => m.month);
  // Balances are a snapshot (the latest is as of today), not a month still filling up.
  const partial = data.history.map(() => false);
  const owes = data.history.some((m) => (m.cards_paise ?? 0) + (m.loans_paise ?? 0) > 0);
  const present = (values: (number | null)[]) => values.some((v) => v);
  return (
    <>
      <Section
        title="What you own"
        ask={
          present(data.history.map((m) => m.investments_paise))
            ? "Where is my money growing fastest?"
            : "How can I start building up what I own?"
        } className={owes ? "w-half" : "w-full"}>
        <MonthColumns
          stacked
          months={months}
          partial={partial}
          caption="Bank balances and investments at each month end"
          series={[
            { label: "Bank accounts", color: "var(--chart-2)", values: data.history.map((m) => m.bank_paise) },
            { label: "Investments", color: "var(--chart-1)", values: data.history.map((m) => m.investments_paise) },
          ].filter((s) => present(s.values))}
        />
      </Section>
      {owes ? (
        <Section title="What you owe" ask="How quickly is my debt coming down?" className="w-half">
          <MonthColumns
            stacked
            months={months}
            partial={partial}
            caption="Card balances and loans owed at each month end"
            series={[
              { label: "Loans", color: "var(--chart-2)", values: data.history.map((m) => m.loans_paise) },
              { label: "Credit cards", color: "var(--chart-1)", values: data.history.map((m) => m.cards_paise) },
            ].filter((s) => present(s.values))}
          />
        </Section>
      ) : null}
    </>
  );
}

// ---- investments

function Investments({ data }: { data: Wealth }) {
  if (data.investments_status === "missing" || data.investments_status === "none") {
    return (
      <Section title="Investments" ask="How should I start investing?" className="w-full">
        <div className="widget-empty">
          <p>Vitta can&apos;t see your investments yet.</p>
          <span>{data.investments_unlock ?? "Upload your CAS or broker statement to see them."}</span>
        </div>
      </Section>
    );
  }
  if (data.investments_status === "told" || !data.holdings.length) {
    return (
      <Section title="Investments" ask="Is my investing on track?" className="w-full">
        <p className="tile-value">{rupees(data.told_estimate_paise ?? 0)}</p>
        <span className="basis-tag">What you told Vitta</span>
        <p className="widget-note">
          No breakdown yet: that needs your holdings statement. {data.investments_unlock ?? ""}
        </p>
      </Section>
    );
  }
  const largest = Math.max(1, ...data.mix.map((b) => b.value_paise));
  const mix = [...data.mix].sort((a, b) => b.value_paise - a.value_paise);
  return (
    <>
      <Section title="Investments" ask="Which of my investments are doing well?" className="w-full">
        <dl className="stat-row">
          <div className="stat">
            <dt>Worth now</dt>
            <dd>{rupees(data.total_value_paise ?? 0)}</dd>
          </div>
          <div className="stat">
            <dt>Put in</dt>
            <dd>{data.total_invested_paise !== null ? rupees(data.total_invested_paise) : "Not known"}</dd>
            {!data.cost_known_for_all ? <span className="stat-sub">for the holdings that show it</span> : null}
          </div>
          <div className="stat">
            <dt>Gain</dt>
            <dd>{data.total_gain_paise !== null ? signed(data.total_gain_paise) : "Not known"}</dd>
            {data.total_gain_paise !== null && data.total_invested_paise ? (
              <span className="stat-sub">{signedPercent(data.total_gain_paise / data.total_invested_paise)} on what went in</span>
            ) : null}
          </div>
          <div className="stat">
            <dt>Going in each month</dt>
            <dd>{rupees(data.monthly_investing_paise ?? 0)}</dd>
            <span className="stat-sub">SIPs and savings transfers</span>
          </div>
          <div className="stat">
            <dt>In equity</dt>
            <dd>{data.equity_share !== null ? percent(data.equity_share) : "Not known"}</dd>
          </div>
        </dl>
        <table className="holdings-table">
          <caption className="sr-only">Holdings, largest first</caption>
          <thead>
            <tr>
              <th scope="col">Holding</th>
              <th scope="col">Worth</th>
              <th scope="col">Gain</th>
              <th scope="col" className="spark-col">
                Last 12 months
              </th>
            </tr>
          </thead>
          <tbody>
            {data.holdings.map((h) => (
              <tr key={h.id}>
                <th scope="row">
                  {h.name}
                  <small>
                    {h.class_label === h.name ? "" : `${h.class_label} · `}
                    {h.source} · as of {dayMonth.format(parseDay(h.as_of))}
                    {h.goal ? ` · for ${h.goal}` : ""}
                  </small>
                </th>
                <td>
                  {rupees(h.value_paise)}
                  {h.invested_paise !== null ? <small>put in {rupees(h.invested_paise)}</small> : null}
                </td>
                <td>
                  {h.gain_paise !== null ? signed(h.gain_paise) : "—"}
                  {h.gain_pct !== null ? <small>{signedPercent(h.gain_pct)}</small> : null}
                </td>
                <td className="spark-col">
                  <Sparkline values={h.history} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <TableView caption="Each holding's value at each month end">
          <thead>
            <tr>
              <th scope="col">Holding</th>
              {data.months.map((m) => (
                <th key={m} scope="col">
                  {monthName(m)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.holdings.map((h) => (
              <tr key={h.id}>
                <td>{h.name}</td>
                {h.history.map((v, i) => (
                  <td key={data.months[i]}>{v === null ? "–" : rupees(v)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </TableView>
        <p className="chart-foot">
          Gains are on paper until sold. EPF, PPF and deposits grow by interest; funds and shares move with the market.
        </p>
      </Section>

      <Section title="Asset mix" ask="Is my asset mix right for my age and goals?" className="w-half">
        <ul className="rank-list">
          {mix.map((b) => (
            <li key={b.bucket}>
              <span className="item-name">{b.bucket}</span>
              <span className="item-amount">
                {percent(b.share)} <small className="mix-amount">{rupees(b.value_paise)}</small>
              </span>
              <span className="rank-track" aria-hidden="true">
                <span style={{ width: `${(b.value_paise / largest) * 100}%` }} />
              </span>
            </li>
          ))}
        </ul>
        <p className="chart-foot">
          Equity grows most over the long run and swings the most; retirement accounts and deposits are steadier.
        </p>
      </Section>

      <Section title="Every month" ask="Should I raise my SIP or prepay a loan?" className="w-half">
        {data.flows.length ? (
          <ul className="item-list">
            {data.flows.map((f) => (
              <li key={f.name}>
                <span className="item-name">
                  {f.name}
                  <small>{f.category === "investment_sip" ? "SIP" : f.category === "savings_transfer" ? "Into savings" : "Investment"}</small>
                </span>
                <span className="item-amount">{rupees(f.monthly_paise)}</span>
              </li>
            ))}
          </ul>
        ) : (
          <div className="widget-empty">
            <p>Nothing goes in regularly yet.</p>
            <span>A monthly SIP, even a small one, is the steadiest way to build this up.</span>
          </div>
        )}
        {data.goal_links.length ? (
          <>
            <h3 className="widget-sub">Set aside for goals</h3>
            <ul className="item-list">
              {data.goal_links.map((g) => (
                <li key={g.goal_id}>
                  <span className="item-name">
                    {g.description}
                    <small>{g.holdings.join(", ")}</small>
                  </span>
                  <span className="item-amount">{rupees(g.holdings_value_paise)}</span>
                </li>
              ))}
            </ul>
          </>
        ) : null}
      </Section>
    </>
  );
}

export function WealthPage() {
  const [loaded, setLoaded] = useState<Loaded>(null);
  // Loaded on its own, so a slow or failed protection read never holds up the rest.
  const [protection, setProtection] = useState<Protection | null>(null);

  useEffect(() => {
    let cancelled = false;
    getProtection()
      .then((value) => !cancelled && setProtection(value))
      .catch(() => undefined);
    getWealth()
      .then((data) => !cancelled && setLoaded({ data }))
      .catch(
        (caught) => !cancelled && setLoaded({ error: caught instanceof Error ? caught.message : "Couldn't load this page." }),
      );
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <main className="page wealth">
      <header className="page-head">
        <div>
          <p className="eyebrow">Wealth</p>
          <h1>What you own and owe</h1>
        </div>
      </header>
      {loaded === null ? (
        <div className="dash-grid" aria-busy="true">
          <div className="widget skeleton w-full" />
          <div className="widget skeleton w-half" />
          <div className="widget skeleton w-half" />
        </div>
      ) : "error" in loaded ? (
        <div className="error-banner" role="alert">
          {loaded.error}
        </div>
      ) : (
        <div className="dash-grid">
          <NetWorth data={loaded.data} />
          <OwnOwe data={loaded.data} />
          <Investments data={loaded.data} />
          {protection ? <ProtectionSections data={protection} /> : null}
        </div>
      )}
    </main>
  );
}
