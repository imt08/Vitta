import json
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files


@dataclass(frozen=True)
class MerchantEntry:
    """A merchant or payee, with the identifiers real statements and SMS use for it."""

    key: str
    merchant: str  # the clean name processing would produce
    category: str
    # How it's normally paid from a bank account: upi, neft, imps, nach or bbps. A purchase
    # on a credit card always goes through as a card transaction instead.
    bank_channel: str
    upi_name: str | None = None  # the payee name in UPI narrations and SMS
    vpa: str | None = None  # its UPI ID
    payee: str | None = None  # the name on NEFT, IMPS, NACH and BBPS entries
    card_descriptor: str | None = None  # how it appears on a card statement
    note: str | None = None  # the remark a person or payroll usually adds

    @property
    def display_name(self) -> str:
        """The name a bank prints for it (UPI name, payee, or card descriptor)."""
        return self.upi_name or self.payee or self.card_descriptor or self.merchant.upper()


@lru_cache
def load_merchant_catalog() -> dict[str, MerchantEntry]:
    catalog_path = files("app.seed.data").joinpath("merchants.json")
    raw_entries = json.loads(catalog_path.read_text(encoding="utf-8"))
    return {raw["key"]: MerchantEntry(**raw) for raw in raw_entries}
