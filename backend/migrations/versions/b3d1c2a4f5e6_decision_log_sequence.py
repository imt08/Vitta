"""order decision-log events by a per-turn sequence

Timestamps tie on coarse clocks, which made event order within a turn random.

Revision ID: b3d1c2a4f5e6
Revises: e652a4a11b45
Create Date: 2026-11-26 18:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b3d1c2a4f5e6"
down_revision: Union[str, None] = "e652a4a11b45"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "agent_decision_logs",
        sa.Column("sequence", sa.Integer(), nullable=False, server_default="0"),
    )
    op.execute(
        """
        UPDATE agent_decision_logs AS d
        SET sequence = ordered.rn
        FROM (
            SELECT id, ROW_NUMBER() OVER (PARTITION BY turn_id ORDER BY created_at, id) AS rn
            FROM agent_decision_logs
        ) AS ordered
        WHERE d.id = ordered.id
        """
    )
    op.alter_column("agent_decision_logs", "sequence", server_default=None)
    op.drop_index("ix_decision_logs_turn_created", table_name="agent_decision_logs")
    op.create_unique_constraint(
        "uq_decision_logs_turn_sequence", "agent_decision_logs", ["turn_id", "sequence"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_decision_logs_turn_sequence", "agent_decision_logs", type_="unique")
    op.create_index(
        "ix_decision_logs_turn_created", "agent_decision_logs", ["turn_id", "created_at"]
    )
    op.drop_column("agent_decision_logs", "sequence")
