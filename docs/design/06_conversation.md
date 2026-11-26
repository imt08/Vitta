# 06 — Conversation flow

*Last updated: 2026-05-24*

How chat turns work end-to-end at the conversation level. Where the agent's per-turn behavior (in [03_agent.md](03_agent.md)) is the *what*, this doc covers the *when* and *how it's stitched into a session*.

## Purpose

- Define how a conversation begins (Flow 0: the proactive opener) and how it continues (Flow 1–4 turns).
- Lock in how progressive disclosure is enforced — the agent's substance/style alone isn't enough; the conversation shell has to support it.
- Specify the structural pieces the frontend renders and the API exposes.

## Interface

- **API:** `POST /conversations` (start) → `POST /conversations/{id}/turn` (per message).
- **Frontend:** renders a single chat thread with messages, an input box, and (for dev) an inspector panel.
- **Agent (from [03_agent.md](03_agent.md))** is invoked from `turn` — including the special cold-start invocation.

---

## Conversation states

A conversation moves through three states:

1. **Created** — row exists, no messages yet. Brief: usually transient.
2. **Cold-started** — the agent's Flow 0 opener has been generated and shown to the user; no user message yet.
3. **Active** — at least one user message has been exchanged.

Most v0 logic doesn't care about the distinction between 2 and 3; the agent's `classify_turn` node is the only place it matters.

A user can have multiple conversations. The default is to **start a new conversation per session** (or per "topic" — first user message determines), but for v0 simplicity we'll likely have a single ongoing conversation that the user comes back to. Decision deferred to [09_frontend.md](09_frontend.md).

---

## The cold-start (Flow 0)

The single most product-defining moment in v0. Mechanics:

1. **Trigger:** user lands on the chat page; backend sees this conversation has no messages.
2. **Agent invoked** with `cold_start: true`.
3. **Agent runs:** `classify_turn` → cold-start subpath → `retrieve_context` (fetches recent transactions, computes/retrieves spending overview) → `plan_tools` (calls `analyze_spending` if not already done) → `synthesize_response` (constrained to ≤2 observations, ends with open invitation).
4. **Message persisted** with `role = "assistant"` and a metadata flag `cold_start: true`.
5. **Frontend renders** the opener as the first message. User can type a reply or pull on one of the observations.

### Constraints on the opener

The opener has stricter shape rules than a regular response, because it sets the tone for the whole session:

- **At most 2 observations.** Three feels like homework.
- **Specific numbers, real merchants.** *"₹8K on food delivery"*, not *"a lot on food delivery"*.
- **At least one observation should be non-obvious.** A pie-chart finding ("you spent most on food") fails. A pattern finding ("food delivery is 3x on weekends") passes.
- **Ends with an open invitation, not a directive.** *"Want to start with either, or is there something else on your mind?"* — never *"Let me tell you about your spending."*
- **No questions about goals or commitments.** The opener doesn't probe; it observes. Goals come up naturally as the user engages.

### What if there's nothing interesting to say?

Edge case: a brand-new user with hyper-bland mock data (unlikely given the [02_mock_data.md](02_mock_data.md) profile design, but possible in v0.5+ with weird real data). The agent should fall back gracefully:

> *"I've taken a quick look at your last few months — nothing jumped out as unusual, things look fairly steady. What's on your mind?"*

This is acceptable, honest, and avoids the trap of *manufacturing* an insight that isn't real.

---

## Turn shape (Flow 1–4)

A regular turn (after cold-start) follows the agent flow in [03_agent.md](03_agent.md). The conversation layer adds these guarantees:

1. **Persistence is durable and staged.** The user message and `AgentTurn` are committed before the agent runs. The database transaction is not held open across LLM or Qdrant calls. Success commits the assistant response and marks the turn completed; failure keeps the user message visible and marks the turn failed.
2. **One turn = one decision log group.** All `AgentDecisionLog` rows for a turn share a `message_id` (the user's incoming message). [07_observability.md](07_observability.md) details the shape.
3. **No partial responses surfaced.** V0 doesn't stream. The user sees a "thinking…" indicator until the agent's full response is ready.

---

## Progressive disclosure as a conversation pattern

[product.md](../product.md)'s "brief by default, depth on pull" plays out at three levels:

### 1. Response level (per turn)

The agent's response itself is one paragraph + one offered next step. The agent's system prompt enforces this. See [03_agent.md](03_agent.md).

### 2. Conversation level (across turns)

The user pulls; the agent gives more. Pulling can be:
- **Explicit follow-up** (*"yes, break it down by week"*) — agent fulfills with depth.
- **Implicit pull** (*"hmm"*, *"interesting"*, *"and?"*) — agent offers one more specific thing, not a dump.
- **Topic change** — agent drops the current depth-thread and follows.

The agent should be able to detect a topic change vs. a continuation; if uncertain, ask a one-line clarifier.

### 3. Visual / UI level

In v0, this means **no charts, no tables, no bullet lists in default responses.** Depth-on-pull responses *may* use a short list of structured items (e.g., "Top 3 categories last month: 1. ..., 2. ..., 3. ...") but no more than that. Inline charts arrive in v0.5; see [09_frontend.md](09_frontend.md).

---

## What gets persisted per turn

For each user turn, by the time `POST /conversations/{id}/turn` returns:

1. **User `Message` row** written (role=user, content=their input).
2. **`AgentDecisionLog` rows** written for each agent node ran.
3. **`Memory` row(s)** written if `maybe_extract_memory` produced any.
4. **`Goal` row(s)** written/updated if a goal was mentioned and extracted.
5. **Assistant `Message` row** written (role=assistant, content=the response).
6. **`Conversation.last_message_at`** updated.

These writes use short staged transactions rather than one long transaction around the entire agent run. The initial user message + `AgentTurn` are one commit; decision events are appended as the graph progresses; final memories/goals, assistant message, and completed status are committed at the end. A failed turn remains inspectable and retryable via its idempotency key.

---

## What gets NOT persisted

- **Intermediate LLM calls.** Internal LLM call contents are *summarized* in the decision log (input length, output preview) but not stored verbatim. Storing every prompt/response would balloon storage and isn't useful in v0.
- **Tool input/output blobs.** Decision log captures *what was called and a summary* — full data lives in Postgres already; no need to duplicate.
- **"Thinking trace" surfaced to user.** No chain-of-thought leakage. The dev inspector sees structured decision logs; the user sees the final message only.

---

## Conversation history bounds

For v0, conversation history loaded into the agent's context per turn:

- **Last 20 messages** of the current conversation (or fewer if conversation is shorter).
- **Active goals** (always, regardless of history length).
- **Top-5 relevant memories** (via semantic retrieval — see [04_memory.md](04_memory.md)).

20 messages is generous for v0. Trigger to revisit: latency or cost concerns. Long-conversation summarization is out of scope for v0.

**Cross-conversation history is *not* loaded automatically.** Memory + Goals are how cross-conversation continuity is achieved — those are user-scoped, not conversation-scoped.

---

## Concurrency and idempotency

- **One in-flight turn per conversation.** If the user submits a new message while the previous turn is still running, the frontend should disable the input. Backend should reject double-submits with a 409.
- **Idempotency keys on `POST /turn`.** Frontend sends a UUID per submit attempt. Backend dedupes — if the same key arrives twice, return the cached result of the first.

These are basic but worth being explicit about; "user double-clicks send" is a real failure mode that produces ghost turns without protection.

---

## Conversation titles

Optional but valuable for UX:
- When a conversation crosses a "topical milestone" (e.g., the user asked their first concrete question), the agent generates a short title — *"AirPods affordability check"* / *"Weekend food spending"*.
- Title generation is a cheap LLM call run async (or piggybacked on the same turn).
- Title shown in the conversation list (if we build one).

Deferred to v0 polish — if there's only one conversation per user in v0, titles don't matter yet.

---

## Open questions

- **Single conversation per user, or many?** Single is simpler. Many feels more "chat-app." V0 will start single; revisit if conversations grow long enough to want separation.
- **Should the cold-start opener be regenerated on each page refresh?** No — it's a `Message` row, stored, surfaced like any other message. Refresh just re-renders.
- **How to handle a cold-start that fails (LLM error)?** Conversation is created in state "cold-start failed"; on next page load, retry. User sees a loading indicator, then either the opener or a graceful fallback message.
- **What about a "memory check-in" — the user asking *"what do you remember about me?"*** Probably handled by routing intent to a dedicated path in the agent that calls `search_memories` exhaustively and reports. Treat as a v0 nice-to-have, not core.

---

## Non-goals

- **No multi-user / shared conversations.** Each conversation belongs to one user.
- **No conversation branching / threading.** Single linear thread.
- **No streaming responses in v0.** Polish for v0.5.
- **No voice input / output.** Text only.
- **No notifications between sessions.** Reactive only (Flow 0 fires on session start, not as a push).
