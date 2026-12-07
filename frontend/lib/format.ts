// Paise in, whole rupees out, Indian digit grouping (₹1,21,760), as in Vitta's replies.
const inr = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  maximumFractionDigits: 0,
});

export function rupees(paise: number): string {
  const value = paise / 100;
  return value < 0 ? `−${inr.format(-value)}` : inr.format(value);
}

// Exact amounts for a single transaction: paise shown only when there are any (₹525.50).
const inrPaise = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

export function exactRupees(paise: number): string {
  if (paise % 100 === 0) return rupees(paise);
  const value = paise / 100;
  return value < 0 ? `−${inrPaise.format(-value)}` : inrPaise.format(value);
}

export function dueLabel(daysUntil: number): string {
  if (daysUntil < 0) return daysUntil === -1 ? "overdue by a day" : `overdue by ${-daysUntil} days`;
  if (daysUntil === 0) return "today";
  if (daysUntil === 1) return "tomorrow";
  return `in ${daysUntil} days`;
}

export function greeting(now = new Date()): string {
  const hour = Number(
    new Intl.DateTimeFormat("en-IN", { hour: "numeric", hour12: false, timeZone: "Asia/Kolkata" })
      .format(now)
      .replace(/\D/g, ""),
  );
  if (hour < 12) return "Good morning";
  if (hour < 17) return "Good afternoon";
  return "Good evening";
}

// Short amounts for chart axes and tight labels: ₹950, ₹4.5K, ₹12K, ₹1.2L, ₹2.1Cr.
export function compactRupees(paise: number): string {
  const sign = paise < 0 ? "−" : "";
  const value = Math.abs(paise) / 100;
  const short = (n: number, unit: string) =>
    `${sign}₹${n >= 10 ? Math.round(n) : Math.round(n * 10) / 10}${unit}`;
  if (value < 1000) return `${sign}₹${Math.round(value)}`;
  if (value < 100_000) return short(value / 1000, "K");
  if (value < 10_000_000) return short(value / 100_000, "L");
  return short(value / 10_000_000, "Cr");
}

// A rounded-up axis maximum in paise: a round number of rupees, close above the value.
export function niceCeil(paise: number): number {
  const rupeesValue = Math.max(1, paise / 100);
  const power = 10 ** Math.floor(Math.log10(rupeesValue));
  const step = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find((m) => m * power >= rupeesValue) ?? 10;
  return step * power * 100;
}

const shortDay = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short" });
const weekday = new Intl.DateTimeFormat("en-IN", { weekday: "short" });

// "2026-12-07" → a local date, without the UTC shift `new Date("2026-12-07")` would apply.
export function parseDay(iso: string): Date {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return new Date(y, m - 1, d);
}

export function dayLabel(iso: string): string {
  return shortDay.format(parseDay(iso));
}

export function weekdayLabel(iso: string): string {
  return weekday.format(parseDay(iso));
}

export function daysBetween(fromIso: string, toIso: string): number {
  return Math.round((parseDay(toIso).getTime() - parseDay(fromIso).getTime()) / 86_400_000);
}
