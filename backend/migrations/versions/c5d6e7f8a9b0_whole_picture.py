"""the whole financial picture: households, holdings, loans, insurance, user facts and
metric snapshots (Phase D, Step D1)

Revision ID: c5d6e7f8a9b0
Revises: b4c5d6e7f8a9
Create Date: 2026-12-07 12:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c5d6e7f8a9b0"
down_revision: Union[str, None] = "b4c5d6e7f8a9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def _id() -> sa.Column:
    return sa.Column("id", sa.Uuid(), primary_key=True)


def _user() -> sa.Column:
    return sa.Column(
        "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )


def _created() -> sa.Column:
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)


def upgrade() -> None:
    op.create_table(
        "households", _id(), sa.Column("name", sa.String(120), nullable=False), _created()
    )
    op.add_column(
        "users",
        sa.Column(
            "household_id",
            sa.Uuid(),
            sa.ForeignKey("households.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_table(
        "household_members",
        _id(),
        sa.Column(
            "household_id",
            sa.Uuid(),
            sa.ForeignKey("households.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("relation", sa.String(20), nullable=False),
        sa.Column("birth_year", sa.Integer()),
        sa.Column("is_dependent", sa.Boolean(), nullable=False),
        sa.Column("earns", sa.Boolean(), nullable=False),
        _created(),
    )
    op.create_index("ix_household_members_household", "household_members", ["household_id"])
    op.create_table(
        "holdings",
        _id(),
        _user(),
        sa.Column("asset_class", sa.String(40), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("identifier", sa.String(64)),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("goal_id", sa.Uuid(), sa.ForeignKey("goals.id", ondelete="SET NULL")),
        sa.Column("opened_on", sa.Date()),
        _created(),
    )
    op.create_index("ix_holdings_user", "holdings", ["user_id"])
    op.create_table(
        "holding_values",
        _id(),
        sa.Column(
            "holding_id",
            sa.Uuid(),
            sa.ForeignKey("holdings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("value_paise", sa.BigInteger(), nullable=False),
        sa.Column("invested_paise", sa.BigInteger()),
        sa.UniqueConstraint("holding_id", "as_of", name="uq_holding_value_as_of"),
    )
    op.create_table(
        "loans",
        _id(),
        _user(),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("lender", sa.String(120), nullable=False),
        sa.Column("principal_paise", sa.BigInteger(), nullable=False),
        sa.Column("interest_rate_bps", sa.Integer()),
        sa.Column("tenure_months", sa.Integer()),
        sa.Column("emi_paise", sa.BigInteger()),
        sa.Column("start_date", sa.Date()),
        sa.Column("outstanding_paise", sa.BigInteger()),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("source", sa.String(40), nullable=False),
        _created(),
    )
    op.create_index("ix_loans_user", "loans", ["user_id"])
    op.create_table(
        "insurance_policies",
        _id(),
        _user(),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("insurer", sa.String(120), nullable=False),
        sa.Column("cover_paise", sa.BigInteger(), nullable=False),
        sa.Column("premium_paise", sa.BigInteger()),
        sa.Column("premium_frequency", sa.String(20)),
        sa.Column("start_date", sa.Date()),
        sa.Column("renewal_date", sa.Date()),
        sa.Column("maturity_date", sa.Date()),
        sa.Column("insured_member_ids", JSON, nullable=False),
        sa.Column("employer_provided", sa.Boolean(), nullable=False),
        sa.Column("nominee_set", sa.Boolean()),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("source", sa.String(40), nullable=False),
        _created(),
    )
    op.create_index("ix_insurance_policies_user", "insurance_policies", ["user_id"])
    op.create_table(
        "user_facts",
        _id(),
        _user(),
        sa.Column("key", sa.String(60), nullable=False),
        sa.Column("value", JSON, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        _created(),
        sa.UniqueConstraint("user_id", "key", name="uq_user_fact_key"),
    )
    op.create_table(
        "metric_snapshots",
        _id(),
        _user(),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("key", sa.String(60), nullable=False),
        sa.Column("value", sa.Float()),
        sa.Column("basis", sa.String(20), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "month", "key", name="uq_metric_snapshot"),
    )
    op.create_index(
        "ix_metric_snapshots_user_key", "metric_snapshots", ["user_id", "key", "month"]
    )


def downgrade() -> None:
    op.drop_index("ix_metric_snapshots_user_key", table_name="metric_snapshots")
    op.drop_table("metric_snapshots")
    op.drop_table("user_facts")
    op.drop_index("ix_insurance_policies_user", table_name="insurance_policies")
    op.drop_table("insurance_policies")
    op.drop_index("ix_loans_user", table_name="loans")
    op.drop_table("loans")
    op.drop_table("holding_values")
    op.drop_index("ix_holdings_user", table_name="holdings")
    op.drop_table("holdings")
    op.drop_index("ix_household_members_household", table_name="household_members")
    op.drop_table("household_members")
    op.drop_column("users", "household_id")
    op.drop_table("households")
