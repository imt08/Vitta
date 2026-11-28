"use client";

import { useEffect, useState } from "react";

import { DecisionEvent, getDecisionLog, listTurnGroups, TurnGroup } from "@/lib/api";

type Props = {
  conversationId: string | null;
  // The turn the user just sent. When it changes, the list reloads and the trace jumps to it.
  latestTurnId: string | null;
  onClose: () => void;
};

type Loaded<T> = { key: string; value: T } | { key: string; error: string };

function eventLabel(kind: string) {
  return kind.replaceAll("_", " ");
}

function formatTime(value: string) {
  return new Intl.DateTimeFormat("en-IN", { hour: "numeric", minute: "2-digit" }).format(
    new Date(value),
  );
}

function turnTitle(turn: TurnGroup) {
  if (turn.cold_start) return "Opening insight";
  return turn.message_preview ?? "(no message)";
}

function errorText(caught: unknown) {
  return caught instanceof Error ? caught.message : "Couldn’t load this.";
}

export function Inspector({ conversationId, latestTurnId, onClose }: Props) {
  const [turns, setTurns] = useState<Loaded<TurnGroup[]> | null>(null);
  // A turn the user clicked, remembered only until the next message is sent.
  const [picked, setPicked] = useState<{ turnId: string; latest: string | null } | null>(null);
  const [trace, setTrace] = useState<Loaded<DecisionEvent[]> | null>(null);

  const listKey = `${conversationId}:${latestTurnId}`;
  useEffect(() => {
    if (!conversationId) return;
    let cancelled = false;
    listTurnGroups(conversationId)
      .then((value) => !cancelled && setTurns({ key: listKey, value }))
      .catch((caught) => !cancelled && setTurns({ key: listKey, error: errorText(caught) }));
    return () => {
      cancelled = true;
    };
  }, [conversationId, listKey]);

  const turnList = turns && "value" in turns ? turns.value : [];
  const selected =
    picked && picked.latest === latestTurnId
      ? picked.turnId
      : (latestTurnId ?? turnList[0]?.turn_id ?? null);

  useEffect(() => {
    if (!selected) return;
    let cancelled = false;
    getDecisionLog(selected)
      .then((value) => !cancelled && setTrace({ key: selected, value }))
      .catch((caught) => !cancelled && setTrace({ key: selected, error: errorText(caught) }));
    return () => {
      cancelled = true;
    };
  }, [selected]);

  const listLoading = conversationId !== null && turns?.key !== listKey && turnList.length === 0;
  const traceReady = trace !== null && trace.key === selected;
  const events = traceReady && "value" in trace ? trace.value : [];

  return (
    <aside className="inspector-panel" aria-label="Decision log inspector">
      <div className="inspector-heading">
        <div>
          <p className="eyebrow">Decision trace</p>
          <h2>How Vitta answered</h2>
        </div>
        <button type="button" onClick={onClose} aria-label="Close inspector">
          ×
        </button>
      </div>
      <p className="inspector-copy">
        Structured actions and evidence for each turn. Private reasoning is never shown.
      </p>

      <h3 className="inspector-subheading">Turns</h3>
      {listLoading ? <p className="trace-placeholder">Loading turns…</p> : null}
      {turns && "error" in turns ? <p className="trace-placeholder">{turns.error}</p> : null}
      {!listLoading && turns && "value" in turns && turnList.length === 0 ? (
        <p className="trace-placeholder">No turns yet.</p>
      ) : null}
      <ul className="turn-list">
        {turnList.map((turn) => (
          <li key={turn.turn_id}>
            <button
              type="button"
              className={`turn-item ${turn.turn_id === selected ? "selected" : ""} ${
                turn.has_errors ? "failed" : ""
              }`}
              aria-pressed={turn.turn_id === selected}
              onClick={() => setPicked({ turnId: turn.turn_id, latest: latestTurnId })}
            >
              <span className="turn-title">{turnTitle(turn)}</span>
              <span className="turn-meta">
                <time dateTime={turn.started_at}>{formatTime(turn.started_at)}</time>
                {turn.duration_ms !== null ? (
                  <span>{(turn.duration_ms / 1000).toFixed(1)} s</span>
                ) : null}
                {turn.total_tokens > 0 ? (
                  <span>{turn.total_tokens.toLocaleString("en-IN")} tokens</span>
                ) : null}
                {turn.has_errors ? (
                  <span className="turn-badge error">
                    {turn.status === "failed" ? "failed" : "error"}
                  </span>
                ) : null}
                {turn.warnings.map((warning) => (
                  <span className="turn-badge warning" key={warning}>
                    {eventLabel(warning)}
                  </span>
                ))}
              </span>
            </button>
          </li>
        ))}
      </ul>

      <h3 className="inspector-subheading">Timeline</h3>
      {selected && !traceReady ? <p className="trace-placeholder">Loading trace…</p> : null}
      {traceReady && "error" in trace ? <p className="trace-placeholder">{trace.error}</p> : null}
      {!selected ? (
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
  );
}
