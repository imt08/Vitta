import json
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files


@dataclass(frozen=True)
class MerchantEntry:
    key: str
    merchant: str
    category: str
    descriptions: tuple[str, ...]


@lru_cache
def load_merchant_catalog() -> dict[str, MerchantEntry]:
    catalog_path = files("app.seed.data").joinpath("merchants.json")
    raw_entries = json.loads(catalog_path.read_text(encoding="utf-8"))
    return {
        raw["key"]: MerchantEntry(
            key=raw["key"],
            merchant=raw["merchant"],
            category=raw["category"],
            descriptions=tuple(raw["descriptions"]),
        )
        for raw in raw_entries
    }
