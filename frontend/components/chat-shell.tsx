"use client";

import Link from "next/link";
import { FormEvent, KeyboardEvent, useEffect, useRef, useState } from "react";

import {
  createConversation,
  DecisionEvent,
  getConversation,
  getDecisionLog,
  listConversations,
  Message,
  sendTurn,
} from "@/lib/api";

const STORAGE_KEY = "vitta.conversation-id";

function formatTime(value: string) {
  return new Intl.DateTimeFormat("en-IN", {
    hour: "numeric",
    minute: "2-digit",
  }).format(new Date(value));
}

function eventLabel(kind: string) {
  return kind.replaceAll("_", " ");
}

export function ChatShell() {
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [loading, setLoading] = useState(true);
  const [thinking, setThinking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [events, setEvents] = useState<DecisionEvent[]>([]);
  const [loadingEvents, setLoadingEvents] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let cancelled = false;

    async function initialise() {
      try {
        const stored = window.localStorage.getItem(STORAGE_KEY);
        if (stored) {
          try {
            const detail = await getConversation(stored);
            if (!cancelled) {
              setConversationId(stored);
              setMessages(detail.messages);
              return;
            }
          } catch {
            window.localStorage.removeItem(STORAGE_KEY);
          }
        }

        const existing = await listConversations();
        if (existing.length > 0) {
          const id = existing[0].conversation_id;
          const detail = await getConversation(id);
          if (!cancelled) {
            window.localStorage.setItem(STORAGE_KEY, id);
            setConversationId(id);
            setMessages(detail.messages);
          }
          return;
        }

        const created = await createConversation();
        if (!cancelled) {
          window.localStorage.setItem(STORAGE_KEY, created.conversation_id);
          setConversationId(created.conversation_id);
          setMessages(created.opener_message ? [created.opener_message] : []);
          if (!created.opener_message) {
            setError("I couldn’t prepare your opening insight. You can still ask me anything.");
          }
        }
      } catch (caught) {
        if (!cancelled) {
          setError(caught instanceof Error ? caught.message : "Couldn’t reach the finance API.");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    void initialise();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, thinking]);

  async function submit(event?: FormEvent) {
    event?.preventDefault();
    const content = draft.trim();
    if (!content || !conversationId || thinking) return;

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
    setMessages((current) => [...current, optimistic]);

    try {
      const result = await sendTurn(conversationId, content);
      setMessages((current) => [
        ...current.filter((message) => message.id !== optimistic.id),
        result.user_message,
        result.assistant_message,
      ]);
      setLoadingEvents(true);
      try {
        setEvents(await getDecisionLog(result.turn_id));
      } finally {
        setLoadingEvents(false);
      }
    } catch (caught) {
      setMessages((current) => current.filter((message) => message.id !== optimistic.id));
      setDraft(content);
      setError(caught instanceof Error ? caught.message : "That turn didn’t complete.");
    } finally {
      setThinking(false);
    }
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void submit();
    }
  }

  return (
    <main className="app-shell">
      <header className="app-header">
        <Link href="/" className="app-brand" aria-label="Vitta home">
          <span className="brand-mark small" aria-hidden="true">V</span>
          <span>Vitta</span>
        </Link>
        <div className="header-status">
          <span className="status-dot" /> Demo finances
        </div>
        <button
          className={`inspector-button ${inspectorOpen ? "active" : ""}`}
          type="button"
          onClick={() => setInspectorOpen((open) => !open)}
          aria-expanded={inspectorOpen}
        >
          <span className="inspect-icon" aria-hidden="true">⌁</span>
          How this answer was made
        </button>
      </header>

      <div className={`workspace ${inspectorOpen ? "with-inspector" : ""}`}>
        <section className="chat-panel" aria-label="Financial companion chat">
          <div className="chat-heading">
            <p className="eyebrow">Your money space</p>
            <h1>Good to see you.</h1>
            <p>Ask plainly. We’ll work through one thing at a time.</p>
          </div>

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
                </div>
              </article>
            ))}

            {thinking ? (
              <article className="message assistant thinking-message">
                <div className="assistant-avatar" aria-hidden="true">V</div>
                <div className="message-content">
                  <div className="message-meta">Vitta</div>
                  <span className="thinking-dots" aria-label="Vitta is thinking"><i /><i /><i /></span>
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

        {inspectorOpen ? (
          <aside className="inspector-panel" aria-label="Decision log inspector">
            <div className="inspector-heading">
              <div>
                <p className="eyebrow">Decision trace</p>
                <h2>How Vitta answered</h2>
              </div>
              <button type="button" onClick={() => setInspectorOpen(false)} aria-label="Close inspector">×</button>
            </div>
            <p className="inspector-copy">
              Structured actions and evidence from the latest turn. Private reasoning is never shown.
            </p>
            {loadingEvents ? <p className="trace-placeholder">Loading trace…</p> : null}
            {!loadingEvents && events.length === 0 ? (
              <p className="trace-placeholder">Send a message to see its decision trace.</p>
            ) : null}
            <ol className="event-list">
              {events.map((event, index) => (
                <li key={event.id}>
                  <div className="event-rail">
                    <span>{index + 1}</span>
                  </div>
                  <details className={`event-card event-${event.event_kind}`}>
                    <summary>
                      <span>{eventLabel(event.event_kind)}</span>
                      {event.duration_ms !== null ? <time>{event.duration_ms} ms</time> : null}
                    </summary>
                    <p className="event-node">{event.node}</p>
                    <pre>{JSON.stringify(event.payload, null, 2)}</pre>
                  </details>
                </li>
              ))}
            </ol>
          </aside>
        ) : null}
      </div>
    </main>
  );
}
