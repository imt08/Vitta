import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    false,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin, utc_now
from app.domain.enums import (
    AccountKind,
    AgentTurnStatus,
    BillFrequency,
    CategorySource,
    DataSource,
    EmbeddingStatus,
    GoalStatus,
    MemoryKind,
    MemoryStatus,
    MessageRole,
)

JSONType = JSON().with_variant(JSONB(), "postgresql")


def enum_type(enum_class: type[Any], name: str) -> Enum:
    return Enum(
        enum_class,
        name=name,
        native_enum=False,
        validate_strings=True,
        values_callable=lambda members: [member.value for member in members],
    )


class User(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "users"

    auth0_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    name: Mapped[str | None] = mapped_column(String(255))
    seeded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # May see the decision-log inspector in production. Set at sync from DEV_EMAILS.
    is_dev: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )
    # The monthly amount the user wants to save (SIPs and transfers into savings count).
    # None until they set one; Vitta then suggests 20% of usual income.
    savings_target_paise: Mapped[int | None] = mapped_column(BigInteger)


class Account(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "accounts"
    __table_args__ = (
        Index("ix_accounts_user_id", "user_id"),
        CheckConstraint("current_balance_paise >= 0", name="ck_accounts_balance_nonnegative"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[AccountKind] = mapped_column(enum_type(AccountKind, "account_kind"))
    # Savings/current/wallet balances are available funds. Credit-card balances are
    # outstanding debt. Both are stored as non-negative paise and interpreted by kind.
    current_balance_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    # What statements and SMS identify an account by: the bank and the last 4 digits.
    institution: Mapped[str | None] = mapped_column(String(80))
    account_mask: Mapped[str | None] = mapped_column(String(8))
    # Credit cards only: the limit, and the day of the month each statement is generated.
    credit_limit_paise: Mapped[int | None] = mapped_column(BigInteger)
    statement_day: Mapped[int | None] = mapped_column(Integer)


class Transaction(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "transactions"
    __table_args__ = (
        Index("ix_transactions_user_occurred", "user_id", "occurred_at"),
        Index("ix_transactions_user_category_occurred", "user_id", "category", "occurred_at"),
        Index("ix_transactions_user_merchant", "user_id", "merchant"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    description_raw: Mapped[str] = mapped_column(Text, nullable=False)
    description_clean: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(80))
    category_confidence: Mapped[float | None] = mapped_column(Float)
    merchant: Mapped[str | None] = mapped_column(String(255))
    is_recurring: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # How the money moved (TransactionChannel), who was on the other side (a UPI ID, payee or
    # card merchant string), and the bank's reference (UPI ref, UTR, NACH ref). All three are
    # in the source text; processing only pulls them out.
    channel: Mapped[str | None] = mapped_column(String(20))
    counterparty: Mapped[str | None] = mapped_column(String(255))
    reference: Mapped[str | None] = mapped_column(String(64))
    transaction_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONType, default=dict, nullable=False
    )


class TransactionSource(UUIDPrimaryKeyMixin, Base):
    """One original record a transaction was built from, kept verbatim.

    A single payment can arrive several times (a UPI app notification, a bank SMS, then a
    statement line). Processing merges them into one transaction and keeps each source here,
    so every number can be checked against what the bank actually said.
    """

    __tablename__ = "transaction_sources"
    __table_args__ = (Index("ix_transaction_sources_transaction", "transaction_id"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(30), nullable=False)  # SourceKind
    # SMS sender ID ("AD-HDFCBK"), notifying app ("Google Pay"), or the statement's bank.
    sender: Mapped[str | None] = mapped_column(String(60))
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CardStatement(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """A credit card statement's summary, as printed on it."""

    __tablename__ = "card_statements"
    __table_args__ = (
        UniqueConstraint("account_id", "period_end", name="uq_card_statement_period"),
        Index("ix_card_statements_user_due", "user_id", "due_date"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    total_due_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    minimum_due_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)


class DailySummary(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """One end-of-day note per user per day, kept so it's written once, not on every visit.

    `facts_key` is a fingerprint of the facts it was written from: when new transactions change
    them, the note is written again.
    """

    __tablename__ = "daily_summaries"
    __table_args__ = (UniqueConstraint("user_id", "day", name="uq_daily_summary_day"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    day: Mapped[date] = mapped_column(Date, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False)  # "model" or "template"
    facts: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    facts_key: Mapped[str] = mapped_column(String(64), nullable=False)


class BudgetLine(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """One envelope of the user's monthly budget (app/tools/budget.py lists the envelopes)."""

    __tablename__ = "budget_lines"
    __table_args__ = (UniqueConstraint("user_id", "envelope", name="uq_budget_line_envelope"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    envelope: Mapped[str] = mapped_column(String(40), nullable=False)
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # "proposed": Vitta's suggestion, kept when the user accepted or changed another line.
    # "user": an amount the user chose.
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class Bill(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "bills"
    __table_args__ = (Index("ix_bills_user_next_expected", "user_id", "next_expected_at"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("accounts.id", ondelete="SET NULL")
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    frequency: Mapped[BillFrequency] = mapped_column(enum_type(BillFrequency, "bill_frequency"))
    next_expected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source: Mapped[DataSource] = mapped_column(enum_type(DataSource, "bill_source"))


class Goal(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "goals"
    __table_args__ = (Index("ix_goals_user_status", "user_id", "status"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    target_amount_paise: Mapped[int | None] = mapped_column(BigInteger)
    target_date: Mapped[date | None] = mapped_column(Date)
    # What the user said they had already saved towards it when the goal was set. Progress
    # adds the transfers into savings matched to the goal since then (app/tools/savings.py).
    progress_amount_paise: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[GoalStatus] = mapped_column(
        enum_type(GoalStatus, "goal_status"), default=GoalStatus.ACTIVE, nullable=False
    )
    source: Mapped[DataSource] = mapped_column(enum_type(DataSource, "goal_source"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class Conversation(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "conversations"
    __table_args__ = (Index("ix_conversations_user_last_message", "user_id", "last_message_at"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    last_message_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    title: Mapped[str | None] = mapped_column(String(255))


class Message(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "messages"
    __table_args__ = (Index("ix_messages_conversation_created", "conversation_id", "created_at"),)

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[MessageRole] = mapped_column(enum_type(MessageRole, "message_role"))
    content: Mapped[str] = mapped_column(Text, nullable=False)
    message_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONType, default=dict, nullable=False
    )


class Memory(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "memories"
    __table_args__ = (
        Index("ix_memories_user_kind_status", "user_id", "kind", "status"),
        Index("ix_memories_user_status_due", "user_id", "status", "due_on"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_memories_confidence"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[MemoryKind] = mapped_column(enum_type(MemoryKind, "memory_kind"))
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source_message_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("messages.id", ondelete="SET NULL")
    )
    last_referenced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[MemoryStatus] = mapped_column(
        enum_type(MemoryStatus, "memory_status"), default=MemoryStatus.ACTIVE, nullable=False
    )
    superseded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("memories.id", ondelete="SET NULL")
    )
    embedding_status: Mapped[EmbeddingStatus] = mapped_column(
        enum_type(EmbeddingStatus, "embedding_status"),
        default=EmbeddingStatus.PENDING,
        nullable=False,
    )
    qdrant_point_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    # For commitments: the India date the user said they'd do it ("on the 25th"), parsed in
    # code. Lets the agent bring up commitments that are due soon without a notification system.
    due_on: Mapped[date | None] = mapped_column(Date)


class AgentTurn(UUIDPrimaryKeyMixin, Base):
    """A durable unit of idempotency, locking, and observability for one agent run."""

    __tablename__ = "agent_turns"
    __table_args__ = (
        UniqueConstraint("conversation_id", "idempotency_key", name="uq_turn_idempotency_key"),
        Index("ix_agent_turns_user_started", "user_id", "started_at"),
        Index(
            "uq_agent_turns_one_inflight",
            "conversation_id",
            unique=True,
            postgresql_where=text("status IN ('pending', 'running')"),
            sqlite_where=text("status IN ('pending', 'running')"),
        ),
        Index(
            "uq_agent_turns_one_cold_start",
            "conversation_id",
            unique=True,
            postgresql_where=text("cold_start = true"),
            sqlite_where=text("cold_start = 1"),
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    idempotency_key: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    trigger_message_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("messages.id", ondelete="SET NULL")
    )
    response_message_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("messages.id", ondelete="SET NULL")
    )
    cold_start: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[AgentTurnStatus] = mapped_column(
        enum_type(AgentTurnStatus, "agent_turn_status"),
        default=AgentTurnStatus.PENDING,
        nullable=False,
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(100))
    error_message: Mapped[str | None] = mapped_column(Text)


class AgentDecisionLog(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "agent_decision_logs"
    __table_args__ = (
        UniqueConstraint("turn_id", "sequence", name="uq_decision_logs_turn_sequence"),
        Index("ix_decision_logs_user_conversation", "user_id", "conversation_id"),
    )

    turn_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agent_turns.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("messages.id", ondelete="SET NULL")
    )
    node: Mapped[str] = mapped_column(String(100), nullable=False)
    # Kept as a bounded string so new structured event kinds do not require a DB migration.
    event_kind: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    # Order of events within a turn. Timestamps alone tie on coarse clocks (e.g. Windows).
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)


class TransactionCategoryCache(Base):
    __tablename__ = "transaction_category_cache"

    normalized_description: Mapped[str] = mapped_column(Text, primary_key=True)
    description_clean: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    merchant: Mapped[str] = mapped_column(String(255), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    source: Mapped[CategorySource] = mapped_column(
        enum_type(CategorySource, "category_source"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )
