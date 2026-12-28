"""Add strategy recommendation review audit fields.

Revision ID: 20260604_0016
Revises: 20260604_0015
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0016"
down_revision: Union[str, None] = "20260604_0015"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "strategy_recommendations",
        sa.Column("status_updated_by_user_id", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "strategy_recommendations",
        sa.Column("status_updated_at", sa.DateTime(), nullable=True),
    )
    op.create_index(
        "ix_strategy_recommendations_status_updated_by_user_id",
        "strategy_recommendations",
        ["status_updated_by_user_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_strategy_recommendations_status_updated_by_user_id",
        table_name="strategy_recommendations",
    )
    op.drop_column("strategy_recommendations", "status_updated_at")
    op.drop_column("strategy_recommendations", "status_updated_by_user_id")
