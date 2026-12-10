// Status: good, warning, critical or neutral, always as an icon and a label, never colour alone.
export type Tone = "good" | "warning" | "critical" | "neutral";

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

export function Status({ tone, label }: { tone: Tone; label: string }) {
  return (
    <span className={`status-chip ${tone}`}>
      <StatusIcon tone={tone} />
      {label}
    </span>
  );
}
