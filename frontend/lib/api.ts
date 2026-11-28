export type Message = {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  created_at: string;
  metadata: Record<string, unknown>;
};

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
