"""Add structured strategy recommendation evidence.

Revision ID: 20260604_0013
Revises: 20260604_0012
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0013"
down_revision: Union[str, None] = "20260604_0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("strategy_recommendations", sa.Column("evidence_items", sa.JSON(), nullable=True))
    op.execute("UPDATE strategy_recommendations SET evidence_items = '[]' WHERE evidence_items IS NULL")
    op.alter_column(
        "strategy_runs",
        "prompt_version",
        server_default="strategy-v3",
        existing_type=sa.String(length=100),
    )


def downgrade() -> None:
    op.alter_column(
        "strategy_runs",
        "prompt_version",
        server_default="strategy-v2",
        existing_type=sa.String(length=100),
    )
    op.drop_column("strategy_recommendations", "evidence_items")
