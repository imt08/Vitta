from enum import StrEnum


class AccountKind(StrEnum):
    SAVINGS = "savings"
    CURRENT = "current"
    CREDIT_CARD = "credit_card"
    WALLET = "wallet"


class BillFrequency(StrEnum):
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    YEARLY = "yearly"


class DataSource(StrEnum):
    INFERRED = "inferred"
    USER_STATED = "user_stated"
    SYSTEM_INFERRED = "system_inferred"


class GoalStatus(StrEnum):
    ACTIVE = "active"
    COMPLETED = "completed"
    ABANDONED = "abandoned"


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"


class MemoryKind(StrEnum):
    COMMITMENT = "commitment"
    PREFERENCE = "preference"
    PATTERN = "pattern"
    CONTEXT = "context"


class MemoryStatus(StrEnum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    ARCHIVED = "archived"


class EmbeddingStatus(StrEnum):
    PENDING = "pending"
    READY = "ready"
    FAILED = "failed"


class AgentTurnStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class CategorySource(StrEnum):
    LLM = "llm"
    MANUAL_OVERRIDE = "manual_override"
    CATALOG = "catalog"


class TransactionChannel(StrEnum):
    """How money moved, as stated in the source text."""

    UPI = "upi"
    CARD = "card"  # a card swipe or online card payment
    NEFT = "neft"
    IMPS = "imps"
    NACH = "nach"  # auto-debit mandates: EMIs, SIPs, insurance premiums
    BBPS = "bbps"  # bill payments: electricity, postpaid
    STANDING_INSTRUCTION = "standing_instruction"  # recurring card charges (subscriptions)
    CARD_CHARGES = "card_charges"  # finance charges, fees and their GST, on a card statement
    INTERNAL = "internal"  # card bill payments and transfers between the user's own accounts


class SourceKind(StrEnum):
    BANK_STATEMENT = "bank_statement"
    CARD_STATEMENT = "card_statement"
    SMS = "sms"
    UPI_NOTIFICATION = "upi_notification"
