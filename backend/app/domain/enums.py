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
