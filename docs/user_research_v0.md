# User Research — V0

*Last updated: 2026-06-14*

The plan for validating the avoidant-user thesis before v0 ships. This doc holds the research design (screener + conversation guide); raw notes and synthesis get their own files as they accumulate.

For *who we think the user is and why*, see [product.md](product.md). This doc is about *how we find out if we're right*.

---

## What we're trying to learn

Four distinct questions are worth answering. V0 research focuses on the first two; the rest come in a later round once the wedge is validated.

1. **Is the painful moment real, and what does it look like?** When does avoidance actually hurt these users? Surprise charges, end-of-month panic, a big decision they froze on? The wedge ("can I afford this?" + "where did my money go?") is built on assumptions about this moment — we need to hear it in users' own words.
2. **What have they tried, and why did they bounce off?** Validates the thesis that existing tools (Walnut, INDmoney, ET Money, etc.) assume an engaged user. If respondents say *"I downloaded Walnut and stopped opening it after a week"*, that's confirmation. If they say *"I never tried anything,"* that's a different kind of signal.
3. *(later round)* What does an avoidant user actually want — anxiety reduction or work removal? Open question in [product.md](product.md).
4. *(later round)* Would they upload a bank statement to get help? Validates the v0.5 bet.

---

## Design principles

A few rules the screener and conversation guide both follow:

- **Behavior over self-identification.** "When did you last check your balance?" filters; "do you feel overwhelmed by finances?" doesn't (everyone says yes — it's flattering and relatable).
- **Ask about pain before pitching the product.** Once respondents know what we're building, every later answer is contaminated by wanting to be helpful. Pain questions go first, product description comes after.
- **No leading the witness.** Avoid "do you wish there was an AI that...?" — that's a yes-machine. Ask what they do today and what they wish were different, let them name the gap.
- **The avoidant user is the hardest to recruit.** They will not fill out a long form, and they will skip a Zoom they don't see the point of. Keep the screener short, make the conversation feel like a chat, offer a small thank-you.

---

## Format

Two-stage hybrid:

1. **Screener form** (~3 min, 6 questions) — light context, behavioral filter, identifies the right 5–10 people and asks if they're willing to chat.
2. **Live conversation** (20–30 min, Zoom or in-person) — opens with pain questions, *then* a short product pitch, *then* reaction questions.

Target sample: 5–8 conversations. More is better, but 5 well-run conversations beat 20 surveys for this kind of question.

---

## Stage 1 — Screener form

**Intro text (top of form):**

> Hey — I'm building something in the personal-finance space for working professionals in India, and I'm trying to talk to a few people about how they actually deal with money day-to-day. This is a 3-minute form. If you're a fit, I'll ask if you're up for a 20-minute chat (no pitch, just listening).

That's the whole intro. It says *what space* (personal finance) and *who for* (working professionals in India), but doesn't say "for avoidant people" — that would self-select for people who want to be seen as avoidant, which isn't the same as actually being avoidant.

**Questions:**

1. **Age**
   - Under 22
   - 22–27
   - 28–33
   - 34–40
   - Over 40

2. **What's your work situation?**
   - Salaried (full-time job)
   - Freelance / consulting
   - Founder / self-employed
   - Student
   - Not currently working

3. **When did you last check your main bank account balance?**
   - Today or yesterday
   - Within the last week
   - Within the last month
   - Honestly, I can't remember
   - I check it multiple times a day

4. **How do you usually find out how much you spent last month?**
   - I track it in an app or spreadsheet
   - I roughly know because I think about it
   - I look at my bank statement when I need to
   - I don't really know
   - Other: ___

5. **In the last 6 months, has there been a moment where money stress actually got in the way of something — a decision, a purchase, sleep, a conversation?** (one or two sentences)
   - *(open text)*

6. **Would you be up for a 20-minute chat about this? No pitch, I'm just trying to understand how people actually handle this stuff.** If yes, drop your email or phone.
   - *(open text, optional)*

**What we're filtering for:**

- Q1: 22–33 is the bullseye, 34–40 is fine to include.
- Q2: salaried is the primary user; freelance/founder are interesting edge cases worth 1–2 conversations.
- Q3 + Q4: the *combination* is the avoidance signal. Someone who checks balance daily AND tracks in an app is the engaged user (skip). Someone who can't remember when they last checked AND doesn't know what they spent is the avoidant user (talk to). Someone who checks daily but doesn't track is anxiety-without-action (very interesting — talk to).
- Q5: the texture in this answer tells you more than Q1–Q4 combined. A vivid pain story = priority interview. A blank or generic answer = lower priority.

**Anti-patterns to avoid in the form:**

- ❌ "Do you feel overwhelmed by finances?" → everyone says yes
- ❌ "Would you use an AI that helps with your money?" → leading + everyone says yes to AI
- ❌ Long demographic section → avoidant users abandon it
- ❌ "What's your monthly income?" → high drop-off, and we don't need it for screening (discretionary spend behavior shows up in Q5 better than a number)

---

## Stage 2 — Live conversation guide

**Length:** 20–30 min. Hard stop at 30 — respect their time, and the best stuff is in the first 20 anyway.

**Format:** Recorded if they consent (always ask). Take light notes; don't type during their answers.

**Your job:** ask the question, then shut up. Silence is fine. The interesting answers come after the obvious one — wait for them.

### Part 1 — Warm-up (2 min)

Not real questions. Get them talking, lower the stakes.

- "Thanks for doing this. Just so it's clear — I'm not selling anything, I'm trying to understand how people actually deal with money so I can build something useful. Cool if I record this just for my own notes?"
- "Tell me a bit about what you do — work, where you live, that kind of thing."

### Part 2 — Pain and behavior, *before* any product context (10–12 min)

This is the most important section. Do not skip it, do not rush it, do not pitch the product yet.

- "Walk me through the last time you thought about money in a way that felt stressful or annoying. What was happening?"
  - *Follow-ups:* what did you do? did you tell anyone? did it resolve, or just go away?

- "When you want to know how much you've spent recently — say, this month — what do you actually do?"
  - *Follow-ups:* how often does that come up? does the answer ever surprise you?

- "Have you ever tried a budgeting or finance app? Walk me through what happened."
  - *Follow-ups:* what made you stop? was there a specific moment? what would've kept you going?
  - *If they've never tried one:* what stopped you from trying?

- "When you have to make a money decision that feels big — buying something expensive, taking a trip, a big EMI — how do you decide?"
  - *Follow-ups:* who do you ask? do you regret decisions later? what would make this easier?

- "Is there anything about your money situation you wish you understood better, but haven't gotten around to figuring out?"
  - *This is the question that surfaces the avoidance gap most directly. Let them sit with it.*

#### Money rhythm — what "normal" looks like between the painful moments

The questions above are about *moments of stress*. These are about steady-state behavior. Avoidance shows up differently here — not as panic, but as a quiet drift away from money decisions.

- "When your salary lands, walk me through what happens to it over the month. Where does it go, and how fast?"
  - *Listen for: does it disappear in week one? sit in checking? auto-route to SIPs/PF? get eaten by rent + EMIs before they see it? Someone with 95% committed-on-arrival has a very different product need than someone with ₹40K of monthly slack.*

- "A month after payday, where does most of your money sit?"
  - *Reframed "do you save?" — avoids the self-flattering answer. "I have an SIP" is invisible saving (someone set it up, often parents/employer); "it's just in my account" is non-saving; "I move some to a separate account on the 1st" is active saving. Different relationships entirely.*

- "Have you ever set a money goal — even informally, even just in your head? What happened with it?"
  - *Critical: phrasing lets "I've never really set one" be a valid answer, not a shameful one. That answer is itself the data. If they have set one, follow up: did you tell anyone? did you track it? when did you stop thinking about it?*

- "If something unexpected cost you ₹20K next week — not an emergency, just something you wanted — how would you handle it?"
  - *Tests their actual relationship with discretionary spend. "I'd put it on the credit card and figure it out" vs "I'd check my account first" vs "I just wouldn't, I can't think about money that way" are three completely different users.*

### Part 3 — Product context (2 min)

Now share what you're building, briefly. Read it; don't improvise.

> "Here's what I'm working on, and I want your honest reaction. I'm building something that's basically a chat — you message it like a friend, and it can answer questions about your money. Stuff like 'can I afford this?' or 'where did my ₹50K go last month?' You'd upload a bank statement once in a while; you wouldn't connect your bank account or anything like that. It's meant for people who know they should be more on top of their finances but find the whole thing exhausting."

That's it. Don't oversell. Don't show mockups.

### Part 4 — Reaction (5–8 min)

- "First gut reaction — does any part of that sound useful, or not really?"
  - *Watch for polite enthusiasm. "Sounds cool!" is not data. Push: "what specifically?"*

- "If you imagine yourself actually using this — when would you open it? What would have to be true for you to message it?"
  - *This separates "sounds nice in theory" from "I'd actually use this." Most won't have a good answer; that's a signal.*

- "What feels off, or wouldn't work for you?"
  - *Always ask this. People are conflict-avoidant in interviews; you have to invite the critique explicitly.*

- "If a friend told you they were using something like this, what would you assume about them?"
  - *Indirect way to surface stigma / status concerns around finance tools.*

### Part 5 — Close (1 min)

- "Anyone else you know I should talk to?" (snowball recruitment)
- "Can I come back to you in a few months when there's something to show?"
- Thank them. Send the thank-you (small gift card / coffee) within 24 hours.

---

## What good signal looks like

A few examples of answers that would meaningfully validate or invalidate the thesis:

**Validating signal:**
- *"I downloaded Walnut, used it for two weeks, then stopped opening it because categorizing every transaction felt like homework."* → confirms engaged-user-tool bounce
- *"I genuinely don't know where my money goes. I make decent money and I'm always broke by the 25th and I can't tell you why."* → core avoidant user, exact pain
- *"I almost didn't book the Goa trip because I wasn't sure if I could afford it, and then I felt stupid for not knowing."* → "can I afford this" wedge validated emotionally, not just transactionally

**Invalidating signal:**
- *"I have a spreadsheet I update weekly, I know exactly where my money goes."* → not our user, skip
- *"I'd never trust an AI with my financial data."* → if this comes up 4/5 times, the upload model itself is in question
- *"I'd just ask ChatGPT."* → if this comes up repeatedly, our positioning vs. ChatGPT needs a real answer

**Ambiguous signal worth pulling on:**
- *"I'd use it if it was free."* → likely polite-enthusiasm, not real intent. Push for *when* they'd open it.
- *"This sounds like something my [friend / partner / sibling] would use."* → classic deflection. They're saying *"not me."* Note it, don't argue.

---

## After the conversations

Plan for synthesis once 5–8 conversations are done:

1. **Raw notes file per conversation** — don't synthesize while interviewing. Capture quotes verbatim where possible.
2. **Pattern doc** — cluster what came up repeatedly. What surprised you? What did everyone say that you expected, and what did nobody say that you expected?
3. **Update [product.md](product.md)** — the user description should get sharper after this, not vaguer. If it gets vaguer, the research worked (you held assumptions too tightly) and the doc needs to admit what you don't yet know.
4. **Update the open questions in [product.md](product.md)** — "anxiety reduction vs work removal" and "long-term product shape" should both be more answerable after this round.

The goal is not to confirm what's in [product.md](product.md). The goal is to find out where it's wrong while it's still cheap to change.
