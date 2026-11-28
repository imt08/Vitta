"""add memories.due_on for commitment due dates

Revision ID: c7a9e1f2d3b4
Revises: b3d1c2a4f5e6
Create Date: 2026-11-28 12:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c7a9e1f2d3b4"
down_revision: Union[str, None] = "b3d1c2a4f5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("memories", sa.Column("due_on", sa.Date(), nullable=True))
    op.create_index(
        "ix_memories_user_status_due", "memories", ["user_id", "status", "due_on"]
    )


def downgrade() -> None:
    op.drop_index("ix_memories_user_status_due", table_name="memories")
    op.drop_column("memories", "due_on")
