"use client";

import { PointerEvent, ReactNode, useRef, useState } from "react";

import { compactRupees, niceCeil, rupees, weekdayLabel } from "@/lib/format";

// The Home dashboard's charts. Marks follow one system: thin bars with a 4px rounded data
// end, a 2px line with a faint wash, a muted dashed reference, hairline gridlines, a hover
// layer on every chart and a table view for anyone who can't (or would rather not) read one.

export function TableView({ caption, children }: { caption: string; children: ReactNode }) {
  return (
    <details className="table-view">
      <summary>View as table</summary>
      <table>
        <caption className="sr-only">{caption}</caption>
        {children}
      </table>
    </details>
  );
}

// ---- This week, day by day, against the daily allowance

type WeekBarsProps = {
  days: { day: string; spent_paise: number }[];
  today: string;
  allowancePaise: number;
};

export function WeekBars({ days, today, allowancePaise }: WeekBarsProps) {
  const [hover, setHover] = useState<number | null>(null);
  const max = niceCeil(Math.max(allowancePaise, ...days.map((d) => d.spent_paise)) * 1.1);
  const allowanceAt = (allowancePaise / max) * 100;
  return (
    <div className="week-chart">
      <div className="week-plot" onPointerLeave={() => setHover(null)}>
        {allowancePaise > 0 ? (
          <div className="week-allowance" style={{ bottom: `${allowanceAt}%` }}>
            <span>{compactRupees(allowancePaise)} a day</span>
          </div>
        ) : null}
        {days.map((point, index) => {
          const future = point.day > today;
          const height = (point.spent_paise / max) * 100;
          return (
            <div
              key={point.day}
              className={`week-col ${point.day === today ? "today" : ""} ${future ? "future" : ""}`}
              onPointerEnter={() => setHover(index)}
              onFocus={() => setHover(index)}
              onBlur={() => setHover(null)}
              tabIndex={future ? -1 : 0}
              aria-label={
                future
                  ? `${weekdayLabel(point.day)}: still to come`
                  : `${weekdayLabel(point.day)}: ${rupees(point.spent_paise)}`
              }
            >
              {!future && point.spent_paise > 0 ? (
                <span className="week-bar" style={{ height: `${Math.max(height, 1.5)}%` }} />
              ) : null}
              {point.day === today && point.spent_paise > 0 ? (
                <span className="week-value" style={{ bottom: `calc(${height}% + 4px)` }}>
                  {compactRupees(point.spent_paise)}
                </span>
              ) : null}
              {hover === index && !future ? (
                <span
                  className={`chart-tip ${index < 2 ? "align-start" : index > 4 ? "align-end" : ""}`}
                  role="status"
                >
                  <strong>{weekdayLabel(point.day)}</strong>
                  {rupees(point.spent_paise)} spent
                  {allowancePaise > 0 ? (
                    <small>
                      {point.spent_paise > allowancePaise
                        ? `${rupees(point.spent_paise - allowancePaise)} over the day's allowance`
                        : `${rupees(allowancePaise - point.spent_paise)} under`}
                    </small>
                  ) : null}
                </span>
              ) : null}
            </div>
          );
        })}
      </div>
      <div className="week-axis" aria-hidden="true">
        {days.map((point) => (
          <span key={point.day} className={point.day === today ? "today" : ""}>
            {point.day === today ? "Today" : weekdayLabel(point.day).slice(0, 3)}
          </span>
        ))}
      </div>
      <TableView caption="Spending this week by day">
        <thead>
          <tr>
            <th scope="col">Day</th>
            <th scope="col">Spent</th>
          </tr>
        </thead>
        <tbody>
          {days
            .filter((point) => point.day <= today)
            .map((point) => (
              <tr key={point.day}>
                <td>{weekdayLabel(point.day)}</td>
                <td>{rupees(point.spent_paise)}</td>
              </tr>
            ))}
        </tbody>
      </TableView>
    </div>
  );
}

// ---- The month so far: cumulative spending against an even pace to the budget

type PaceChartProps = {
  points: { day: number; spent_paise: number | null; ideal_paise: number }[];
  budgetPaise: number;
};

export function PaceChart({ points, budgetPaise }: PaceChartProps) {
  const plotRef = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<number | null>(null);
  const spentPoints = points.filter((p) => p.spent_paise !== null);
  const last = spentPoints[spentPoints.length - 1];
  const max = niceCeil(Math.max(budgetPaise, last?.spent_paise ?? 0) * 1.08);
  const n = points.length;
  const x = (day: number) => ((day - 1) / Math.max(1, n - 1)) * 100;
  const y = (paise: number) => 100 - (paise / max) * 100;
  const spentLine = spentPoints.map((p) => `${x(p.day)},${y(p.spent_paise ?? 0)}`).join(" ");
  const area = last
    ? `M${x(1)},100 L${spentLine.replaceAll(" ", " L")} L${x(last.day)},100 Z`
    : "";
  const idealLine = points.map((p) => `${x(p.day)},${y(p.ideal_paise)}`).join(" ");
  const ticks = [0, max / 2, max];

  const onMove = (event: PointerEvent<HTMLDivElement>) => {
    const box = plotRef.current?.getBoundingClientRect();
    if (!box) return;
    const ratio = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
    setHover(Math.round(ratio * (n - 1)));
  };
  const hovered = hover !== null ? points[hover] : null;
  const ahead = last ? last.spent_paise! - last.ideal_paise : 0;

  return (
    <div className="pace-chart">
      <div className="chart-key" aria-hidden="true">
        <span>
          <i className="key-line" /> Spent so far
        </span>
        <span>
          <i className="key-ref" /> Even pace to {compactRupees(budgetPaise)}
        </span>
      </div>
      <div className="pace-frame">
        <div className="pace-ticks" aria-hidden="true">
          {ticks.map((tick) => (
            <span key={tick} style={{ top: `${y(tick)}%` }}>
              {compactRupees(tick)}
            </span>
          ))}
        </div>
        <div
          ref={plotRef}
          className="pace-plot"
          onPointerMove={onMove}
          onPointerDown={onMove}
          onPointerLeave={() => setHover(null)}
          role="img"
          aria-label={
            last
              ? `Spent ${rupees(last.spent_paise!)} by day ${last.day}; an even pace would be ${rupees(last.ideal_paise)}.`
              : "No spending yet this month."
          }
        >
          {ticks.map((tick) => (
            <span key={tick} className="gridline" style={{ top: `${y(tick)}%` }} />
          ))}
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
            <polyline className="pace-ideal" points={idealLine} vectorEffect="non-scaling-stroke" />
            {area ? <path className="pace-area" d={area} /> : null}
            {spentLine ? (
              <polyline className="pace-spent" points={spentLine} vectorEffect="non-scaling-stroke" />
            ) : null}
          </svg>
          {last ? (
            <>
              <span
                className="pace-dot"
                style={{ left: `${x(last.day)}%`, top: `${y(last.spent_paise!)}%` }}
              />
              <span
                className={`pace-end ${x(last.day) > 70 ? "flip" : ""}`}
                style={{ left: `${x(last.day)}%`, top: `${y(last.spent_paise!)}%` }}
              >
                {compactRupees(last.spent_paise!)}
              </span>
            </>
          ) : null}
          {hovered ? (
            <>
              <span className="crosshair" style={{ left: `${x(hovered.day)}%` }} />
              {hovered.spent_paise !== null ? (
                <span
                  className="pace-dot hover"
                  style={{ left: `${x(hovered.day)}%`, top: `${y(hovered.spent_paise)}%` }}
                />
              ) : null}
              <span
                className={`chart-tip pace-tip ${x(hovered.day) > 60 ? "flip" : ""}`}
                style={{ left: `${x(hovered.day)}%` }}
                role="status"
              >
                <strong>Day {hovered.day}</strong>
                {hovered.spent_paise !== null ? `${rupees(hovered.spent_paise)} spent` : "Still to come"}
                <small>Even pace: {rupees(hovered.ideal_paise)}</small>
              </span>
            </>
          ) : null}
        </div>
      </div>
      <div className="pace-axis" aria-hidden="true">
        <span>1</span>
        <span>{Math.ceil(n / 2)}</span>
        <span>{n}</span>
      </div>
      {last ? (
        <p className="chart-foot">
          {ahead > 0
            ? `${rupees(ahead)} ahead of an even pace`
            : `${rupees(-ahead)} under an even pace`}
        </p>
      ) : null}
      <TableView caption="Cumulative spending this month against an even pace">
        <thead>
          <tr>
            <th scope="col">Day</th>
            <th scope="col">Spent so far</th>
            <th scope="col">Even pace</th>
          </tr>
        </thead>
        <tbody>
          {spentPoints.map((p) => (
            <tr key={p.day}>
              <td>{p.day}</td>
              <td>{rupees(p.spent_paise!)}</td>
              <td>{rupees(p.ideal_paise)}</td>
            </tr>
          ))}
        </tbody>
      </TableView>
    </div>
  );
}

// ---- A single progress meter (budget line, savings, goal)

type MeterProps = {
  value: number;
  total: number;
  marker?: number | null; // where it should be by today, as a share of total (0..1)
  tone?: "default" | "muted";
};

export function Meter({ value, total, marker = null, tone = "default" }: MeterProps) {
  const share = total > 0 ? Math.min(100, (value / total) * 100) : 0;
  return (
    <span className={`meter ${tone}`} aria-hidden="true">
      <span className="meter-fill" style={{ width: `${share}%` }} />
      {marker !== null ? (
        <span className="meter-marker" style={{ left: `${Math.min(100, marker * 100)}%` }} />
      ) : null}
    </span>
  );
}
