# 03 — Agent

*Last updated: 2026-05-24*

The brain of the system. A LangGraph state machine that handles each chat turn — parses intent, retrieves context, decides which tools to call, synthesizes a response that meets the substance + style + brevity constraints from [product.md](../product.md).

## Purpose

- Handle Flow 0 (proactive opener), Flow 2 ("can I afford this?"), Flow 3 ("where did my money go?"), Flow 4 (cross-session memory) — all five user-facing v0 flows.
- Apply the tonal stance (analytical-but-warm), the substance trio (reassure + honest + goal-grounded), and progressive disclosure (brief by default, depth on pull) in every response.
- Emit a structured decision log per turn for Flow 5.

## Interface

- **Input:** `(user_id, conversation_id, user_message_or_cold_start_trigger)`
- **Output:** `(assistant_message, decision_log_id)` — the response text plus a reference to the decision log written during this turn.
- **Side effects:**
  - Reads from Postgres (transactions, goals, bills, prior messages) and Qdrant (memories) via tools.
  - Writes new memories to Postgres + Qdrant when warranted.
  - Writes `AgentDecisionLog` rows for every node in the turn.

The agent is invoked synchronously per turn; the API holds the request open until the agent completes. (Streaming is a v0.5+ polish.)

---

## Why LangGraph

Two real reasons, with honest tradeoffs:

1. **Industry-standard for agentic systems.** Matches [product.md](../product.md)'s stance: "stack mirrors industry-standard tools." Interviewers and reviewers will recognize it.
2. **Explicit graph = explicit decision log.** Every node transition is a logging opportunity, which is exactly what Flow 5 (dev inspector) needs. Less abstraction work than rolling our own.

**What we trade off:** LangGraph is heavier than a simple loop. For v0 we're only using a fraction of its features (no parallel branches, no human-in-the-loop, no checkpointing beyond what we need). We'll feel like we're not using all of it. That's fine — using a familiar industrial tool for a simple use case is the right move for portfolio + iteration.

---

## State machine

The agent is a LangGraph graph with these nodes. Linear by default; some nodes can be skipped depending on the turn.

```
[ENTRY]
   ↓
classify_turn ──→ (cold_start | user_message)
   ↓
parse_intent  ──→ (affordability | review | goal_mention | general)
   ↓
retrieve_context
   ↓
plan_tools
   ↓
execute_tools  ←──(may loop if more tools needed)
   ↓
maybe_extract_memory
   ↓
synthesize_response
   ↓
[EXIT]
```

### Node responsibilities

**`classify_turn`**
- Is this a cold-start (no user message yet, first message of a new conversation)? → Flow 0 opener path.
- Otherwise, regular user-message path.
- Cheap: no LLM call; just looks at the conversation state.

**`parse_intent`**
- LLM call (fast model — see "Model choices" below).
- Outputs a structured intent: `affordability_check` / `spending_review` / `goal_mention` / `general_question` / `clarification`.
- This is *light* — the response synthesis later will do the heavy lifting. The intent here just helps `plan_tools` decide what to fetch.
- For cold-start: intent is implicitly "Flow 0 opener" — skip this node, go straight to retrieve_context.

**`retrieve_context`**
- No LLM call. Pure data fetch.
- For all turns: recent messages in this conversation, active goals, top-N relevant memories (semantic search via Qdrant on the user's input).
- For cold-start: skip messages; retrieve recent transactions and pre-computed (or freshly computed) spending overview.

**`plan_tools`**
- LLM call (heavy model).
- Decides which tools to call given the intent + retrieved context.
- Output: structured list of tool calls. Could be empty if the question is answerable from already-retrieved context.

**`execute_tools`**
- No LLM call (per call). Just dispatches to tool functions.
- Tools defined in [05_tools.md](05_tools.md).
- After execution, can loop back to `plan_tools` if the agent needs more (capped at 2 loops in v0 to prevent runaway). In practice we expect 0–2 tool calls per turn.

**`maybe_extract_memory`**
- LLM call (fast model).
- Decides whether anything in the current user message is worth durably remembering (goal, commitment, preference, important context).
- Writes new memories to Postgres + Qdrant if so. See [04_memory.md](04_memory.md).
- Skipped for cold-start (no user input yet).

**`synthesize_response`**
- LLM call (heavy model).
- Generates the final user-facing message.
- Receives: original user message, intent, retrieved context, tool results, system prompt encoding tonal stance + substance + brevity.
- Output is the assistant message, single paragraph by default per progressive disclosure.

---

## Model choices

Two tiers:

- **Heavy model** (planning, response synthesis): the best OpenAI reasoning model available. As of mid-2026 that's GPT-5.5 or its successor; pick at implementation time.
- **Fast model** (intent classification, memory extraction): a smaller/faster OpenAI model. These nodes don't need deep reasoning.

**Configuration, not hardcoded.** The model name comes from env vars, not literals. This makes A/B testing model choices trivial — no code change required.

The LLM provider abstraction is thin: a single `LLMClient` interface with `complete(prompt, model=...)` and `embed(text)`. OpenAI is the only provider for v0; the abstraction exists so v0.5+ can experiment without refactoring.

---

## System prompt

The system prompt is the agent's voice. It encodes:
- Who the agent is and who it serves (avoidant Indian professional)
- The substance trio (reassure + honest + goal-grounded)
- The style target (analytical-but-warm, thoughtful friend who's good with money)
- Progressive disclosure rules (one paragraph, one offered next step, no bullets in defaults)
- Hard rules (never make up numbers; always cite the tool that produced the number; flag uncertainty rather than confidently fabricate; never give specific investment advice; never assume the user knows finance jargon)

**The system prompt is a file, not a string literal in code.** Versioned in the repo. Iterating on the prompt is a frequent activity in v0; making it editable without a code change matters.

Specific prompt content is drafted during implementation, not in this design doc. The doc names the *constraints* the prompt must encode; the prompt itself is a working artifact.

---

## Decision logging

Every node call writes one or more `AgentDecisionLog` rows. The fields:

- `node` — which node ran
- `event_kind` — a stable structured name such as `turn_start`, `intent_classified`, `tool_call`, `memory_read`, `memory_write`, or `turn_end`
- `payload` — the relevant inputs/outputs (LLM input length, LLM output preview, tool name + args + result summary, memory IDs read or written)
- `duration_ms` — wall-clock time

See [07_observability.md](07_observability.md) for shape details and inspector UI.

**Logging is not async/best-effort in v0.** It runs inline with the turn. If logging fails, the turn fails. We want to know about logging gaps loudly. Performance cost is acceptable for v0.

---

## Cold-start (Flow 0) special case

Flow 0 needs the agent to **speak first**, with an analytical observation grounded in the user's seeded data, *before* the user has typed anything.

Implementation:
- On new-conversation creation (or on first chat-page load for a never-conversed user), the API triggers the agent with a special `cold_start: true` input.
- `classify_turn` routes to a cold-start subpath.
- `retrieve_context` fetches recent transactions, active goals (likely none for a new user), and any prior memories (none for a brand-new user).
- `plan_tools` calls `analyze_spending` (the Flow 0 workhorse tool — finds non-obvious patterns).
- `synthesize_response` generates the opener, constrained to: ≤2 observations, conversational, ends with an open invitation.

The cold-start path is the only proactive surface in v0. Per [product.md](../product.md), it's the bridge to the proactive future without making v0 generally proactive.

---

## Tool-call loop and runaway prevention

A turn can involve multiple tool calls — the agent might fetch transactions, then realize it needs the goal list too. To prevent runaway loops:

- **Maximum 2 `plan_tools` ↔ `execute_tools` cycles per turn.** After that, the agent must synthesize a response with what it has.
- **Maximum 8 tools total per turn.** Empirically a generous cap; if hit, log loudly.
- **Per-tool timeout.** Each tool call has a 10s deadline. (Tools are mostly Postgres queries; this should never fire in normal operation.)

If a cap is hit, the agent emits an honest response: *"I started looking at this and got tangled up — let me try a narrower question. What's the specific thing you're trying to figure out?"* This is preferable to silently truncating, and aligns with the "honest" leg of the substance trio.

**As built (Step 4, 2026-11-28):** `MAX_PLANNING_ROUNDS = 2` and `MAX_TOOL_CALLS = 8` in [graph.py](../../backend/app/agent/graph.py). Round 2 sees round 1's full results (including errors); an empty plan ends the loop; exact repeat calls are dropped. When the limit cuts calls, `tool_limit_reached` is logged with the calls not run, and the reply is told to say what it couldn't check (instead of the canned message above). `search_memories` is built per turn in [tools/memory.py](../../backend/app/tools/memory.py).

---

## Error handling

Three failure modes the agent must handle gracefully:

1. **LLM call fails** (timeout, rate limit, API error)
   - *As built (Step 5):* the OpenAI client has a 30s timeout and one SDK retry with back-off (`Tuning.llm_timeout_seconds`, `Tuning.llm_max_retries` in config.py); the whole turn is capped at `Tuning.turn_timeout_seconds` (60s). Outages surface as HTTP 503, turn timeouts as 504 (see [08](08_api.md)).
   - Retry once with backoff.
   - If still failing, return an honest user-facing error message: *"I'm having trouble thinking right now — give me a moment and try again."* Don't pretend the system is fine.
   - Log loudly.

2. **Tool call fails** (DB error, internal exception)
   - Don't retry tool calls automatically — DB errors are rarely transient in our setup.
   - Surface to the LLM in the next `plan_tools` call as a tool error result; let the agent decide whether to try a different approach or give up.
   - Log loudly.

3. **Memory retrieval returns nothing relevant**
   - Not an error; agent proceeds without memory context.
   - Log as a notable event (helps debug "why didn't the agent remember X?").

---

## v0 implementation notes

- **State management:** LangGraph's built-in state is sufficient for v0. Per-turn state lives in memory; persisted state lives in Postgres via the data model.
- **Async:** the whole graph is async (Python `asyncio`). LLM calls block for an LLM response time (typically 1-3s for heavy model); DB calls are fast.
- **No streaming in v0.** The user sees a "thinking..." spinner during the turn, then the full response. Streaming is polish for v0.5.
- **No checkpointing / replay in v0.** If a turn fails mid-flight, the user retries.

---

## Charts and streaming (as built, after Step 8)

**Charts** ([charts.py](../../backend/app/agent/charts.py)):
- **Built in code.** Candidates come from the turn's successful tool results:
  - spending by category and the weekend-vs-weekday pattern (`analyze_spending`);
  - a two-period comparison (`compare_periods`);
  - a step-by-step flow of balance, bills, goals, the purchase and what's left (`simulate_purchase`, which now also returns `purchase_amount_paise` and `available_after_card_balances_paise`);
  - the savings-room flow (`estimate_savings_room`).
- **Every number comes from the tool result the reply quotes.** Flows add up exactly; tests check this on seeded data.
- **The model only judges.** The fast model (`choose_chart`, `CHART_RULES`) picks one candidate or none. Most replies get none: one-figure questions, reminders, goal updates. The opener never gets a chart.
- **It runs alongside the reply.** The choice starts as soon as the tools finish, in parallel with memory extraction and the reply, so it adds no wait. A failed choice means no chart, never a failed turn.
- **Logged and saved.** The `chart_selected` event records candidates, the choice and the reason. The chart is stored in the assistant message's `metadata.chart`.

**Streaming** ([streaming.py](../../backend/app/agent/streaming.py)):
- **The listener is optional.** `AgentGraphRunner.run(..., on_event)` emits `status` events (plain words per tool), `delta` reply text and `chart`.
- **One code path.** `OpenAIAgentModel.synthesize` always uses the Responses streaming API, so evals exercise the path the app uses.
- **Streamed text matches the saved reply.** `StreamCleaner` applies the same clean-up as the saved reply (markdown stripped, ISO dates made readable), holding back any tail that could still become markup or a date.

## Open questions

- **Should `parse_intent` and `plan_tools` be one node or two?** Could be merged — a single LLM call could produce both. Keeping them separate for v0 because it makes the decision log clearer ("here's what we thought the user wanted; here's what tools we picked"). Trigger to revisit: latency complaints.

- **Should `maybe_extract_memory` run before or after `synthesize_response`?** Right now: before. Argument for after: response can reference *that we just learned something* ("got it — saving for Europe in October, noted"). Argument for before: keeps memory writes from depending on response success. Decision: **before for v0**, may swap to after if it feels stilted in practice. Trigger to revisit: when writing the system prompt, see if "noted" / acknowledgment phrasing requires the response to know what was extracted.

- **How aggressive should retrieval be for `retrieve_context`?** Top-3 memories? Top-10? Affects response quality and prompt cost. Likely default: top-5, configurable. See [04_memory.md](04_memory.md).

- **Conversation summarization for long threads.** A 200-message conversation can't fit in the heavy model's context. Solution: periodic summarization. Out of scope for v0 (we'll be lucky to hit 30-message conversations). Trigger to add: first user complains about agent forgetting mid-conversation.

---

## Non-goals

- **No multi-agent / agent-of-agents.** One agent, several nodes, done.
- **No tool authoring by the agent.** Tools are defined in code; the agent picks from a fixed set.
- **No fine-tuning.** Pure prompting + tools for v0.
- **No RAG over external documents in v0.** RAG over user-uploaded statements is v0.5+.
- **No "reasoning out loud" surfaced to user.** The user sees only the final synthesized response. The dev inspector exposes structured actions, inputs used, timings, and concise decision summaries—not private chain-of-thought.
- **No human-in-the-loop / confirmation steps.** The agent doesn't pause for user approval on tool calls. (LangGraph supports this; we won't use it in v0.)
