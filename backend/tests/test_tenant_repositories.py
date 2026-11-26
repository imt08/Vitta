import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models import Account, AgentTurn, Conversation, User
from app.domain.enums import AccountKind, AgentTurnStatus
from app.repositories.accounts import AccountRepository


@pytest.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


async def test_account_repository_cannot_cross_tenants(session_factory) -> None:
    first_user = User(auth0_id="auth0|first", email="first@example.com")
    second_user = User(auth0_id="auth0|second", email="second@example.com")

    async with session_factory() as session:
        session.add_all([first_user, second_user])
        await session.flush()
        first_account = Account(
            user_id=first_user.id,
            name="HDFC Savings",
            kind=AccountKind.SAVINGS,
            current_balance_paise=5_000_000,
        )
        second_account = Account(
            user_id=second_user.id,
            name="ICICI Savings",
            kind=AccountKind.SAVINGS,
            current_balance_paise=9_000_000,
        )
        session.add_all([first_account, second_account])
        await session.commit()

        first_repository = AccountRepository(session, first_user.id)

        assert [account.id for account in await first_repository.list()] == [first_account.id]
        assert await first_repository.get(second_account.id) is None


async def test_account_repository_requires_explicit_user_scope(session_factory) -> None:
    async with session_factory() as session:
        with pytest.raises(TypeError):
            AccountRepository(session)  # type: ignore[call-arg]


async def test_only_one_cold_start_is_allowed_per_conversation(session_factory) -> None:
    async with session_factory() as session:
        user = User(auth0_id="auth0|cold-start", email="cold-start@example.com")
        session.add(user)
        await session.flush()
        conversation = Conversation(user_id=user.id)
        session.add(conversation)
        await session.flush()

        session.add(
            AgentTurn(
                user_id=user.id,
                conversation_id=conversation.id,
                cold_start=True,
                status=AgentTurnStatus.COMPLETED,
            )
        )
        await session.commit()

        session.add(
            AgentTurn(
                user_id=user.id,
                conversation_id=conversation.id,
                cold_start=True,
                status=AgentTurnStatus.COMPLETED,
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()


async def test_only_one_turn_can_be_in_flight_per_conversation(session_factory) -> None:
    async with session_factory() as session:
        user = User(auth0_id="auth0|inflight", email="inflight@example.com")
        session.add(user)
        await session.flush()
        conversation = Conversation(user_id=user.id)
        session.add(conversation)
        await session.flush()

        session.add(
            AgentTurn(
                user_id=user.id,
                conversation_id=conversation.id,
                status=AgentTurnStatus.RUNNING,
            )
        )
        await session.commit()

        session.add(
            AgentTurn(
                user_id=user.id,
                conversation_id=conversation.id,
                status=AgentTurnStatus.PENDING,
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()
