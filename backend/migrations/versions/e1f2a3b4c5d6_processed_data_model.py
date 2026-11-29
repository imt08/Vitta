"""processed data model: account identity, transaction channel/counterparty/reference,
transaction sources and card statements (Phase C, Step C1)

Revision ID: e1f2a3b4c5d6
Revises: d4e8f1a2b3c5
Create Date: 2026-11-29 10:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e1f2a3b4c5d6"
down_revision: Union[str, None] = "d4e8f1a2b3c5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("accounts", sa.Column("institution", sa.String(80), nullable=True))
    op.add_column("accounts", sa.Column("account_mask", sa.String(8), nullable=True))
    op.add_column("accounts", sa.Column("credit_limit_paise", sa.BigInteger(), nullable=True))
    op.add_column("accounts", sa.Column("statement_day", sa.Integer(), nullable=True))

    op.add_column("transactions", sa.Column("channel", sa.String(20), nullable=True))
    op.add_column("transactions", sa.Column("counterparty", sa.String(255), nullable=True))
    op.add_column("transactions", sa.Column("reference", sa.String(64), nullable=True))

    op.create_table(
        "transaction_sources",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "transaction_id",
            sa.Uuid(),
            sa.ForeignKey("transactions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("sender", sa.String(60), nullable=True),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_transaction_sources_transaction", "transaction_sources", ["transaction_id"]
    )

    op.create_table(
        "card_statements",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("total_due_paise", sa.BigInteger(), nullable=False),
        sa.Column("minimum_due_paise", sa.BigInteger(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("account_id", "period_end", name="uq_card_statement_period"),
    )
    op.create_index("ix_card_statements_user_due", "card_statements", ["user_id", "due_date"])


def downgrade() -> None:
    op.drop_index("ix_card_statements_user_due", table_name="card_statements")
    op.drop_table("card_statements")
    op.drop_index("ix_transaction_sources_transaction", table_name="transaction_sources")
    op.drop_table("transaction_sources")
    for column in ("reference", "counterparty", "channel"):
        op.drop_column("transactions", column)
    for column in ("statement_day", "credit_limit_paise", "account_mask", "institution"):
        op.drop_column("accounts", column)
