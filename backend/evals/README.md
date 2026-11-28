# Agent evals

Scripted conversations that run through the real agent graph, `ConversationService`, decision logs and memory. They check what each turn *did* (intent, tools called, memories read or written, goals created, reply shape), read from the decision log.

```text
uv run python -m evals.run                        # all scenarios, deterministic local model (CI)
uv run python -m evals.run --model openai -v      # real model, cheap profile (see docs/models.md)
uv run python -m evals.run --model openai --profile quality -v  # better models, for judging the product
uv run python -m evals.run savings_then_purchase --persona A
uv run python -m evals.run --strict               # also fail when a known gap starts passing
```

Every turn and opener also gets `amounts_grounded: true` by default (see `DEFAULT_TURN_CHECKS` in [run.py](run.py)): any rupee amount in a reply that does not match the data fails the turn.

Each persona run uses a fresh in-memory SQLite database and an in-memory vector store, so only `--model openai` calls anything external. Results are saved to `evals/results/` (gitignored) unless you pass `--no-save`.

## Outcomes

| Status | Meaning |
|---|---|
| `PASS` | Every check passed. |
| `FAIL` | A check failed that no known gap explains. CI fails. |
| `XFAIL` | Only checks marked as a known gap failed. Expected until that gap is fixed. |
| `XPASS` | A check marked as a known gap passed. The gap may be fixed: remove the marker. |

Gap IDs (G1, G2, …) are the gaps table in [docs/plan.md](../../docs/plan.md#3-status-snapshot-as-of-2026-11-26). Mark individual checks, not whole turns, so unrelated failures still surface:

```yaml
known_gaps:
  G1: [goals_extracted_min]
```

## Writing scenarios

One YAML file per scenario in `scenarios/`. The format is documented at the top of [scenario.py](scenario.py), and every check key at the top of [checks.py](checks.py). Unknown keys are errors, so a typo can't pass silently.

- **`expect`**: runs with both models. Use only for things the deterministic `LocalAgentModel` can do (keyword intents such as "afford" or "where did my money go").
- **`expect_openai`**: runs only with `--model openai`. Use for anything that needs judgment: natural phrasing, which tools to plan, what the reply mentions.
- **Sessions are separate conversations**, so a second session tests cross-session memory the way a returning user would.

## What the local model can't show

`LocalAgentModel` never plans more than one tool and never loops, so G3 (tool loop) and G4 (`search_memories`) only show up with `--model openai`. Their fixes are covered by unit tests too.
