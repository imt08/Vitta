import argparse
import asyncio
import sys

from sqlalchemy import select

from app.config import get_settings
from app.db.models import User
from app.db.session import Database
from app.domain.money import rupees_to_paise
from app.tools.finance import analyze_spending, get_balance, simulate_purchase
from app.tools.schemas import (
    AnalyzeSpendingInput,
    EmptyInput,
    SimulatePurchaseInput,
    SpendingWindow,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Inspect deterministic finance-tool output")
    parser.add_argument("--auth0-id", default="dev|local")
    parser.add_argument("--purchase-rupees", default="25000")
    return parser.parse_args()


async def run() -> None:
    args = parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    database = Database(get_settings().database_url)
    try:
        async with database.session_factory() as session:
            user = await session.scalar(select(User).where(User.auth0_id == args.auth0_id))
            if user is None:
                raise SystemExit(
                    f"No user found for auth0_id={args.auth0_id!r}; run seed_user first"
                )

            balance = await get_balance(user.id, EmptyInput(), session)
            analysis = await analyze_spending(
                user.id,
                AnalyzeSpendingInput(window=SpendingWindow.LAST_6_MONTHS),
                session,
            )
            affordability = await simulate_purchase(
                user.id,
                SimulatePurchaseInput(amount_paise=rupees_to_paise(args.purchase_rupees)),
                session,
            )

            print("BALANCE")
            print(balance.model_dump_json(indent=2))
            print("PATTERNS")
            print(
                "\n".join(pattern.model_dump_json() for pattern in analysis.patterns_detected)
                or "none"
            )
            print("AFFORDABILITY")
            print(affordability.model_dump_json(indent=2))
    finally:
        await database.close()


if __name__ == "__main__":
    asyncio.run(run())
