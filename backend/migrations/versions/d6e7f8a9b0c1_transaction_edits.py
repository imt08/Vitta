"""the person's own changes to transactions: origin, note, excluded, edited, and merchant
category rules (Phase D, Step D3)

Revision ID: d6e7f8a9b0c1
Revises: c5d6e7f8a9b0
Create Date: 2026-12-07 18:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d6e7f8a9b0c1"
down_revision: Union[str, None] = "c5d6e7f8a9b0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "transactions",
        sa.Column("origin", sa.String(20), server_default="imported", nullable=False),
    )
    op.add_column("transactions", sa.Column("note", sa.Text(), nullable=True))
    op.add_column(
        "transactions", sa.Column("excluded_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "transactions", sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_table(
        "category_rules",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("merchant", sa.String(255), nullable=False),
        sa.Column("category", sa.String(80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "merchant", name="uq_category_rule"),
    )


def downgrade() -> None:
    op.drop_table("category_rules")
    op.drop_column("transactions", "edited_at")
    op.drop_column("transactions", "excluded_at")
    op.drop_column("transactions", "note")
    op.drop_column("transactions", "origin")
