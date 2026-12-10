"use client";

import { PointerEvent, ReactNode, useMemo, useRef, useState } from "react";

import { TableView } from "@/components/charts";
import { compactRupees, niceCeil, parseDay, rupees } from "@/lib/format";

// Charts for the Analysis page, in the same system as Home's (components/charts.tsx): thin
// bars with rounded data ends and 2px gaps, 2px lines, hairline grids, a legend whenever
// there are two series, a hover layer on every chart and a table view behind each. A month
// still in progress is drawn hatched and labelled "so far", never as if it were complete.

const monthShort = new Intl.DateTimeFormat("en-IN", { month: "short" });
const monthLong = new Intl.DateTimeFormat("en-IN", { month: "long", year: "numeric" });
const dayLong = new Intl.DateTimeFormat("en-IN", { weekday: "short", day: "numeric", month: "short" });

export function monthTick(iso: string, index: number): string {
  const day = parseDay(iso);
  const name = monthShort.format(day);
  return index === 0 || day.getMonth() === 0 ? `${name} ’${String(day.getFullYear()).slice(2)}` : name;
}

export function monthName(iso: string): string {
  return monthLong.format(parseDay(iso));
}

export type Series = { label: string; color: string; values: (number | null)[] };

export function Legend({ series }: { series: { label: string; color: string; dashed?: boolean }[] }) {
  return (
    <div className="chart-key">
      {series.map((s) => (
        <span key={s.label}>
          <i className={s.dashed ? "key-ref" : "key-swatch"} style={s.dashed ? undefined : { background: s.color }} />
          {s.label}
        </span>
      ))}
    </div>
  );
}

function Ticks({ max, format }: { max: number; format: (n: number) => string }) {
  return (
    <div className="col-ticks" aria-hidden="true">
      {[max, max / 2, 0].map((tick) => (
        <span key={tick} style={{ top: `${100 - (tick / max) * 100}%` }}>
          {format(tick)}
        </span>
      ))}
    </div>
  );
}

// ---- Month columns: grouped (side by side) or stacked

export function MonthColumns({
  months,
  partial,
  series,
  stacked = false,
  caption,
}: {
  months: string[];
  partial: boolean[];
  series: Series[];
  stacked?: boolean;
  caption: string;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const totals = months.map((_, i) => series.reduce((sum, s) => sum + (s.values[i] ?? 0), 0));
  const peak = stacked ? Math.max(...totals) : Math.max(...series.flatMap((s) => s.values.map((v) => v ?? 0)));
  const max = niceCeil(Math.max(peak, 1) * 1.05);

  return (
    <div className="month-columns">
      <Legend series={series} />
      <div className="col-frame">
        <Ticks max={max} format={compactRupees} />
        <div
          className={`col-plot ${stacked ? "stacked" : "grouped"}`}
          style={{ gridTemplateColumns: `repeat(${months.length}, minmax(0, 1fr))` }}
          onPointerLeave={() => setHover(null)}
        >
          {[0, 0.5, 1].map((f) => (
            <span key={f} className="gridline" style={{ top: `${100 - f * 100}%` }} />
          ))}
          {months.map((month, i) => (
            <div
              key={month}
              className={`col-slot ${partial[i] ? "partial" : ""} ${hover === i ? "hover" : ""}`}
              onPointerEnter={() => setHover(i)}
              onFocus={() => setHover(i)}
              onBlur={() => setHover(null)}
              tabIndex={0}
              aria-label={`${monthName(month)}${partial[i] ? " so far" : ""}: ${series
                .map((s) => `${s.label} ${s.values[i] === null ? "not known" : rupees(s.values[i] ?? 0)}`)
                .join(", ")}`}
            >
              <div className="col-marks">
                {series.map((s) =>
                  s.values[i] ? (
                    <span
                      key={s.label}
                      className="col-bar"
                      style={{
                        height: `${((s.values[i] ?? 0) / max) * 100}%`,
                        ["--bar" as string]: s.color,
                      }}
                    />
                  ) : stacked ? null : (
                    <span key={s.label} className="col-bar empty" />
                  ),
                )}
              </div>
              {hover === i ? (
                <span
                  className={`chart-tip col-tip ${i < 2 ? "align-start" : i > months.length - 3 ? "align-end" : ""}`}
                  role="status"
                >
                  <strong>
                    {monthName(month)}
                    {partial[i] ? " (so far)" : ""}
                  </strong>
                  {series.map((s) => (
                    <span key={s.label} className="tip-row">
                      <i style={{ background: s.color }} />
                      {s.label}: {s.values[i] === null ? "not known" : rupees(s.values[i] ?? 0)}
                    </span>
                  ))}
                  {stacked ? <small>Total {rupees(totals[i])}</small> : null}
                </span>
              ) : null}
            </div>
          ))}
        </div>
      </div>
      <div
        className="col-axis"
        aria-hidden="true"
        style={{ gridTemplateColumns: `repeat(${months.length}, minmax(0, 1fr))` }}
      >
        {months.map((month, i) => (
          <span key={month} className={partial[i] ? "partial" : ""}>
            {monthTick(month, i)}
            {partial[i] ? <small>so far</small> : null}
          </span>
        ))}
      </div>
      <TableView caption={caption}>
        <thead>
          <tr>
            <th scope="col">Month</th>
            {series.map((s) => (
              <th key={s.label} scope="col">
                {s.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {months.map((month, i) => (
            <tr key={month}>
              <td>
                {monthName(month)}
                {partial[i] ? " (so far)" : ""}
              </td>
              {series.map((s) => (
                <td key={s.label}>{s.values[i] === null ? "Not known" : rupees(s.values[i] ?? 0)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </TableView>
    </div>
  );
}

// Round axis ticks: a step of 1, 2, 2.5 or 5 × a power of ten, two to four intervals.
function niceScale(low: number, high: number): { top: number; bottom: number; ticks: number[] } {
  const span = high - low || Math.abs(high) || 1;
  const rough = span / 3;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = ([1, 2, 2.5, 5, 10].find((m) => m * power >= rough) ?? 10) * power;
  const bottom = Math.floor(low / step) * step;
  const top = Math.ceil((high * 1.04) / step) * step || step;
  const ticks: number[] = [];
  for (let v = top; v >= bottom - step / 2; v -= step) ticks.push(Math.round(v / step) * step);
  return { top, bottom, ticks };
}

// ---- A trend over months: one line, gaps where a value is unknown

export function TrendLine({
  months,
  values,
  format,
  tipFormat,
  caption,
  wash = false,
  label,
}: {
  months: string[];
  values: (number | null)[];
  format: (n: number) => string;
  tipFormat: (n: number) => string;
  caption: string;
  wash?: boolean;
  label: string;
}) {
  const plotRef = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<number | null>(null);
  const known = values.filter((v): v is number => v !== null);
  const { top, bottom, ticks } = niceScale(Math.min(0, ...known), Math.max(0, ...known));
  const n = months.length;
  const x = (i: number) => (n === 1 ? 50 : (i / (n - 1)) * 100);
  const y = (v: number) => ((top - v) / (top - bottom)) * 100;

  // Break the line where a value is unknown, rather than drawing through a guess.
  const segments: { i: number; v: number }[][] = [];
  values.forEach((v, i) => {
    if (v === null) return;
    const last = segments[segments.length - 1];
    if (last && last[last.length - 1].i === i - 1) last.push({ i, v });
    else segments.push([{ i, v }]);
  });
  const lastPoint = segments.length ? segments[segments.length - 1].at(-1) : undefined;

  const onMove = (event: PointerEvent<HTMLDivElement>) => {
    const box = plotRef.current?.getBoundingClientRect();
    if (!box) return;
    const ratio = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
    setHover(Math.round(ratio * (n - 1)));
  };

  return (
    <div className="trend-chart">
      <div className="pace-frame trend-frame">
        <div className="pace-ticks" aria-hidden="true">
          {ticks.map((tick) => (
            <span key={tick} style={{ top: `${y(tick)}%` }}>
              {format(tick)}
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
            lastPoint ? `${label}: ${tipFormat(lastPoint.v)} in ${monthName(months[lastPoint.i])}.` : `${label}: not known.`
          }
        >
          {ticks.map((tick) => (
            <span
              key={tick}
              className={`gridline ${tick === 0 ? "zero" : ""}`}
              style={{ top: `${y(tick)}%` }}
            />
          ))}
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
            {segments.map((segment) => {
              const line = segment.map((p) => `${x(p.i)},${y(p.v)}`).join(" ");
              return (
                <g key={segment[0].i}>
                  {wash && segment.length > 1 ? (
                    <path
                      className="pace-area"
                      d={`M${x(segment[0].i)},${y(Math.max(0, bottom))} L${line.replaceAll(" ", " L")} L${x(segment[segment.length - 1].i)},${y(Math.max(0, bottom))} Z`}
                    />
                  ) : null}
                  <polyline className="pace-spent" points={line} vectorEffect="non-scaling-stroke" />
                </g>
              );
            })}
          </svg>
          {lastPoint ? (
            <>
              <span className="pace-dot" style={{ left: `${x(lastPoint.i)}%`, top: `${y(lastPoint.v)}%` }} />
              <span
                className={`pace-end ${x(lastPoint.i) > 70 ? "flip" : ""}`}
                style={{ left: `${x(lastPoint.i)}%`, top: `${y(lastPoint.v)}%` }}
              >
                {format(lastPoint.v)}
              </span>
            </>
          ) : null}
          {hover !== null ? (
            <>
              <span className="crosshair" style={{ left: `${x(hover)}%` }} />
              {values[hover] !== null ? (
                <span className="pace-dot hover" style={{ left: `${x(hover)}%`, top: `${y(values[hover] ?? 0)}%` }} />
              ) : null}
              <span
                className={`chart-tip pace-tip ${x(hover) > 60 ? "flip" : ""}`}
                style={{ left: `${x(hover)}%` }}
                role="status"
              >
                <strong>{monthName(months[hover])}</strong>
                {values[hover] === null ? "Not known" : tipFormat(values[hover] ?? 0)}
              </span>
            </>
          ) : null}
        </div>
      </div>
      <div className="col-axis trend-axis" aria-hidden="true">
        {months.map((month, i) => (
          <span key={month} style={{ left: `${x(i)}%` }} className={i % Math.ceil(n / 6) === 0 || i === n - 1 ? "" : "quiet"}>
            {monthTick(month, i)}
          </span>
        ))}
      </div>
      <TableView caption={caption}>
        <thead>
          <tr>
            <th scope="col">Month</th>
            <th scope="col">{label}</th>
          </tr>
        </thead>
        <tbody>
          {months.map((month, i) => (
            <tr key={month}>
              <td>{monthName(month)}</td>
              <td>{values[i] === null ? "Not known" : tipFormat(values[i] ?? 0)}</td>
            </tr>
          ))}
        </tbody>
      </TableView>
    </div>
  );
}

// ---- Sequential shading: quantile bins over the non-zero values, so one big day (a holiday
// booking) doesn't wash everything else out to the lightest step.

const BINS = 5;

function binner(values: number[]): (v: number) => number {
  const sorted = values.filter((v) => v > 0).sort((a, b) => a - b);
  if (!sorted.length) return () => 0;
  const edges = Array.from({ length: BINS - 1 }, (_, k) => sorted[Math.floor(((k + 1) * sorted.length) / BINS)]);
  return (v) => (v <= 0 ? 0 : 1 + edges.filter((edge) => v > edge).length);
}

export function SeqLegend() {
  return (
    <span className="seq-legend" aria-hidden="true">
      Less
      {Array.from({ length: BINS + 1 }, (_, k) => (
        <i key={k} className={`seq-${k}`} />
      ))}
      More
    </span>
  );
}

// ---- Categories over time, as a heat table

export function HeatTable({
  months,
  partial,
  rows,
}: {
  months: string[];
  partial: boolean[];
  rows: { label: string; values: number[]; total: number }[];
}) {
  const bin = useMemo(() => binner(rows.flatMap((r) => r.values)), [rows]);
  return (
    <div className="heat-scroll">
      <table className="heat-table">
        <caption className="sr-only">Spending by category, month by month</caption>
        <thead>
          <tr>
            <th scope="col">Category</th>
            {months.map((month, i) => (
              <th key={month} scope="col" className={partial[i] ? "partial" : ""}>
                {monthTick(month, i)}
                {partial[i] ? <small>so far</small> : null}
              </th>
            ))}
            <th scope="col">Total</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.label}>
              <th scope="row">{row.label}</th>
              {row.values.map((value, i) => (
                <td
                  key={months[i]}
                  className={`seq-${bin(value)} ${partial[i] ? "partial" : ""}`}
                  title={`${row.label}, ${monthName(months[i])}: ${rupees(value)}`}
                >
                  {value ? compactRupees(value) : "–"}
                </td>
              ))}
              <td className="heat-total">{compactRupees(row.total)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ---- The spending calendar

export function CalendarHeatmap({ days }: { days: { day: string; spent_paise: number }[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const bin = useMemo(() => binner(days.map((d) => d.spent_paise)), [days]);
  if (!days.length) return null;
  const first = parseDay(days[0].day);
  const lead = (first.getDay() + 6) % 7; // Monday first
  const cells: ({ day: string; spent_paise: number; index: number } | null)[] = [
    ...Array.from({ length: lead }, () => null),
    ...days.map((d, index) => ({ ...d, index })),
  ];
  const weeks = Math.ceil(cells.length / 7);
  const monthStarts = days
    .map((d, index) => ({ d, index }))
    .filter(({ d }) => d.day.endsWith("-01"))
    .map(({ d, index }) => ({ label: monthShort.format(parseDay(d.day)), week: Math.floor((index + lead) / 7) }));
  const hovered = hover !== null ? days[hover] : null;
  const biggest = [...days].sort((a, b) => b.spent_paise - a.spent_paise).slice(0, 10);

  return (
    <div className="calendar">
      <div className="heat-scroll">
        <div className="cal-wrap" style={{ ["--weeks" as string]: weeks }}>
          <div className="cal-months" aria-hidden="true">
            {monthStarts.map((m) => (
              <span key={`${m.label}-${m.week}`} style={{ gridColumn: m.week + 1 }}>
                {m.label}
              </span>
            ))}
          </div>
          <div className="cal-body">
            <div className="cal-days" aria-hidden="true">
              <span>Mon</span>
              <span />
              <span>Wed</span>
              <span />
              <span>Fri</span>
              <span />
              <span>Sun</span>
            </div>
            <div className="cal-grid" onPointerLeave={() => setHover(null)} role="img" aria-label="Everyday spending, day by day">
              {cells.map((cell, k) =>
                cell ? (
                  <span
                    key={cell.day}
                    className={`cal-cell seq-${bin(cell.spent_paise)} ${hover === cell.index ? "hover" : ""}`}
                    onPointerEnter={() => setHover(cell.index)}
                  />
                ) : (
                  <span key={`lead-${k}`} className="cal-cell blank" />
                ),
              )}
            </div>
          </div>
        </div>
      </div>
      <div className="cal-foot">
        <span className="cal-readout" role="status">
          {hovered ? (
            <>
              <strong>{dayLong.format(parseDay(hovered.day))}</strong>: {rupees(hovered.spent_paise)}
            </>
          ) : (
            "Point at a day to see it."
          )}
        </span>
        <SeqLegend />
      </div>
      <TableView caption="The ten biggest days of everyday spending">
        <thead>
          <tr>
            <th scope="col">Biggest days</th>
            <th scope="col">Spent</th>
          </tr>
        </thead>
        <tbody>
          {biggest.map((d) => (
            <tr key={d.day}>
              <td>{dayLong.format(parseDay(d.day))}</td>
              <td>{rupees(d.spent_paise)}</td>
            </tr>
          ))}
        </tbody>
      </TableView>
    </div>
  );
}

// ---- Weekdays

export function WeekdayBars({ rows }: { rows: { label: string; average_paise: number }[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const max = niceCeil(Math.max(...rows.map((r) => r.average_paise), 1) * 1.1);
  return (
    <div className="weekday-chart">
      <div className="week-plot weekday-plot" onPointerLeave={() => setHover(null)}>
        {rows.map((row, i) => (
          <div
            key={row.label}
            className={`week-col ${i >= 5 ? "weekend" : ""}`}
            onPointerEnter={() => setHover(i)}
            onFocus={() => setHover(i)}
            onBlur={() => setHover(null)}
            tabIndex={0}
            aria-label={`${row.label}: ${rupees(row.average_paise)} on average`}
          >
            <span className="week-bar" style={{ height: `${Math.max((row.average_paise / max) * 100, 1)}%` }} />
            {hover === i ? (
              <span className={`chart-tip ${i < 2 ? "align-start" : i > 4 ? "align-end" : ""}`} role="status">
                <strong>{row.label}</strong>
                {rupees(row.average_paise)} on an average day
              </span>
            ) : null}
          </div>
        ))}
      </div>
      <div className="week-axis" aria-hidden="true">
        {rows.map((row) => (
          <span key={row.label}>{row.label.slice(0, 3)}</span>
        ))}
      </div>
      <TableView caption="Everyday spending on an average day of the week">
        <thead>
          <tr>
            <th scope="col">Day</th>
            <th scope="col">Average</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.label}>
              <td>{row.label}</td>
              <td>{rupees(row.average_paise)}</td>
            </tr>
          ))}
        </tbody>
      </TableView>
    </div>
  );
}

// ---- What changed: a diverging bar per category, centred on no change

export function Changes({
  rows,
  fromLabel,
  toLabel,
}: {
  rows: { label: string; from: number; to: number }[];
  fromLabel: string;
  toLabel: string;
}) {
  const largest = Math.max(...rows.map((r) => Math.abs(r.to - r.from)), 1);
  return (
    <ul className="change-list">
      {rows.map((row) => {
        const delta = row.to - row.from;
        const share = (Math.abs(delta) / largest) * 50;
        return (
          <li key={row.label}>
            <span className="item-name">
              {row.label}
              <small>
                {rupees(row.from)} in {fromLabel} → {rupees(row.to)} in {toLabel}
              </small>
            </span>
            <span className={`change-value ${delta > 0 ? "up" : "down"}`}>
              <span aria-hidden="true">{delta > 0 ? "▲" : "▼"}</span> {delta > 0 ? "+" : "−"}
              {rupees(Math.abs(delta))}
            </span>
            <span className="change-track" aria-hidden="true">
              <span
                className={delta > 0 ? "up" : "down"}
                style={delta > 0 ? { left: "50%", width: `${share}%` } : { right: "50%", width: `${share}%` }}
              />
            </span>
          </li>
        );
      })}
    </ul>
  );
}

export function Stat({ label, value, sub }: { label: string; value: ReactNode; sub?: ReactNode }) {
  return (
    <div className="stat">
      <dt>{label}</dt>
      <dd>{value}</dd>
      {sub ? <span className="stat-sub">{sub}</span> : null}
    </div>
  );
}
