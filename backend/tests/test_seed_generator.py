import uuid
from datetime import date

import pytest

from app.seed.generator import generate_seed


def test_seed_generation_is_deterministic() -> None:
    user_id = uuid.UUID("11111111-1111-1111-1111-111111111111")
    first = generate_seed(user_id, "A", seed="stable", as_of=date(2026, 9, 15))
    second = generate_seed(user_id, "A", seed="stable", as_of=date(2026, 9, 15))

    assert first == second
    assert 400 <= len(first.transactions) <= 1200  # twelve months
    assert all("Transaction " not in row.description_raw for row in first.transactions)
    assert all(row.category for row in first.transactions)


def test_each_profile_has_a_distinct_financial_shape() -> None:
    user_id = uuid.UUID("22222222-2222-2222-2222-222222222222")
    generated = {
        code: generate_seed(user_id, code, seed="profiles", as_of=date(2026, 9, 15))
        for code in "ABCDE"
    }

    assert {len(seed.accounts) for seed in generated.values()} >= {2, 4}
    assert all(seed.card_statements for seed in generated.values())  # everyone has a card
    assert len({seed.profile_name for seed in generated.values()}) == 5


def test_unknown_profile_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown profile"):
        generate_seed(uuid.uuid4(), "unknown", as_of=date(2026, 9, 15))
