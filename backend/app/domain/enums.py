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


class TransactionOrigin(StrEnum):
    """Where a transaction came from: a bank/card/SMS source, or typed in by the person."""

    IMPORTED = "imported"
    MANUAL = "manual"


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
    CASH = "cash"  # typed in by the person (Phase D, Step D3); no source text
    INTERNAL = "internal"  # card bill payments and transfers between the user's own accounts


class SourceKind(StrEnum):
    BANK_STATEMENT = "bank_statement"
    CARD_STATEMENT = "card_statement"
    SMS = "sms"
    UPI_NOTIFICATION = "upi_notification"


class Basis(StrEnum):
    """Where a number comes from. Unknown is never zero: a missing layer gives UNKNOWN."""

    DATA = "data"  # computed from documents or transactions
    USER_STATED = "user_stated"  # the person told us
    ESTIMATED = "estimated"  # derived with an assumption, said in the metric's note
    UNKNOWN = "unknown"  # can't be told from what we have


class MemberRelation(StrEnum):
    SELF = "self"
    SPOUSE = "spouse"
    CHILD = "child"
    PARENT = "parent"
    SIBLING = "sibling"
    OTHER = "other"


class AssetClass(StrEnum):
    EQUITY_MUTUAL_FUND = "equity_mutual_fund"
    DEBT_MUTUAL_FUND = "debt_mutual_fund"
    HYBRID_MUTUAL_FUND = "hybrid_mutual_fund"
    STOCK = "stock"
    ETF = "etf"
    FIXED_DEPOSIT = "fixed_deposit"
    RECURRING_DEPOSIT = "recurring_deposit"
    EPF = "epf"
    PPF = "ppf"
    NPS = "nps"
    GOLD = "gold"
    OTHER = "other"


class LoanKind(StrEnum):
    HOME = "home"
    CAR = "car"
    PERSONAL = "personal"
    EDUCATION = "education"
    CONSUMER_DURABLE = "consumer_durable"
    GOLD = "gold"
    OTHER = "other"


class PolicyKind(StrEnum):
    TERM_LIFE = "term_life"
    HEALTH = "health"
    PERSONAL_ACCIDENT = "personal_accident"
    CRITICAL_ILLNESS = "critical_illness"
    MOTOR = "motor"
    HOME = "home"
    # Insurance and investment mixed in one policy: usually costly as both.
    ENDOWMENT = "endowment"
    MONEY_BACK = "money_back"
    ULIP = "ulip"
