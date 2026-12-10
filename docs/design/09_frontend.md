# 09 — Frontend

*Last updated: 2026-05-24*

Next.js + Auth0, a chat UI, a dev inspector. The minimum-viable shell that lets the user (and the developer) actually experience the product.

## Purpose

- Provide a clean signup/login flow via Auth0.
- Render the chat (the only user-facing surface in v0).
- Provide the developer-facing decision-log inspector (Flow 5).
- Deploy alongside the FastAPI backend on a real URL.

**Polish is not the v0 goal.** Per [product.md](../product.md), v0 ships *"fast and unglamorous"*. The portfolio milestone is v0.5; the frontend can stay deliberately minimal until then.

## Interface

- Talks to FastAPI via REST (see [08_api.md](08_api.md)).
- Authenticates via Auth0; carries the JWT in `Authorization: Bearer <token>`.
- No direct DB / Qdrant / LLM access.

---

## Tech choices

- **Framework:** Next.js (App Router).
- **Language:** TypeScript.
- **Auth:** Auth0 via `@auth0/nextjs-auth0`.
- **Styling:** Tailwind CSS. Standard, fast, portfolio-friendly.
- **UI primitives:** shadcn/ui (or plain Tailwind if we want to stay even simpler — decision deferred to implementation).
- **State:** React Server Components for static parts; client state via Zustand or React Context for chat. Decision deferred — start minimal.
- **API calls:** native `fetch` + a small typed wrapper. No SWR / React Query in v0 unless it becomes painful.
- **Deployment:** Vercel free tier for the Next.js side (other backends — Postgres, FastAPI, Qdrant — deploy separately per [10_infra.md](10_infra.md)).

**No mobile.** Desktop browser only. Responsive enough that it doesn't break on a phone, but not optimized for it.

---

## Pages / routes

*As built (Phase D, Step D2, 2026-12-07):*
- **One app for computer and phone.**
  - **Shell:** [app-shell.tsx](../../frontend/components/app-shell.tsx) wraps every page.
  - **Computer (900px and wider):** a sidebar. **Phone:** a bottom tab bar.
  - **Pages:** Home, Analysis, Wealth, Transactions, Plan and Chat. The Wealth page was added in D6 and is the sixth item in both the sidebar and the phone tab bar, which fits at phone width.
- **Vitta from every page.**
  - **The hook:** widgets call `useAsk()(question)`.
  - **On a computer:** the chat opens in a drawer beside the page; `ChatShell` runs in `embedded` mode with `initialAsk`. A new question remounts the drawer, so it's sent once.
  - **On a phone:** the question goes to `/chat?ask=…`, as before.
  - **The chat page** has a slim bar and keeps the developer inspector. On a phone its composer sits above the tab bar.
- **`/` is the analytical dashboard** ([dashboard-home.tsx](../../frontend/components/dashboard-home.tsx)), fed by `GET /v1/dashboard`.
  - **Widgets:**
    - safe to spend today (the hero number);
    - this week as day bars against the daily allowance;
    - the next step and one insight;
    - the month's cumulative spending against an even pace to the budget;
    - budget by category, with a where-you-should-be-by-today marker;
    - money tiles: bank, card, investments, net worth;
    - coming up this month;
    - biggest spends;
    - recent transactions;
    - savings and goals;
    - protection;
    - what Vitta can see.
  - **Empty states:** a widget whose layer is missing shows what's missing and the coverage map's unlock text. Unknown is never shown as ₹0. A figure that rests on what the user told Vitta is tagged.
- **Charts** ([charts.tsx](../../frontend/components/charts.tsx)) are hand-built with SVG and HTML, with no chart library.
  - **Colour:** one validated series colour (`--chart-1` `#2e8b57`; `--chart-2` `#8a63d2` is reserved).
  - **Marks:** a 2px line with a 10% wash, a muted dashed reference line, bars no wider than 24px with rounded tops, hairline gridlines.
  - **Reading them:** a hover or touch tooltip on every chart, and a "View as table" for each.
  - **Status** (good, warning, critical) always carries an icon and a label.

*Protection on the Wealth page (Phase D, Step D7, 2026-12-11):*
- **[protection-sections.tsx](../../frontend/components/protection-sections.tsx)** sits below investments, fed by `GET /protection`. It's loaded on its own, so it never holds up the rest of the page.
  - **Verdict and gaps:** most important first, each with a severity chip.
  - **Life cover:** a meter against the guide, with income, cover as years of income, loans, and who depends on it.
  - **Health cover, person by person:** a status chip, own and employer amounts, and a note (for example, that a family floater is shared by several people).
  - **Policies and what they cost:** cover, premium a year, and cost per ₹1 lakh as a bar, with chips for mixed policies and missing nominees.
  - **Guides:** the guides behind each judgement are listed under the table.
- **When nothing is known:** with no policies shared, the section shows the unlock text and the guides, and judges nothing.
- **From the Plan page:** its protection card links here (`/wealth#protection`).
- **Phone layout:** every page was checked for no sideways scroll at 400px.
  - **The policy table** had kept its amounts on one line; it now wraps.
  - **Every "View as table"** now scrolls inside its card. The holdings table's twelve month columns had widened the whole page.

*Wealth page (Phase D, Step D6, 2026-12-10):*
- **[wealth-page.tsx](../../frontend/components/wealth-page.tsx):** what the person owns and owes, fed by `GET /wealth`.
  - **Net worth:** the hero number, the change since the first comparable month, the parts (an unknown part says "Not known"), and a year's trend.
  - **What you own** (bank and investments) and **what you owe** (loans and cards): stacked month-end columns. These are snapshots, so they aren't hatched as "so far", and a series with nothing in it is left out.
  - **Investments:**
    - stat tiles: worth, put in, gain, going in each month, in equity;
    - a holdings table: value, cost, gain, and a sparkline of the year (hidden on phones), with the full month-by-month table behind it;
    - the asset mix as ranked bars;
    - monthly SIPs and transfers, and goals backed by a holding.
  - **Honest states:** with no statements, the page says so and what would fill it in. With only a figure the person gave, that figure is shown and labelled as theirs.
- **Later steps:** protection, debt and family will join this page in D7–D9.

*Plan page (Phase D, Step D5, 2026-12-10):*
- **[plan-page.tsx](../../frontend/components/plan-page.tsx):** one page to see and change the plan, fed by `GET /plan`.
  - **Where your savings go next:** the priority ladder, with each step's status, what the data shows, and "Why here?".
  - **Monthly savings target:** set your own, or go back to Vitta's suggestion. It shows progress this month, the usual monthly saving, and what goals need.
  - **Budget:** an editable table. Above it, the room for everyday spending (usual income − fixed costs − set aside to save). The total turns red if it goes beyond that room. You can save, undo edits, or go back to Vitta's suggestion.
  - **Goals:** add, edit (name, amount, month, saved so far), mark reached, set aside, or bring back.
  - **Protection:** the verdict, and each policy with who it covers, its premium, renewal and a missing nominee.
- **Saving:** each save replaces the page's plan with the server's answer. The budget editor remounts when the saved budget changes, so its inputs start from what was saved.
- **Shared pieces:** goal labels come from `goalStatus` in [status.tsx](../../frontend/components/status.tsx), shared by Home, Analysis and Plan.
- **Removed:** the "coming next" placeholder, since every page is now built.

*Analysis page (Phase D, Step D4, 2026-12-10):*
- **[analysis-page.tsx](../../frontend/components/analysis-page.tsx):** 3, 6 or 12 months, fed by `GET /analysis`.
  - **Opening section:** the last complete month's review: stat tiles and a few plain sentences.
  - **Then:**
    - money in and out by month, as grouped columns;
    - share of income kept, as a line;
    - where the money went, as a heat table of categories by month;
    - where you spend most, as ranked bars;
    - last month against the month before, as diverging bars;
    - day of the week;
    - fixed and everyday costs, as stacked columns;
    - net worth, as a line with today's parts;
    - a calendar heatmap of everyday spending;
    - regular payments;
    - credit card statements, each with whether it was paid in full;
    - goals.
- **Charts** ([analysis-charts.tsx](../../frontend/components/analysis-charts.tsx)) follow Home's system: thin columns with 2px gaps, 2px lines, round-number axis ticks, a legend for two series, a hover readout, and a table view behind each.
  - **The month in progress** is hatched and labelled "so far", so it never reads as a complete month.
  - **Unknown values** break the line instead of being drawn as zero.
- **Colour:**
  - **Heatmaps:** a one-hue green ramp in quantile bins, so one big holiday booking doesn't wash out every other day.
  - **Changes:** diverging warm (more) and blue (less), with ▲/▼ and signed amounts so colour is never the only cue.
  - **Status chips:** Home's icon-and-label `Status`, now shared from [status.tsx](../../frontend/components/status.tsx).
- **Phone:** one column. The heat table and calendar scroll sideways inside their card, never the page.

*Transactions page (Phase D, Step D3, 2026-12-07):*
- **[transactions-page.tsx](../../frontend/components/transactions-page.tsx):** one month at a time, grouped by day.
  - **Controls:** a month stepper, a search that looks across every month, category and account filters, and an in/out switch.
  - **Totals strip:** money out, money in and a count. It says why card bill payments and excluded rows aren't counted.
- **Opening a transaction:** a row opens to show when it happened, the account, how it was paid, the counterparty and the reference. It also shows **where it came from**: each original SMS, UPI notification or statement line, verbatim.
- **Actions:**
  - **Edit:** name, category, note. "Always put *merchant* in this category" also updates past transactions. Manual entries can also change amount, direction and date.
  - **Exclude or include again:** imported rows only.
  - **Delete:** manual entries only, after a confirmation.
  - **Ask Vitta about this:** opens the chat with a question about that transaction.
- **Add a transaction:** a form above the list, cash by default. It says that a manual entry counts in spending but doesn't change a balance.
- **Display:** excluded rows stay visible, muted and struck through, with a tag. Amounts show paise when there are any.

*Installable web app (Phase C, Step C7, 2026-12-06):*
- **[manifest.ts](../../frontend/app/manifest.ts)** makes Vitta installable ("Add to home screen"). It opens on the glance, full screen, in portrait.
- **Icons:** drawn by [make_icons.py](../../frontend/scripts/make_icons.py) as plain shapes, with no font licensing: 192 and 512, a maskable 512 that Android can crop, `app/icon.png` and `app/apple-icon.png`.
- **Viewport:** `viewport-fit=cover` with safe-area padding, so nothing sits under a notch or the home bar. Tap targets are at least 44px on touch screens.
- **No service worker or offline mode, on purpose.** A cached screen would show old money figures as if they were current.
- **Path to a store app:** the frontend only talks to the `/v1` API, so a Capacitor or Trusted Web Activity wrapper, or a native client, can reuse it unchanged. Capturing SMS and notifications needs native code, which a wrapper allows.

*As built (Phase C, Step C2, 2026-11-29):*
- **`/` is the daily glance**, phone-first: one column, at most 560px wide. Cards: safe to spend today, one insight ("worth a look"), coming up in the next 7 days, this month so far by bucket against a typical month, and goals. Data comes from `GET /v1/glance`.
- **Every card is a button** that opens `/chat?ask=<question>`. The chat removes the parameter from the address bar and sends the question once the conversation is ready.
- **The chat's opening logic is shared through refs,** so React's double effect run in development neither creates two conversations nor drops the question. That double-creation bug predated the glance.
- **The original landing page is gone;** it was a dev preview.


Five pages. That's it.

### `/` — Landing / login redirect
- If logged out: brief landing copy + "Sign in" button.
- If logged in: redirect to `/chat`.

The landing page is deliberately minimal in v0 — a one-liner about what the product is. A real landing page is v0.5 polish.

### `/api/auth/[...auth0]` — Auth0 routes
Provided by `@auth0/nextjs-auth0`. Handles login, callback, logout, session.

### `/chat` — The product
The main surface. Renders the user's (single, for v0) conversation:
- Message list (scrollable, latest at bottom)
- Input box (textarea + send button)
- "Thinking..." indicator during a turn
- Dev inspector toggle (only visible if user has the dev role)

On first visit: shows a loading state while `/auth/sync` runs, then opens with the cold-start opener.

### `/inspector` — Dev inspector
Lists recent turns; clicking one shows the decision log timeline (see [07_observability.md](07_observability.md)).

Only accessible to users with the dev role (the builder's own account by default).

### `/about` or similar (optional, deferred to v0.5)
Anything portfolio-y. Skip in v0.

---

## Chat UI

The single most important screen. Keeping it minimal and unmistakably chat-shaped.

### Layout

```
+------------------------------------------+
|  [Logo]  Vitta              [user menu]  |
+------------------------------------------+
|                                          |
|   [assistant]  Hi — I've taken a quick   |
|                look at your last few...  |
|                                          |
|   [user]       can i afford a 25k        |
|                purchase this month?      |
|                                          |
|   [assistant]  Short answer — yes, but   |
|                not comfortably...        |
|                                          |
|   ...                                    |
|                                          |
+------------------------------------------+
|  [textarea + send]                       |
+------------------------------------------+
```

### Message rendering

- **Plain text by default.** No markdown rendering in the first cut — keeps the visual signal honest (no fake "structure" from headings/bullets if the agent slips up).
- **Optional markdown later.** Add a small markdown renderer that supports bold + lists + code spans only. No headings, no images. Plays well with progressive disclosure (the agent's defaults won't use markdown; depth-on-pull responses might).
- **Cold-start opener** is rendered like any other assistant message.
- **Timestamp** on hover, not displayed by default. Avoids visual clutter.

### Input

- Textarea, shift+enter for newline, enter to send.
- Disabled while a turn is in flight (`/turn` is pending).
- Idempotency key (UUID) generated client-side per submit, sent in header.

### "Thinking" indicator

- A pulsing dot or "Thinking..." label appears as a pseudo-message during the turn.
- If the turn takes >5s, the indicator gets a subtle hint ("Looking through your transactions...").
- If >30s, a "this is taking longer than usual" message; user can wait or refresh.

---

## Dev inspector UI

The dev-facing demo (Flow 5). Lives at `/inspector`.

### Two views

**1. Turn list** — chronological list of recent turns for the current user (or all users if admin):
- Time, message preview, response preview, duration, total tokens, error flag.

**2. Turn detail** — clicking a row opens the timeline:
- Each event row (per [07_observability.md](07_observability.md))
- Expandable to show the payload
- Color-coded by `event_kind`
- Highlights tool calls and memory reads/writes

### Stretch (v0 if easy, otherwise v0.5)

- **Inline inspector** next to the chat — split-pane view where you can see the current turn's decision log live as you chat. Powerful for demos. Implementation: a side drawer toggled from the chat page.

---

## Auth integration

Using `@auth0/nextjs-auth0` v3+:

1. **Login button** on `/` redirects to Auth0's hosted login (universal login).
2. **Callback** handled by the Auth0 SDK; sets a session cookie.
3. **Post-login flow:** the Next.js layout checks the session on mount; if logged in, calls `POST /auth/sync` against the FastAPI backend with the JWT to ensure the User row exists.
4. **JWT propagation:** the Next.js app uses `getAccessToken()` to attach JWTs to backend calls.
5. **Logout** clears session + Auth0 session.

### Why universal login (Auth0 hosted) vs embedded login

Universal login is the path Auth0 recommends and the path we'll use:
- Less code to maintain.
- Built-in password reset, MFA, social login.
- Better security defaults.
- Faster to ship.

We can theme the universal login page lightly (logo, colors) without rebuilding it.

---

## Styling notes

- **Tailwind config:** simple. Single primary color, single accent color, sensible spacing scale.
- **Typography:** system font stack. No custom font loading in v0 — saves a request, ships faster.
- **Dark mode:** not in v0. Add in v0.5 if it feels missing.
- **Animations:** minimal. The thinking indicator and message appearance. Nothing decorative.

The v0 frontend should look *competent and clean*, not *designed*. The polish budget belongs to v0.5.

---

## State management

### Per-page state
- Auth state from Auth0 session.
- Current conversation ID (likely a single one in v0, stored in user record).
- In-flight turn state (`isThinking`, `pendingMessage`).

### Cross-page state
- User profile + dev role flag.

Use React Context or Zustand. **Pick whichever is shorter to set up.** Don't import Redux for this.

---

## Error states

The four visible error states:

1. **Auth failed / session expired** — redirect to login.
2. **API unreachable** — toast: *"can't reach the server, retrying..."*; retry with backoff.
3. **Turn failed** — assistant pseudo-message: *"I had trouble with that one. Want to try again?"* Send button re-enabled.
4. **Seeding still in progress** — chat page shows a "setting up your data..." state until `/me` reports `seeded: true`.

No fancy error boundary work in v0. Toasts + reload.

---

## Type sharing with backend

Two options:

**A. Generate TS types from the FastAPI OpenAPI spec.**
- Use `openapi-typescript` or similar.
- Backend is source of truth.
- Adds a build step.

**B. Hand-write TS types matching the Pydantic models.**
- Faster to start.
- Easy to drift.

For v0: **start with B (hand-written)**, switch to A if drift becomes a problem. Probably switch in v0.5.

---

## Deployment

- Next.js app deploys to **Vercel** free tier.
- Configures `NEXT_PUBLIC_API_URL` env var pointing to the FastAPI deploy URL.
- Configures Auth0 env vars (`AUTH0_SECRET`, `AUTH0_BASE_URL`, etc.) per Auth0's Next.js guide.
- Connects to GitHub for auto-deploy on `main`.

CORS on the FastAPI side allows the Vercel domain.

---

## Open questions

- **Single conversation per user, or many?** Currently inclined toward **single**, since [06_conversation.md](06_conversation.md) defers this. Many means a sidebar with a conversation list — extra UI we don't need yet.

- **Should the inspector be a separate page or a side drawer?** Separate page is simpler. Side drawer is a better demo. Lean **separate page for v0**, drawer in v0.5.

- **Real-time updates (someone else viewing my chat)?** Not a concern; single-user use.

- **Mobile / PWA?** Out of scope for v0. Don't fight it; some users will inevitably try on phone — make sure it doesn't crash, don't optimize.

- **Accessibility.** Basic accessibility (keyboard nav, semantic HTML, ARIA where needed) baseline. No full WCAG sweep for v0; v0.5 polish.

---

## Non-goals

- **No design system from scratch.** Tailwind + shadcn/ui or plain Tailwind is enough.
- **No animations library** (Framer Motion etc.). CSS transitions where needed.
- **No client-side data caching layer** (React Query / SWR) unless we hit a real reason.
- **No state machine library** (XState etc.) for chat. Plain React state.
- **No internationalization in v0.** English only. Indian users speak English in the product. Hindi/regional language support is a different product decision.
- **No charts in v0** (they belong to v0.5 per [product.md](../product.md)).
- **No themed/branded landing page.** A one-liner is enough.
