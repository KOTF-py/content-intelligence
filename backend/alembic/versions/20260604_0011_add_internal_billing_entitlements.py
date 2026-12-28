"""Add internal billing entitlements.

Revision ID: 20260604_0011
Revises: 20260604_0010
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0011"
down_revision: Union[str, None] = "20260604_0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "subscriptions",
        "stripe_customer_id",
        nullable=True,
        existing_type=sa.String(length=255),
    )
    op.add_column(
        "subscriptions",
        sa.Column("billing_source", sa.String(length=50), nullable=False, server_default="stripe"),
    )
    op.add_column("subscriptions", sa.Column("contract_label", sa.String(length=255), nullable=True))
    op.add_column("subscriptions", sa.Column("notes", sa.Text(), nullable=True))
    op.create_index("ix_subscriptions_billing_source", "subscriptions", ["billing_source"])


def downgrade() -> None:
    op.drop_index("ix_subscriptions_billing_source", table_name="subscriptions")
    op.drop_column("subscriptions", "notes")
    op.drop_column("subscriptions", "contract_label")
    op.drop_column("subscriptions", "billing_source")
    op.execute("DELETE FROM subscriptions WHERE stripe_customer_id IS NULL")
    op.alter_column(
        "subscriptions",
        "stripe_customer_id",
        nullable=False,
        existing_type=sa.String(length=255),
    )
