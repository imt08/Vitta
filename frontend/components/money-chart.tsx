import { Chart, ChartRow } from "@/lib/api";

// Paise in, whole rupees out (amounts from ₹100 up are shown without paise, as in replies).
const inr = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  maximumFractionDigits: 0,
});

function formatValue(value: number, unit: Chart["unit"]) {
  if (unit === "multiplier") return `${value.toLocaleString("en-IN")}×`;
  const rupees = value / 100;
  return rupees < 0 ? `−${inr.format(-rupees)}` : inr.format(rupees);
}

function pct(value: number, scale: number) {
  return scale > 0 ? `${Math.max(0, Math.min(100, (Math.abs(value) / scale) * 100))}%` : "0%";
}

function Bars({ chart }: { chart: Chart }) {
  const scale = Math.max(...chart.rows.map((row) => Math.abs(row.values[0] ?? 0)));
  return (
    <ul className="chart-rows">
      {chart.rows.map((row) => (
        <li key={row.label} className={row.highlight ? "highlight" : undefined}>
          <span className="chart-label">{row.label}</span>
          <span className="chart-track">
            <span className="chart-bar" style={{ width: pct(row.values[0], scale) }} />
          </span>
          <span className="chart-value">{formatValue(row.values[0], chart.unit)}</span>
        </li>
      ))}
    </ul>
  );
}

// A waterfall laid flat: the starting amount, each deduction taken off the running total, and
// what's left. A negative "left" is a shortfall and is drawn in the warning colour.
function flowLayout(rows: ChartRow[]) {
  const start = rows.find((row) => row.role === "start")?.values[0] ?? 0;
  const scale = Math.max(start, ...rows.map((row) => Math.abs(row.values[0])));
  const layout: { left: string; width: string }[] = [];
  let running = start;
  for (const row of rows) {
    const value = row.values[0];
    if (row.role === "minus") {
      const before = running;
      running -= value;
      // Only the part of the deduction still covered by money is drawn.
      layout.push({
        left: pct(Math.max(0, running), scale),
        width: pct(Math.max(0, Math.min(value, before)), scale),
      });
    } else {
      layout.push({ left: "0%", width: pct(value, scale) });
    }
  }
  return layout;
}

function Flow({ chart }: { chart: Chart }) {
  const layout = flowLayout(chart.rows);
  return (
    <ul className="chart-rows flow">
      {chart.rows.map((row: ChartRow, index) => {
        const value = row.values[0];
        const { left, width } = layout[index];
        const shortfall = row.role === "result" && value < 0;
        return (
          <li
            key={row.label}
            className={[row.role, row.highlight ? "highlight" : "", shortfall ? "shortfall" : ""]
              .filter(Boolean)
              .join(" ")}
          >
            <span className="chart-label">{row.label}</span>
            <span className="chart-track">
              <span className="chart-bar" style={{ marginLeft: left, width }} />
            </span>
            <span className="chart-value">
              {row.role === "minus" ? "−" : ""}
              {formatValue(value, chart.unit)}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function Comparison({ chart }: { chart: Chart }) {
  const scale = Math.max(...chart.rows.flatMap((row) => row.values.map(Math.abs)));
  return (
    <>
      <p className="chart-legend">
        {chart.series.map((name, index) => (
          <span key={name} className={`series-${index}`}>
            <i aria-hidden="true" />
            {name}
          </span>
        ))}
      </p>
      <ul className="chart-rows comparison">
        {chart.rows.map((row) => (
          <li key={row.label}>
            <span className="chart-label">{row.label}</span>
            <span className="chart-track paired">
              {row.values.map((value, index) => (
                <span
                  key={chart.series[index] ?? index}
                  className={`chart-bar series-${index}`}
                  style={{ width: pct(value, scale) }}
                />
              ))}
            </span>
            <span className="chart-value">
              {row.values.map((value) => formatValue(value, chart.unit)).join(" → ")}
            </span>
          </li>
        ))}
      </ul>
    </>
  );
}

export function MoneyChart({ chart }: { chart: Chart }) {
  return (
    <figure className={`money-chart chart-${chart.kind}`} aria-label={chart.title}>
      <figcaption>{chart.title}</figcaption>
      {chart.kind === "flow" ? <Flow chart={chart} /> : null}
      {chart.kind === "bars" ? <Bars chart={chart} /> : null}
      {chart.kind === "comparison" ? <Comparison chart={chart} /> : null}
      {chart.caption ? <p className="chart-caption">{chart.caption}</p> : null}
    </figure>
  );
}
