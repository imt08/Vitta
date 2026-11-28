# Models, free tokens and pricing

*Last checked: 2026-11-27. Prices and the free list change, so re-check the [pricing page](https://developers.openai.com/api/docs/pricing) and **Settings → Data controls → Sharing** before relying on these numbers.*

## How we pay for LLM calls

The OpenAI org is on the **Build** tier ($5 prepaid credit, expires 2027-12-01, auto-recharge **off**, so it never charges the card again). It's enrolled in OpenAI's **complimentary daily tokens for sharing data**, for the `vitta-dev` project only.

- Free tokens reset daily at 00:00 UTC. Usage beyond them, or on models not on the list, is billed from the $5 at the standard rates below.
- **Embeddings are not covered.** `text-embedding-3-small` is always billed, but at $0.02 per 1M tokens that's cents a month.
- OpenAI uses shared traffic for training. Fine for v0 mock data. **Turn sharing off before any real bank data** ([plan §8, step 0](plan.md#8-after-v0--v05)).

### Models on the free list (from our Sharing page)

| Daily free allowance | Models |
|---|---|
| **250K tokens/day** (large group) | gpt-5.4, gpt-5.2, gpt-5.1, gpt-5, gpt-4.1, gpt-4o, o1, o3 |
| **2.5M tokens/day** (small group) | gpt-5.4-mini, gpt-5.4-nano, gpt-5-mini, gpt-5-nano, gpt-4.1-mini, gpt-4.1-nano, gpt-4o-mini, o3-mini, o4-mini |

**Not free:** gpt-5.5, gpt-5.6, gpt-6.x and anything else not listed. These are billed at full price from the first token.

## Profiles

Set with `MODEL_PROFILE` in `backend/.env.local`, or per eval run with `--profile`. The profiles themselves are defined in code, in [config.py](../backend/app/config.py) (`MODEL_PROFILES`).

| Profile | Heavy model (planning, replies) | Fast model (intent, memory extraction) | Use it for |
|---|---|---|---|
| **`cheap`** (default) | gpt-5.4-nano | gpt-5-nano | Development, debugging, running the evals while building. Both models draw on the 2.5M/day pool. |
| **`quality`** | gpt-5.4 | gpt-5.4-mini | Evaluating the product: judging reply quality, demo runs, friendly users. Heavy calls draw on the 250K/day pool. |

```text
uv run python -m evals.run --model openai                      # cheap
uv run python -m evals.run --model openai --profile quality -v # evaluate the product
uv run python -m evals.run --model openai --prompt v0.1         # compare an older prompt
```

The prompt version (`prompts/system_<version>.md`) is set in code, in `Tuning.prompt_version` in [config.py](../backend/app/config.py), and can't be set from an env file. (A stale `PROMPT_VERSION=v0.1` in `.env.local` once made "v0.2" runs use v0.1; that key is now rejected at startup.) To try another version for one eval run, use `--prompt v0.1`. The eval summary line names the version.

Typical usage on `quality`: about 6–10K tokens per turn, about 190–200K per full eval run. More than one full quality run a day goes past the 250K free big-model tokens.

To try a specific model, add a profile to `MODEL_PROFILES` (only models from the free list above). There's no env override for individual models.

The CI evals use neither: they run the deterministic `LocalAgentModel`, which needs no key and costs nothing.

## Standard prices (per 1M tokens, if we go over the free allowance)

| Model | Input | Cached input | Output | Notes |
|---|---|---|---|---|
| gpt-5.4 | $2.50 | $0.25 | $15.00 | Prompts over 272K tokens cost 2× input, 1.5× output |
| gpt-5.4-mini | $0.75 | $0.075 | $4.50 | |
| gpt-5.4-nano | $0.20 | $0.02 | $1.25 | The dated snapshot `gpt-5.4-nano-2026-03-17` is marked deprecated; the alias is what we use |
| gpt-5-mini | $0.25 | $0.025 | $2.00 | Marked deprecated by OpenAI |
| gpt-5-nano | $0.05 | $0.005 | $0.40 | Cheapest on the list |
| gpt-5.5 *(not free)* | $5.00 | $0.50 | $30.00 | Our old default. Avoid. |
| text-embedding-3-small | $0.02 | — | — | Always billed |

The Batch API is roughly half these prices. That's an option for large offline eval runs later.

**Sources:** [OpenAI pricing](https://developers.openai.com/api/docs/pricing) · [gpt-5.4](https://developers.openai.com/api/docs/models/gpt-5.4) · [gpt-5.4-mini](https://developers.openai.com/api/docs/models/gpt-5.4-mini) · [gpt-5.4-nano](https://developers.openai.com/api/docs/models/gpt-5.4-nano) · [gpt-5-nano](https://developers.openai.com/api/docs/models/gpt-5-nano) · [gpt-5-mini](https://developers.openai.com/api/docs/models/gpt-5-mini) · [gpt-5.5](https://developers.openai.com/api/docs/models/gpt-5.5) · [text-embedding-3-small](https://developers.openai.com/api/docs/models/text-embedding-3-small) · [data-sharing programme](https://help.openai.com/en/articles/10306912-sharing-feedback-evaluation-and-fine-tuning-data-and-api-inputs-and-outputs-with-openai)

## If the free programme ends

OpenAI gives 30 days' notice. Fallbacks, from the 2026-11-26 research: Gemini API free tier (no card; needs a Chat Completions adapter), Microsoft for Startups ($200 Azure credit on signup, more after approval), AWS Activate ($1,000; may need a company website).
