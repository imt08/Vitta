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
