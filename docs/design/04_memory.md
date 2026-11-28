# 04 — Memory

*Last updated: 2026-05-24*

> **⚠️ Initial draft. This is the doc most likely to change after a focused deep-dive review.**
>
> [product.md](../product.md) calls memory *"a product-defining design problem. Not 'dump to JSON.' Distinguish what's worth keeping (commitments, preferences, goals, patterns) from what isn't (raw chat turns, transient state)."* This doc is a starting point — expect iteration once we walk through real example conversations and decide what *should* and *shouldn't* be remembered.

---

## Purpose

- Keep things the user has told the agent that matter beyond the current turn — goals, commitments, preferences, important context.
- Be retrievable: when a future turn references something the user said before, the agent finds and uses it.
- Be honest: when the agent says *"you mentioned your Europe trip"*, it actually remembers that, not a hallucinated version.
- Make Flow 4 (cross-session memory) the product's defining demo.

## Interface

- **Write:** `memory.write(user_id, kind, content, source_message_id) → memory_id`
- **Read (semantic):** `memory.search(user_id, query_text, k=5) → list[Memory]`
- **Read (by kind):** `memory.list(user_id, kind=...) → list[Memory]`
- **Update status:** `memory.supersede(memory_id, by_memory_id)` / `memory.archive(memory_id)`
- **Touch:** `memory.touch(memory_id)` — updates `last_referenced_at`

All called by the agent's `maybe_extract_memory` (writes) and `retrieve_context` (reads) nodes.

---

## What gets remembered

Four kinds of memory, each with a clear definition. **The kind is decided at write time, not at retrieval time.** If `maybe_extract_memory` can't decide which kind something is, it probably shouldn't be memorized.

### `commitment`
A specific plan or pending action the user has stated.
- *"I'm going to start a SIP of ₹10K next month"*
- *"Promised my parents I'd send ₹20K for Diwali"*
- *"Said I'd stop ordering Swiggy on weekdays"*

Commitments have an implicit due-date or follow-up moment. They're the foundation for the future proactive wedge ("you committed to X, here's a nudge").

### `preference`
A stable disposition about how the user wants to handle their money.
- *"I prefer not to be told what to cut"*
- *"I don't want investment advice"*
- *"I want to keep ₹50K minimum in savings always"*

Preferences shape *how* the agent responds, not *what* it says. They're long-lived; rarely change.

### `pattern`
A recurring behavior the user has acknowledged or the agent has surfaced and the user accepted.
- *"User over-spends on food delivery on weekends"*
- *"User tends to buy gadgets impulsively after salary credit"*

Patterns differ from preferences in directionality: patterns are about the user's *behavior*, preferences are about the user's *wishes*.

### `context`
Background facts about the user's life that matter for financial reasoning.
- *"User's parents are dependent on him financially"*
- *"User is planning to switch jobs in June 2026"*
- *"User lives in Bangalore, paying ₹35K rent"*

Context is the catch-all for "important to know, doesn't fit elsewhere." Used sparingly to avoid becoming a junk drawer.

### What is *not* a memory

Critical to be explicit, because the failure mode is memorizing too much.

- **Raw chat turns.** Stored in `Message`, not `Memory`. The current conversation's messages are accessible via short-term retrieval; older conversations get summarized but not memorized as-is.
- **One-off questions.** *"Can I afford these headphones?"* is not a memory. The *answer* (and the resulting commitment if any) might be, but the question itself isn't.
- **Computed facts.** *"User spent ₹8K on Swiggy last month"* is not a memory — it's a tool call that should always be recomputed against current data.
- **Goal entities.** Goals are typed structured entities in their own table (see [01_data_model.md](01_data_model.md)). When a user says *"I want to save for Europe"*, that creates a `Goal` row, not a `Memory` row. (Memory may reference the goal for semantic search, but the source-of-truth is the Goal table.)
- **System state.** Settings, preferences set via UI (none in v0 anyway), profile data — never in memory.

**The rule of thumb:** if the agent could re-derive it from data + tools, it's not a memory. If it only exists because the user said it, it might be.

---

## Lifecycle

```
[user message]
    ↓
maybe_extract_memory (LLM call)
    ↓
candidate memories proposed
    ↓
for each candidate:
   - check for duplicates / near-duplicates (semantic similarity > threshold)
   - if duplicate: touch existing memory, don't write new
   - if conflicting: write new + mark old as `superseded`
   - if novel: write new
    ↓
[memory(ies) written]
```

### Writing

`maybe_extract_memory` runs an LLM call on the user's most recent message (plus minimal conversation context) with a prompt like *"Has the user stated a commitment, preference, pattern, or important context worth remembering for future conversations? If so, output structured memory(ies). If not, output nothing."*

Output schema is strict — kind + content + confidence. No free-form text outside the schema.

**Conservative bias.** Better to miss a memory than to remember something the user didn't intend. The prompt explicitly errs toward not-writing.

### Retrieving

Two retrieval paths:

1. **Semantic** (via Qdrant): for general "what does the agent know about this user that's relevant to the current question." Top-k where k defaults to 5. Tunable.
2. **Structured** (via Postgres): for "give me all commitments" / "give me all preferences." Used when the agent specifically wants a kind, not a relevance match.

Both paths are filtered to `status = 'active'`. Superseded and archived memories are excluded.

**`last_referenced_at` updates on every retrieval that includes the memory.** This drives the decay heuristic — memories never referenced after 6+ months become candidates for archival. (V0.5+ concern; v0 won't run long enough for decay to matter.)

### Updating

Memories are mostly immutable. Two operations change state:

- **Supersede:** new memory `B` is a more current version of old memory `A` (e.g., user changes their mind about a goal). `A.status = superseded`, `A.superseded_by = B.id`, `B` becomes the active one. Both rows persist for audit.
- **Archive:** memory becomes irrelevant (commitment completed, preference changed). `status = archived`. Doesn't show up in retrieval.

Editing the content of an existing memory is **not allowed**. If the content is wrong, supersede with a new memory. This keeps the audit trail honest.

**As built (Step 3, 2026-11-28):**
- The extractor sees the user's message, the agent's previous reply, a summary of this turn's tool calls, and the retrieved memories with their IDs. It returns `supersedes_memory_id` on a candidate and `completed_memory_ids` for finished commitments. Model-supplied IDs are honoured only if they are this user's active memories (completion: commitments only).
- Duplicates: exact text match, or cosine ≥ `Tuning.memory_duplicate_threshold` (0.85) with the same kind **and the same rupee amounts**. Memories naming different amounts are never duplicates ("₹1,00,000 buffer" is not "₹50,000 buffer"); that case is a supersede or a new memory.
- Logged as `memory_write` (`relation_to_existing`: new / duplicate / supersede) and `memory_archived`. See [07](07_observability.md).

---

## Storage: Postgres + Qdrant

Per [01_data_model.md](01_data_model.md):
- **Postgres `Memory` table** is canonical — all metadata, status, foreign keys, history.
- **Qdrant** holds the embedding for semantic search; each Qdrant point references its Postgres `Memory.id` in payload.

Why both:
- Postgres alone can't do efficient semantic search.
- Qdrant alone has no transactional consistency with the rest of the app.

**Write order:**
1. Write `Memory` row to Postgres (status `active`).
2. Generate embedding, write to Qdrant with `memory_id` in payload.
3. If Qdrant write fails, keep `Memory.status = active` and mark `Memory.embedding_status = failed` so lifecycle and infrastructure state remain separate. A background reconciler can retry the embedding write later.

Reconciliation worker is a v0.5+ thing if it becomes a problem. For v0, we accept that Qdrant write failures are rare and a manual cleanup is fine.

**Read order:**
1. Qdrant semantic search → list of `memory_id`s with similarity scores.
2. Postgres lookup by IDs, filter to `status = active`.
3. Return joined results (content from Postgres, score from Qdrant).

---

## Embedding model

OpenAI `text-embedding-3-small` (1536 dimensions) is the v0 default. Cheap, fast, good enough for the volumes v0 will see.

The embedding model name is configurable. Changing it means re-embedding existing memories — a migration we'll only do if we have a reason to.

---

## Things this design deliberately does *not* answer (and where they get answered)

This is where the deep-dive will focus. Listing them so we have an agenda when we sit down to do it.

1. **What's the exact extraction prompt?** Drafted during implementation, iterated based on real conversation logs. Not in this doc.

2. **What's the right `k` for semantic retrieval?** Empirical. Start at 5, tune based on response quality.

3. **What's the similarity threshold for "duplicate" detection?** Empirical. Likely 0.85+ cosine, tunable.

4. **What happens when a memory contradicts current data?** *Memory says "user has ₹50K minimum savings preference" but current balance is ₹40K.* The agent should notice the conflict and likely surface it (warmly), not silently update the memory.

5. **Conversation summarization (long threads).** Out of scope for v0. The pattern when needed: every N messages, summarize the oldest M into a single "conversation context" record (separate from memory, since it's about *this* conversation).

6. **Cross-conversation memory boundaries.** Memories are user-scoped, not conversation-scoped. Anything memorized in conversation A is available in conversation B. This is correct (the user is one person) but worth being explicit.

7. **User-facing memory management.** Can the user see what the agent remembers? Edit it? Delete it? V0 says no (no UI). V0.5+ probably yes — at minimum, a "what do you remember about me?" question the agent answers honestly. **Worth thinking about: GDPR-style right-to-be-forgotten implications, even pre-launch.**

8. **Goal vs. commitment vs. preference — fuzzy edges.** *"I want to save ₹50K by December"* is a Goal (typed entity) but also implies a commitment. Resolution: Goal table is source-of-truth; the corresponding Memory (if any) is auxiliary semantic-search bait. Worth walking through examples.

---

## Open questions for the deep-dive

These are the ones I'd want to talk through before locking the design:

- **Should memory writes be confirmed with the user?** *"Noting that you want to save for Europe in October — got it"* — is this acknowledgment in the response, or silent? Acknowledgment is more honest but adds verbosity. Probably: acknowledge for `commitment`, silent for `preference` / `pattern` / `context` (those should feel automatic).

- **How does the agent handle "I changed my mind"?** The user originally said they want to save for Europe; now they say they don't. Does the agent supersede the old goal/memory automatically, or confirm first? Probably confirm.

- **The Goal/Memory split is fuzzy in practice.** Worth walking through 10 example user statements and deciding for each: Goal? Memory? Both? Neither?

- **What about negative memories?** *"User explicitly does not want to discuss tax planning."* That's a useful constraint for the agent. Probably kind `preference`, content something like *"User has declined tax planning topics."*

- **Memory bleed across the substance trio.** The "grounded in goals" leg of substance relies on Goals (structured). The "reassure" and "honest" legs sometimes rely on Memory (semantic). When the agent crafts a response, how does it weight these? Probably: Goals are always loaded; Memories are loaded via retrieval. The system prompt should be clear about how to use each.

---

## Implementation phases inside v0

To avoid building the full memory system before any of it pays off:

**Phase 1:** Memory writes work, but agent doesn't yet use them. Validates `maybe_extract_memory` end-to-end on real conversations.

**Phase 2:** Add semantic retrieval to `retrieve_context`. Agent now uses memories in responses. Validate quality.

**Phase 3:** Add supersede / archive logic. Validate by walking through "I changed my mind" scenarios.

**Phase 4 (likely v0.5):** Conversation summarization, user-facing memory management.

---

## Non-goals

- **No automated personality profiling.** We don't accumulate "user is conservative / aggressive / etc." across many turns and feed that to the agent. (Other apps do this; it's a different product.)
- **No memory pruning / decay in v0.** Memories live forever unless explicitly archived. Decay matters when the corpus is big; v0's corpus per user is small.
- **No cross-user memory.** Memories are strictly user-scoped. No "users like you also remembered X."
- **No memory hierarchies / parent-child.** Flat list, kind-tagged. Hierarchies are a complexity tax that hasn't earned its keep yet.
