"use client";

import { FormEvent, KeyboardEvent, useEffect, useRef, useState } from "react";

import { Inspector } from "@/components/inspector";
import { MoneyChart } from "@/components/money-chart";
import {
  Chart,
  createConversation,
  getConversation,
  listConversations,
  Message,
  messageChart,
  streamTurn,
} from "@/lib/api";

const STORAGE_KEY = "vitta.conversation-id";

function formatTime(value: string) {
  return new Intl.DateTimeFormat("en-IN", {
    hour: "numeric",
    minute: "2-digit",
  }).format(new Date(value));
}

type Opened = { id: string; messages: Message[]; notice: string | null };

// The conversation to show: the one remembered in this browser, else the latest one, else a
// new one (which comes with Vitta's opening message).
async function openConversation(): Promise<Opened> {
  const stored = window.localStorage.getItem(STORAGE_KEY);
  if (stored) {
    try {
      const detail = await getConversation(stored);
      return { id: stored, messages: detail.messages, notice: null };
    } catch {
      window.localStorage.removeItem(STORAGE_KEY);
    }
  }
  const existing = await listConversations();
  if (existing.length > 0) {
    const id = existing[0].conversation_id;
    const detail = await getConversation(id);
    return { id, messages: detail.messages, notice: null };
  }
  const created = await createConversation();
  return {
    id: created.conversation_id,
    messages: created.opener_message ? [created.opener_message] : [],
    notice: created.opener_message
      ? null
      : "I couldn’t prepare your opening insight. You can still ask me anything.",
  };
}

type ChatShellProps = {
  // Inside the "Ask Vitta" drawer on a wide screen: no page chrome, a close button instead.
  embedded?: boolean;
  // A question to send as soon as the conversation is ready (a tap on a dashboard widget).
  initialAsk?: string | null;
  onClose?: () => void;
};

export function ChatShell({ embedded = false, initialAsk = null, onClose }: ChatShellProps) {
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [loading, setLoading] = useState(true);
  const [thinking, setThinking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [latestTurnId, setLatestTurnId] = useState<string | null>(null);
  // The reply while it's being written: what Vitta is doing, the text so far, and the chart.
  const [live, setLive] = useState<{ status: string; text: string; chart: Chart | null }>({
    status: "",
    text: "",
    chart: null,
  });
  const bottomRef = useRef<HTMLDivElement>(null);
  // undefined: not read from the URL yet; null: nothing to ask.
  const pendingAsk = useRef<string | null | undefined>(undefined);
  const opening = useRef<Promise<Opened> | null>(null);

  async function send(content: string, conversationId: string) {
    const optimistic: Message = {
      id: crypto.randomUUID(),
      role: "user",
      content,
      created_at: new Date().toISOString(),
      metadata: { optimistic: true },
    };
    setDraft("");
    setError(null);
    setThinking(true);
    setLive({ status: "", text: "", chart: null });
    setMessages((current) => [...current, optimistic]);

    try {
      const result = await streamTurn(conversationId, content, {
        onStatus: (status) => setLive((current) => ({ ...current, status })),
        onDelta: (text) => setLive((current) => ({ ...current, text: current.text + text })),
        onChart: (chart) => setLive((current) => ({ ...current, chart })),
      });
      setMessages((current) => [
        ...current.filter((message) => message.id !== optimistic.id),
        result.user_message,
        result.assistant_message,
      ]);
      setLatestTurnId(result.turn_id);
    } catch (caught) {
      setMessages((current) => current.filter((message) => message.id !== optimistic.id));
      setDraft(content);
      setError(caught instanceof Error ? caught.message : "That turn didn’t complete.");
    } finally {
      setThinking(false);
      setLive({ status: "", text: "", chart: null });
    }
  }

  useEffect(() => {
    let cancelled = false;
    // React runs this effect twice in development (mount, unmount, mount). Both runs share one
    // opening request and one carried-over question through refs, so the conversation is
    // created once and the question is sent once, by whichever run is still mounted.
    if (pendingAsk.current === undefined) {
      // A question from a dashboard widget: passed in by the drawer, or carried over to the
      // chat page as /chat?ask=... and removed from the address bar so a reload doesn't ask
      // it twice.
      const fromUrl = embedded
        ? null
        : new URLSearchParams(window.location.search).get("ask")?.trim() || null;
      if (fromUrl) window.history.replaceState(null, "", "/chat");
      pendingAsk.current = initialAsk?.trim() || fromUrl;
    }
    opening.current ??= openConversation();

    async function initialise() {
      let id: string | null = null;
      try {
        const opened = await opening.current!;
        if (cancelled) return;
        id = opened.id;
        window.localStorage.setItem(STORAGE_KEY, id);
        setConversationId(id);
        setMessages(opened.messages);
        if (opened.notice) setError(opened.notice);
      } catch (caught) {
        if (!cancelled) {
          setError(caught instanceof Error ? caught.message : "Couldn’t reach the finance API.");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
      const ask = pendingAsk.current;
      if (!cancelled && id && ask) {
        pendingAsk.current = null;
        void send(ask, id);
      }
    }

    void initialise();
    return () => {
      cancelled = true;
    };
    // Runs once per mount; the drawer remounts this component for each new question.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, thinking, live.text, live.chart]);

  async function submit(event?: FormEvent) {
    event?.preventDefault();
    const content = draft.trim();
    if (!content || !conversationId || thinking) return;
    await send(content, conversationId);
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void submit();
    }
  }

  return (
    <div className={embedded ? "chat-embedded" : "chat-page"}>
      <header className="chat-bar">
        <h1>{embedded ? "Ask Vitta" : "Chat"}</h1>
        {embedded ? (
          <button type="button" className="chat-close" onClick={onClose} aria-label="Close chat">
            ×
          </button>
        ) : (
          <button
            className={`inspector-button ${inspectorOpen ? "active" : ""}`}
            type="button"
            onClick={() => setInspectorOpen((open) => !open)}
            aria-expanded={inspectorOpen}
          >
            <span className="inspect-icon" aria-hidden="true">⌁</span>
            <span className="inspect-label">How this answer was made</span>
          </button>
        )}
      </header>

      <div className={`workspace ${inspectorOpen && !embedded ? "with-inspector" : ""}`}>
        <section className="chat-panel" aria-label="Financial companion chat">

          <div className="message-list" aria-live="polite">
            {loading ? (
              <div className="loading-card">
                <span className="thinking-dots"><i /><i /><i /></span>
                Looking across your recent finances…
              </div>
            ) : null}

            {!loading && messages.length === 0 ? (
              <div className="empty-state">
                <p>No conversation yet.</p>
                <span>Try “Where did my money go last month?”</span>
              </div>
            ) : null}

            {messages.map((message) => (
              <article className={`message ${message.role}`} key={message.id}>
                {message.role === "assistant" ? (
                  <div className="assistant-avatar" aria-hidden="true">V</div>
                ) : null}
                <div className="message-content">
                  <div className="message-meta">
                    {message.role === "assistant" ? "Vitta" : "You"}
                    <time dateTime={message.created_at}>{formatTime(message.created_at)}</time>
                  </div>
                  <p>{message.content}</p>
                  {(() => {
                    const chart = message.role === "assistant" ? messageChart(message) : null;
                    return chart ? <MoneyChart chart={chart} /> : null;
                  })()}
                </div>
              </article>
            ))}

            {thinking && live.text ? (
              <article className="message assistant streaming">
                <div className="assistant-avatar" aria-hidden="true">V</div>
                <div className="message-content">
                  <div className="message-meta">Vitta</div>
                  <p>
                    {live.text}
                    <span className="stream-caret" aria-hidden="true" />
                  </p>
                  {live.chart ? <MoneyChart chart={live.chart} /> : null}
                </div>
              </article>
            ) : null}

            {thinking && !live.text ? (
              <article className="message assistant thinking-message">
                <div className="assistant-avatar" aria-hidden="true">V</div>
                <div className="message-content">
                  <div className="message-meta">Vitta</div>
                  <span className="thinking-row">
                    <span className="thinking-dots" aria-hidden="true"><i /><i /><i /></span>
                    <span className="thinking-status" aria-live="polite">
                      {live.status ? `${live.status}…` : "Thinking…"}
                    </span>
                  </span>
                </div>
              </article>
            ) : null}
            <div ref={bottomRef} />
          </div>

          <div className="composer-wrap">
            {error ? <div className="error-banner" role="alert">{error}</div> : null}
            <form className="composer" onSubmit={submit}>
              <textarea
                aria-label="Message Vitta"
                placeholder="What’s on your mind?"
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={handleKeyDown}
                disabled={loading || thinking || !conversationId}
                rows={1}
              />
              <button type="submit" disabled={!draft.trim() || thinking || !conversationId}>
                <span className="send-label">Send</span>
                <span aria-hidden="true">↑</span>
              </button>
            </form>
            <p className="composer-hint">Enter to send · Shift + Enter for a new line</p>
          </div>
        </section>

        {inspectorOpen && !embedded ? (
          <Inspector
            conversationId={conversationId}
            latestTurnId={latestTurnId}
            onClose={() => setInspectorOpen(false)}
          />
        ) : null}
      </div>
    </div>
  );
}
