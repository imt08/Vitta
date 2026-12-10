export type Message = {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  created_at: string;
  metadata: Record<string, unknown>;
};

// Built in code from tool results on the backend (app/agent/charts.py); amounts are paise.
export type ChartRow = {
  label: string;
  values: number[];
  role: "plain" | "start" | "minus" | "result";
  highlight: boolean;
};

export type Chart = {
  chart_id: string;
  kind: "bars" | "flow" | "comparison";
  title: string;
  unit: "inr" | "multiplier";
  series: string[];
  rows: ChartRow[];
  caption: string | null;
};

export function messageChart(message: Message): Chart | null {
  const chart = message.metadata?.chart;
  return chart && typeof chart === "object" ? (chart as Chart) : null;
}

export type ConversationSummary = {
  conversation_id: string;
  title: string | null;
  last_message_at: string;
  message_count: number;
};

export type DecisionEvent = {
  id: string;
  node: string;
  event_kind: string;
  payload: Record<string, unknown>;
  duration_ms: number | null;
  created_at: string;
};

type ErrorEnvelope = {
  error?: { code?: string; message?: string };
};

const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000/v1").replace(
  /\/$/,
  "",
);

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...init?.headers,
    },
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as ErrorEnvelope;
    throw new Error(body.error?.message ?? `Request failed (${response.status})`);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export async function listConversations(): Promise<ConversationSummary[]> {
  const response = await request<{ conversations: ConversationSummary[] }>("/conversations");
  return response.conversations;
}

export function createConversation() {
  return request<{
    conversation_id: string;
    opener_message: Message | null;
    status: "ready" | "opener_failed";
  }>("/conversations", { method: "POST", body: "{}" });
}

export function getConversation(conversationId: string) {
  return request<{ conversation_id: string; messages: Message[]; has_more: boolean }>(
    `/conversations/${conversationId}`,
  );
}

export function sendTurn(conversationId: string, content: string) {
  return request<{
    user_message: Message;
    assistant_message: Message;
    turn_id: string;
    replayed: boolean;
  }>(`/conversations/${conversationId}/turn`, {
    method: "POST",
    headers: { "Idempotency-Key": crypto.randomUUID() },
    body: JSON.stringify({ content }),
  });
}

export async function getDecisionLog(turnId: string): Promise<DecisionEvent[]> {
  const response = await request<{ turn_id: string; events: DecisionEvent[] }>(
    `/decision-logs/${turnId}`,
  );
  return response.events;
}

export type TurnGroup = {
  turn_id: string;
  started_at: string;
  status: "pending" | "running" | "completed" | "failed";
  cold_start: boolean;
  message_preview: string | null;
  response_preview: string | null;
  duration_ms: number | null;
  total_tokens: number;
  has_errors: boolean;
  warnings: string[];
};

export async function listTurnGroups(conversationId: string, limit = 20): Promise<TurnGroup[]> {
  const params = new URLSearchParams({ conversation_id: conversationId, limit: String(limit) });
  const response = await request<{ groups: TurnGroup[] }>(`/decision-logs?${params}`);
  return response.groups;
}

export type TurnResult = {
  user_message: Message;
  assistant_message: Message;
  turn_id: string;
  replayed: boolean;
};

export type StreamHandlers = {
  onStatus?: (text: string) => void;
  onDelta?: (text: string) => void;
  onChart?: (chart: Chart) => void;
};

type StreamEvent =
  | { type: "status"; text: string }
  | { type: "delta"; text: string }
  | { type: "chart"; chart: Chart }
  | ({ type: "done" } & TurnResult)
  | { type: "error"; code: string; message: string; status: number };

// POST .../turn/stream: server-sent events over a fetch body (EventSource can't POST).
// Resolves with the saved turn; rejects with the honest error message from the server.
export async function streamTurn(
  conversationId: string,
  content: string,
  handlers: StreamHandlers,
): Promise<TurnResult> {
  const response = await fetch(`${API_URL}/conversations/${conversationId}/turn/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
      "Idempotency-Key": crypto.randomUUID(),
    },
    body: JSON.stringify({ content }),
  });
  if (!response.ok || !response.body) {
    const body = (await response.json().catch(() => ({}))) as ErrorEnvelope;
    throw new Error(body.error?.message ?? `Request failed (${response.status})`);
  }

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let boundary: number;
    while ((boundary = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const data = block
        .split("\n")
        .filter((line) => line.startsWith("data: "))
        .map((line) => line.slice(6))
        .join("\n");
      if (!data) continue;
      const event = JSON.parse(data) as StreamEvent;
      if (event.type === "status") handlers.onStatus?.(event.text);
      else if (event.type === "delta") handlers.onDelta?.(event.text);
      else if (event.type === "chart") handlers.onChart?.(event.chart);
      else if (event.type === "done") return event;
      else if (event.type === "error") throw new Error(event.message);
    }
  }
  throw new Error("The answer was cut off. Please try again.");
}

// GET /v1/glance (backend app/services/glance.py). Amounts are paise.
export type Glance = {
  as_of: string;
  safe_to_spend: {
    status: "ok" | "tight" | "over" | "no_income_yet";
    today_paise: number;
    rest_of_week_paise: number;
    rest_of_month_paise: number;
    days_left_in_month: number;
    set_aside_paise: number;
    set_aside_rule: string;
    left_over_paise: number;
    daily_pace_paise: number;
    note: string;
  };
  month: {
    label: string;
    income_paise: number;
    spent_paise: number;
    spent_today_paise: number;
    buckets: { key: string; label: string; spent_paise: number; typical_month_paise: number }[];
  };
  dues: {
    kind: "bill" | "card";
    name: string;
    amount_paise: number;
    due_date: string;
    days_until: number;
    minimum_paise: number | null;
  }[];
  goals: {
    goal_id: string;
    description: string;
    target_paise: number | null;
    progress_paise: number | null;
    target_date: string | null;
    needed_per_month_paise: number | null;
    status: "on_track" | "behind" | "done" | "no_target" | "no_date";
  }[];
  budget: {
    status: "proposed" | "active";
    days_left_in_month: number;
    total_budget_paise: number;
    lines: {
      envelope: string;
      label: string;
      budget_paise: number;
      spent_this_month_paise: number;
      used_pct: number;
      status: "ok" | "watch" | "over";
    }[];
    warnings: string[];
    notes: string[];
  };
  next_step: {
    key: string;
    title: string;
    status: "done" | "now" | "later" | "check";
    summary: string;
    why: string;
  } | null;
  insight: { kind: string; title: string; detail: string } | null;
  savings_paise: number;
  card_outstanding_paise: number;
  asks: Record<
    "safe_to_spend" | "month" | "next_step" | "budget" | "dues" | "goals" | "insight",
    string
  >;
};

export function getGlance(): Promise<Glance> {
  return request<Glance>("/glance");
}

// GET /v1/summary: today's note after 6pm India time, yesterday's before.
export type DaySummary = {
  day: string;
  label: "Today" | "Yesterday";
  text: string;
  source: "model" | "template";
};

export function getSummary(): Promise<DaySummary> {
  return request<DaySummary>("/summary");
}

// GET /v1/dashboard (backend app/services/dashboard.py). Amounts are paise.
export type DashboardItem = {
  name: string;
  amount_paise: number;
  day: string;
  kind: "made" | "planned";
  category: string | null;
};

export type Dashboard = {
  as_of: string;
  glance: Glance;
  week: { day: string; spent_paise: number }[];
  week_spent_paise: number;
  week_allowance_paise: number;
  month_spent_paise: number;
  month_budget_paise: number;
  pace: { day: number; spent_paise: number | null; ideal_paise: number }[];
  money: {
    savings_paise: number | null;
    card_owed_paise: number | null;
    card_available_paise: number | null;
    investments_paise: number | null;
    investments_basis: string;
    net_worth_paise: number | null;
    net_worth_basis: string;
    net_worth_covers: string[];
    net_worth_missing: string[];
  };
  big_expenses: DashboardItem[];
  recent: {
    transaction_id: string;
    name: string;
    amount_paise: number;
    occurred_at: string;
    category: string;
    channel: string | null;
  }[];
  savings: { target_paise: number; target_source: string; saved_this_month_paise: number };
  protection: { status: "ok" | "gaps" | "unknown"; summary: string; renewals: DashboardItem[] };
  coverage: { key: string; label: string; status: string; unlock: string | null }[];
};

export function getDashboard(): Promise<Dashboard> {
  return request<Dashboard>("/dashboard");
}

// The Transactions page (GET/POST/PATCH/DELETE /v1/transactions).
export type TransactionItem = {
  id: string;
  occurred_at: string;
  day: string;
  name: string;
  merchant: string | null;
  amount_paise: number; // negative for money out
  category: string;
  category_label: string;
  account_id: string;
  account_name: string;
  channel: string | null;
  counterparty: string | null;
  reference: string | null;
  note: string | null;
  origin: "imported" | "manual";
  excluded: boolean;
  edited: boolean;
  is_recurring: boolean;
};

export type TransactionDetail = TransactionItem & {
  description_raw: string;
  sources: { kind: string; sender: string | null; raw_text: string; received_at: string }[];
  rule_category: string | null;
};

export type CategoryOption = { key: string; label: string; group: string };

export type TransactionList = {
  month: string | null;
  months: string[];
  totals: {
    count: number;
    in_paise: number;
    out_paise: number;
    excluded_count: number;
    moves_count: number;
  };
  days: { day: string; in_paise: number; out_paise: number; items: TransactionItem[] }[];
  accounts: { id: string; name: string; kind: string }[];
  categories: CategoryOption[];
  truncated: boolean;
};

export type TransactionFilters = {
  month?: string | null;
  q?: string;
  category?: string;
  account_id?: string;
  direction?: "in" | "out" | "";
};

export function listTransactions(filters: TransactionFilters): Promise<TransactionList> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value) params.set(key, value);
  }
  const query = params.toString();
  return request<TransactionList>(`/transactions${query ? `?${query}` : ""}`);
}

export function getTransaction(id: string): Promise<TransactionDetail> {
  return request<TransactionDetail>(`/transactions/${id}`);
}

export type NewTransaction = {
  direction: "in" | "out";
  amount_paise: number;
  name: string;
  category: string;
  day: string;
  account_id?: string | null;
  note?: string | null;
};

export function addTransaction(entry: NewTransaction): Promise<TransactionDetail> {
  return request<TransactionDetail>("/transactions", {
    method: "POST",
    body: JSON.stringify(entry),
  });
}

export type TransactionEdit = {
  name?: string;
  category?: string;
  note?: string;
  excluded?: boolean;
  apply_to_merchant?: boolean;
  amount_paise?: number;
  direction?: "in" | "out";
  day?: string;
};

export function editTransaction(id: string, edit: TransactionEdit): Promise<TransactionDetail> {
  return request<TransactionDetail>(`/transactions/${id}`, {
    method: "PATCH",
    body: JSON.stringify(edit),
  });
}

export function deleteTransaction(id: string): Promise<void> {
  return request<void>(`/transactions/${id}`, { method: "DELETE" });
}

// GET /v1/analysis?months=3|6|12: every Analysis view, computed in code.
export type AnalysisMonth = {
  month: string;
  partial: boolean;
  income_paise: number | null;
  spending_paise: number | null;
  invested_paise: number | null;
  savings_rate: number | null;
  fixed_paise: number | null;
  flexible_paise: number | null;
  net_worth_paise: number | null;
  net_worth_covers: string[];
};

export type Analysis = {
  as_of: string;
  period: number;
  months: AnalysisMonth[];
  categories: {
    key: string;
    label: string;
    group: string;
    by_month: number[];
    total_paise: number;
    last_month_paise: number;
    previous_month_paise: number;
    change_paise: number;
  }[];
  merchants: {
    name: string;
    category_label: string;
    total_paise: number;
    count: number;
    average_paise: number;
  }[];
  recurring: {
    name: string;
    category_label: string;
    typical_paise: number;
    count: number;
    last_day: string;
    yearly_paise: number;
  }[];
  calendar: { day: string; spent_paise: number }[];
  weekdays: { weekday: number; label: string; average_paise: number }[];
  weekend_ratio: number | null;
  card: {
    statement_date: string;
    card_name: string;
    statement_paise: number;
    paid_paise: number;
    paid_status: "full" | "part" | "minimum" | "unpaid" | "pending";
    utilisation: number | null;
    interest_paise: number;
  }[];
  card_limit_paise: number | null;
  goals: {
    description: string;
    target_paise: number | null;
    saved_paise: number;
    needed_per_month_paise: number | null;
    recent_monthly_paise: number;
    target_date: string | null;
    status: string;
  }[];
  net_worth_parts: [string, number | null][];
  review: {
    month: string;
    income_paise: number;
    spending_paise: number;
    invested_paise: number;
    savings_rate: number | null;
    usual_savings_rate: number | null;
    usual_spending_paise: number | null;
    top_categories: { label: string; from_paise: number; to_paise: number }[];
    biggest_rise: { label: string; from_paise: number; to_paise: number } | null;
    biggest_fall: { label: string; from_paise: number; to_paise: number } | null;
    card_interest_paise: number;
    net_worth_change_paise: number | null;
    highlights: string[];
  } | null;
  bank_missing: boolean;
};

export function getAnalysis(months: 3 | 6 | 12): Promise<Analysis> {
  return request<Analysis>(`/analysis?months=${months}`);
}

// The Plan page (GET /v1/plan and its edits). Every edit returns the whole plan again.
export type GoalProgress = {
  goal_id: string;
  description: string;
  target_amount_paise: number | null;
  target_date: string | null;
  saved_paise: number;
  remaining_paise: number | null;
  months_left: number | null;
  needed_per_month_paise: number | null;
  recent_monthly_paise: number;
  status: "on_track" | "behind" | "done" | "no_target" | "no_date";
};

export type Plan = {
  as_of: string;
  budget: {
    status: "proposed" | "active";
    month: string;
    days_left_in_month: number;
    typical_income_paise: number;
    typical_fixed_costs_paise: number;
    savings_set_aside_paise: number;
    room_for_flexible_paise: number;
    total_budget_paise: number;
    lines: {
      envelope: string;
      label: string;
      budget_paise: number;
      typical_month_paise: number;
      spent_this_month_paise: number;
      used_pct: number;
      on_pace_for_paise: number | null;
      status: "ok" | "watch" | "over";
      source: "proposed" | "user";
    }[];
    warnings: string[];
    notes: string[];
  };
  savings: {
    monthly_target_paise: number;
    target_source: "user" | "suggested";
    typical_income_paise: number;
    saved_this_month_paise: number;
    typical_monthly_saving_paise: number;
    still_to_save_this_month_paise: number;
    goals_need_per_month_paise: number;
    target_covers_goals: boolean;
    notes: string[];
  };
  goals: GoalProgress[];
  finished_goals: GoalProgress[];
  priorities: {
    monthly_essentials_paise: number;
    liquid_savings_paise: number;
    months_covered: number;
    emergency_target_months: number;
    emergency_gap_paise: number;
    card_balance_carried_paise: number;
    monthly_investing_paise: number;
    monthly_savings_target_paise: number;
    steps: {
      key: string;
      title: string;
      status: "done" | "now" | "later" | "check";
      summary: string;
      why: string;
    }[];
    next_step: string | null;
  };
  protection: {
    assessment: { area: string; met: boolean | null; summary: string };
    policies: {
      id: string;
      kind: string;
      insurer: string;
      cover_paise: number;
      premium_paise: number | null;
      premium_frequency: string | null;
      renewal_date: string | null;
      employer_provided: boolean;
      nominee_set: boolean | null;
      covers: string[];
    }[];
    status: string;
    unlock: string | null;
  };
};

export function getPlan(): Promise<Plan> {
  return request<Plan>("/plan");
}

export function savePlanBudget(lines: { envelope: string; amount_paise: number }[]): Promise<Plan> {
  return request<Plan>("/plan/budget", { method: "PUT", body: JSON.stringify({ lines }) });
}

export function resetPlanBudget(): Promise<Plan> {
  return request<Plan>("/plan/budget", { method: "DELETE" });
}

export function savePlanSavingsTarget(amount_paise: number | null): Promise<Plan> {
  return request<Plan>("/plan/savings-target", {
    method: "PUT",
    body: JSON.stringify({ amount_paise }),
  });
}

export type GoalInput = {
  description?: string;
  target_paise?: number | null;
  target_date?: string | null;
  clear_target_date?: boolean;
  saved_paise?: number | null;
  status?: "active" | "completed" | "abandoned";
};

export function addPlanGoal(goal: GoalInput & { description: string }): Promise<Plan> {
  return request<Plan>("/plan/goals", { method: "POST", body: JSON.stringify(goal) });
}

export function editPlanGoal(goalId: string, edit: GoalInput): Promise<Plan> {
  return request<Plan>(`/plan/goals/${goalId}`, { method: "PATCH", body: JSON.stringify(edit) });
}

// GET /v1/wealth: investments and net worth.
export type Wealth = {
  as_of: string;
  months: string[];
  investments_status: "present" | "partial" | "told" | "none" | "missing";
  investments_unlock: string | null;
  told_estimate_paise: number | null;
  holdings: {
    id: string;
    name: string;
    asset_class: string;
    class_label: string;
    bucket: string;
    value_paise: number;
    invested_paise: number | null;
    gain_paise: number | null;
    gain_pct: number | null;
    as_of: string;
    source: string;
    goal: string | null;
    history: (number | null)[];
  }[];
  total_value_paise: number | null;
  total_invested_paise: number | null;
  total_gain_paise: number | null;
  cost_known_for_all: boolean;
  mix: { bucket: string; value_paise: number; share: number }[];
  equity_share: number | null;
  flows: { name: string; category: string; monthly_paise: number; months_seen: number }[];
  monthly_investing_paise: number | null;
  goal_links: { goal_id: string; description: string; holdings: string[]; holdings_value_paise: number }[];
  net_worth_paise: number | null;
  net_worth_basis: string;
  net_worth_parts: { key: string; label: string; value_paise: number | null; basis: string }[];
  net_worth_missing: string[];
  history: (AnalysisMonth & {
    bank_paise: number | null;
    investments_paise: number | null;
    cards_paise: number | null;
    loans_paise: number | null;
  })[];
};

export function getWealth(): Promise<Wealth> {
  return request<Wealth>("/wealth");
}

// GET /v1/protection: insurance against need, person by person.
export type PolicyCost = {
  id: string;
  kind: string;
  label: string;
  insurer: string;
  cover_paise: number;
  yearly_premium_paise: number | null;
  per_lakh_paise: number | null;
  covers: string[];
  employer_provided: boolean;
  mixed: boolean;
  nominee_set: boolean | null;
  renewal_date: string | null;
  maturity_date: string | null;
};

export type Protection = {
  as_of: string;
  status: string;
  unlock: string | null;
  met: boolean | null;
  summary: string;
  life: {
    needed: boolean;
    cover_paise: number | null;
    yearly_income_paise: number | null;
    multiple: number | null;
    need_paise: number | null;
    gap_paise: number | null;
    loans_paise: number | null;
    dependents: string[];
    summary: string;
  };
  people: {
    name: string;
    relation: string;
    age: number | null;
    dependent: boolean;
    own_paise: number;
    shared: boolean;
    employer_paise: number;
    status: "own" | "employer_only" | "none" | "unknown";
    note: string | null;
  }[];
  policies: PolicyCost[];
  gaps: { key: string; severity: "high" | "medium" | "low"; title: string; detail: string }[];
  yearly_premiums_paise: number | null;
  renewals: PolicyCost[];
  told_no_health: boolean;
  guides: string[];
};

export function getProtection(): Promise<Protection> {
  return request<Protection>("/protection");
}
