import argparse
import asyncio

from sqlalchemy import select

from app.config import get_settings
from app.db.models import User
from app.db.session import Database
from app.seed.profiles import PROFILES
from app.seed.service import seed_user


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create and seed a local development user")
    parser.add_argument("--email", default="dev@example.com")
    parser.add_argument("--auth0-id", default="dev|local")
    parser.add_argument("--name", default="Local Developer")
    parser.add_argument("--profile", choices=sorted(PROFILES), default="A")
    return parser.parse_args()


async def run() -> None:
    args = parse_args()
    database = Database(get_settings().database_url)
    try:
        async with database.session_factory() as session:
            user = await session.scalar(select(User).where(User.auth0_id == args.auth0_id))
            if user is None:
                user = User(auth0_id=args.auth0_id, email=args.email, name=args.name)
                session.add(user)
                await session.flush()

            result = await seed_user(session, user.id, args.profile)
            await session.commit()
            print(
                f"user_id={user.id} profile={result.profile_code} "
                f"accounts={result.account_count} transactions={result.transaction_count} "
                f"bills={result.bill_count} already_seeded={result.already_seeded}"
            )
    finally:
        await database.close()


if __name__ == "__main__":
    asyncio.run(run())
