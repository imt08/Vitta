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
