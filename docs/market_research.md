# Market Research

*Last updated: 2026-05-24*

Snapshot of the AI personal-finance landscape as of mid-2026. This is a living doc — update it when meaningful new entrants or pivots show up, and prune what stops being relevant. The point is to keep our positioning honest, not to maintain an exhaustive directory.

For *what we're building and why*, see [product.md](product.md). This doc only covers *what else exists*.

---

## TL;DR

Three things shape the current landscape:

1. **OpenAI shipped Personal Finance inside ChatGPT** (May 15, 2026) after acquiring Hiro in April. The biggest distribution channel in AI now has a first-party finance surface. US-only, Pro-only, Plaid-based — but the direction is set.
2. **Fi Money — the company we'd been watching as the "India data layer" play — collapsed.** Shut down consumer banking March 2026, cofounder Sumit Gwalani stepped down May 2026, pivoted to B2B. Their open MCP repo ([epiFi/fi-mcp-dev](https://github.com/epiFi/fi-mcp-dev)) is hackathon-grade mock data. Real India data-layer reference is **Setu** (built on RBI's Account Aggregator framework).
3. **Cleo continues to be the only major product designed for the avoidant user.** US/UK only. Their tonal choices (roast/hype modes, no scolding, procrastination cues) are the closest existing reference to our v0 stance.

The intersection we're targeting — *avoidance-first, India-context, chat-native* — is not owned cleanly by anyone yet. ChatGPT owns chat but not India or avoidance. Setu owns India data but is infrastructure, not consumer. Cleo owns avoidant tone but not India. Fi tried to own all three and failed.

---

## The four groups

### 1. ChatGPT Personal Finance (OpenAI)

The most important entrant. Read this section carefully even if nothing else.

- **Launched:** 2026-05-15, preview for ChatGPT Pro in the US (web + iOS). Plus tier to follow.
- **Surface:** new "Finances" entry in the ChatGPT sidebar; can also be summoned inline as `@Finances`.
- **Data:** Plaid integration to 12,000+ US institutions (Chase, Schwab, Fidelity, Robinhood, Amex, Capital One, etc.). Read-only — balances, transactions, investments, liabilities. No account numbers, no write access.
- **Dashboard:** portfolio performance, spending, subscriptions, upcoming payments.
- **Model:** GPT-5.5 Thinking.
- **Privacy:** synced data deleted within 30 days of disconnect.
- **Backstory:** OpenAI acquired personal-finance startup Hiro (Ribbit / General Catalyst / Restive-backed) in April 2026, one month before launch. This is a deliberate vertical, not an experiment.

**Why it matters to us:**
- OpenAI's own framing — *"combine reasoning with your real financial context and your stated goals, lifestyle, and priorities to spot patterns, understand tradeoffs, plan for big decisions"* — is uncomfortably close to our two v0 wedges.
- But: US-only, Pro-paywalled (~$20+/mo), no Indian banks via Plaid, no UPI, tonally a competent-advisor not a disarming companion.
- The "no real bank integration, ever" line in [product.md](product.md) reads differently now. It's no longer just a scope decision — it's a positioning lane. ChatGPT Finance *is* its Plaid integration. We can credibly be the product that doesn't ask for your bank.
- **India entry is structurally blocked, not just unscheduled.** Plaid doesn't work in India. To serve Indian users, OpenAI would need to register as an FIU with RBI and integrate with the Account Aggregator framework — months of regulatory work, not a product launch. This buys us time the US market wouldn't.

### 2. Conversational / AI-first apps

Tonally closest to us. Useful to study.

- **Cleo (US/UK)** — the most important tonal reference, but with important caveats. Chatbot-first since before LLMs were good. "Roast" and "hype" modes. Designed to disarm avoidant users — won't scold on overspend, jokes and contextualizes instead, recognizes procrastination cues. **Monetization shapes the tone:** Cleo earns from cash advances + credit-builder cards, so engagement = revenue, which is why the tone leans heavily on humor. Our incentive is different (anxiety reduction, not engagement) so we likely lean more analytical-but-warm than full roast/hype. **Also: Cleo isn't available in India**, so the action item shifts from "install and use" to *"study via App Store screenshots + YouTube walkthrough videos + journalist reviews"* — secondary sources, but enough to extract the conversational texture.
- **Charlie, Albert** — older/smaller conversational players. Mostly US, mostly pre-LLM era.
- **Vera, Finny, Tendi** — newer 2025/2026 AI-first entrants. Mostly dashboard with AI overlay, not chat-native.

### 3. Dashboard-first apps with AI overlays

What [product.md](product.md) describes as "tools that assume an engaged user."

- **Copilot Money** — ~$95/yr, Apple ecosystem, polished, predictive AI but no chat-first identity.
- **Monarch Money** — ~$100/yr, strong for couples, AI categorization + goals.
- **Rocket Money** — different wedge entirely (subscription cancellation + bill negotiation). Worth knowing for "where did my money go?" comparisons.
- **YNAB** — envelope budgeting, no real AI, hardcore engaged users only.

These are not our competition for the avoidant user — they're the products that user has already bounced off of. They *are* our competition for product reviewer mindshare ("how is this different from Monarch?").

### 4. India-specific players

The realer threat for our actual user. ChatGPT can't serve Indians yet; these can.

- **Fi Money (epiFi)** — **cautionary tale, not active competitor as of mid-2026.** Founded 2019 by ex-Google Pay (Tez) founders Sujith Narayanan and Sumit Gwalani. Raised $169M total. Federal Bank-backed neobank, hit 3.5M users. **Shut down consumer banking March 11, 2026** after failing to raise (no new round since Jul 2022). Headcount cut to ~half in Feb 2026. Pivoted to B2B tech. Cofounder Gwalani stepped down May 8, 2026. Their open MCP repo ([epiFi/fi-mcp-dev](https://github.com/epiFi/fi-mcp-dev)) is explicitly hackathon-grade — fully mock data, dummy auth, 25 pre-baked JSON profiles. **Useful as a reference for the shape of "AI agent + Indian financial profile data"** but it's not a live product threat. Their failure is informative: ex-Google Pay + bank partner + $169M still couldn't make Indian neobanking work, likely because they served the engaged user.
- **Kuber.AI (Simplify Money)** — *claimed the lane, built a dashboard.* "Kuber.AI" is the marketing brand; the actual app is called **Simplify Money** — that gap itself is a yellow flag. Pitched as "India's first AI-powered personal finance companion, judgment-free, for young Indians." Direct observation (2026-05-24, installed the app):
  - **Dashboard-first with a chatbot in the corner.** Not chat-native. The AI is bolted on, not the spine.
  - **Onboarding is a wealth-management questionnaire** (risk tolerance, marital status, dependents). That's pre-LLM thinking — feeds a rules engine, not an agent that infers over time.
  - **Asks for read access to your entire Gmail** to function. Marketed as judgment-free / avoidance-friendly, but demands inbox access — engineering-driven (they scrape bank emails for data) but positioning-collapsing. The avoidant user is also the privacy-cautious user; this is exactly the wrong ask for the audience.
  - **No HDFC support** for statement uploads. For one of India's largest private banks, that's a notable gap — suggests they built around specific data sources (likely PSU bank emails) and never generalized.
  - **Net read:** they claim the avoidance-friendly chat-native lane in marketing but haven't built it. The lane is still empty.
- **Moneyview** — established 2014, filed DRHP March 2026, ₹2,409 cr revenue over 9 months ending Dec 2025. Big incumbent, dashboard-heavy, lending-led.
- **Walnut** — UPI-integrated expense tracker, dashboard-first.
- **INDmoney, ET Money** — investment-led, not chat-led.

---

## The data layer in India (post-v0 concern, not v0)

V0 uses mock data only — [product.md](product.md) is explicit about this, and Fi's collapse reinforces that *being the data layer is a different company than being the AI companion*. This section is for when/if we ever cross that line in v1+.

**Plaid does not work in India.** No announced plans. India has its own system.

**Account Aggregator (AA) framework** — RBI-regulated, live since Sep 2021, now at meaningful scale:
- 2.6B+ enabled accounts (as of Sep 2025), 223M+ users linked, 38% of borrowers AA-enabled (Dec 2025)
- 17 licensed AAs, 179 FIPs, 955 FIUs, 999+ live entities
- Three roles: **FIPs** (data holders — banks, NBFCs, AMCs, insurers, EPFO, GSTN), **AAs** (licensed pipes — can't read/store/use the data, only route it), **FIUs** (consumers — anyone wanting to read user financial data with consent)
- Consent-first by **regulation**, not product choice (the structural difference from Plaid)

**Who you'd actually integrate with:**
- **Setu** — closest equivalent to Plaid in developer experience. Powers Flipkart, PhonePe, Google Pay. Built on OneMoney AA. The default reference if we ever do this.
- **Decentro** — YC-backed, explicitly markets as "Plaid for India and APAC."
- **OneMoney, Finvu, CAMSFinServ, Anumati, NESL, Perfios AA** — the 17 licensed AAs themselves; you don't typically integrate with these directly unless you're at scale.

**Three paths if we ever want real data (v1+):**
1. **Plug into Setu as an FIU customer** — most likely path. Setu handles the regulated middle. We'd still need FIU registration with RBI.
2. **Plug into Fi MCP** — if Fi (or its B2B successor) survives the pivot. Risky bet on a company in active wind-down.
3. **Become an FIU ourselves** — 6–18 month regulated-entity build before line one of agent code. Turns this into a fintech company, not an AI product.

**The deliberate non-decision for v0:** we are not building any of this. We don't become an FIU, we don't integrate with Setu, we don't depend on Fi MCP surviving. Mock data + (eventually) user-uploaded statements is the whole data story for v0 and likely v0.5. This isn't a limitation — it's the only reason this project is shippable solo.

---

## Where we sit

Plotting the field on two axes — *avoidance-friendly tone* vs *India context* — the intersection is empty:

|                              | India-native           | US/global              |
| ---------------------------- | ---------------------- | ---------------------- |
| **Avoidance-first tone**     | **(open — us)**, Kuber.AI maybe | Cleo            |
| **Engaged-user / dashboard** | Moneyview, Walnut, INDmoney, ET Money | ChatGPT Finance, Copilot, Monarch, Rocket, YNAB |

Caveats: Kuber.AI's actual product has now been validated against the claim — they claim the avoidance-friendly chat-native lane but built a dashboard with invasive Gmail permissions. The lane stays empty. Fi is omitted from the grid — they exited consumer in March 2026.

---

## How this landscape has already shaped [product.md](product.md)

Two stances in [product.md](product.md) were sharpened by this research and are now load-bearing, not incidental:

1. **"No live bank integration, ever (at least in v1)"** — reframed from a scope decision into a positioning lane. ChatGPT Finance *is* its Plaid integration. Fi died trying to own the data layer. "You don't have to connect anything, just drop in a statement" is a defensible lane against both.
2. **v0.5 promoted to the portfolio / real-data milestone** with Excel-first statement upload, PDF fallback. Bet aligned with where Indian banks are heading (HDFC/ICICI/SBI/Axis all ship Excel exports now), avoids the AA/FIU regulatory cliff, and matches the avoidant user's friction tolerance (one-time upload ≠ ongoing connection psychologically).

## Open follow-ups from this research

Not commitments — research tasks worth doing as the project progresses:

1. **Study Cleo tonally via secondary sources.** Not installable in India. Use App Store screenshots, YouTube walkthroughs, journalist reviews to extract the conversational texture without losing days to VPN setup. Note which moves feel avoidance-friendly vs which feel like engagement-bait.
2. ~~Investigate Kuber.AI~~ — done (2026-05-24). They claim the lane but haven't built it.
3. **Borrow [epiFi/fi-mcp-dev](https://github.com/epiFi/fi-mcp-dev)'s mock-data structure as a starting reference.** 25 pre-baked Indian financial profiles (debt-heavy, SIP-heavy, etc.) is more realistic than anything we'd invent in a sprint, and a useful sanity check for our canonical transaction schema.
4. **Eyeball a real HDFC Excel statement before any v0.5 design work.** 20 minutes of looking at real data beats a week of speculation.

---

## Open questions for further research

- What does Cleo's conversational design actually look like end-to-end? (install, document)
- Does Kuber.AI's product match its positioning? (install or screenshot review)
- Is OpenAI likely to launch Personal Finance internationally, and on what timeline? (likely answer: India is years away due to AA/FIU compliance overhead)
- Are any Indian banks shipping their own AI chat layer, or staying as data providers?
- If/when we want real data in v1+, is Setu actually the right partner, or has the AA-on-top-of layer consolidated by then?
