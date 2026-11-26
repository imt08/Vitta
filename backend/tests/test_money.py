from decimal import Decimal

import pytest

from app.domain.money import format_inr, rupees_to_paise


@pytest.mark.parametrize(
    ("rupees", "expected"),
    [
        ("0", 0),
        ("1234.56", 123456),
        (Decimal("-19.99"), -1999),
        (120000, 12000000),
    ],
)
def test_rupees_to_paise_is_exact(rupees: Decimal | int | str, expected: int) -> None:
    assert rupees_to_paise(rupees) == expected


def test_rupees_to_paise_rejects_floats() -> None:
    with pytest.raises(TypeError):
        rupees_to_paise(19.99)  # type: ignore[arg-type]


def test_rupees_to_paise_rejects_sub_paise_precision() -> None:
    with pytest.raises(ValueError):
        rupees_to_paise("1.001")


@pytest.mark.parametrize(
    ("paise", "expected"),
    [
        (0, "₹0.00"),
        (123456, "₹1,234.56"),
        (12345678, "₹1,23,456.78"),
        (-999, "-₹9.99"),
    ],
)
def test_format_inr_uses_indian_grouping(paise: int, expected: str) -> None:
    assert format_inr(paise) == expected
