"""Persist strategy sitemap comparison snapshots.

Revision ID: 20260604_0036
Revises: 20260604_0035
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260604_0036"
down_revision: Union[str, None] = "20260604_0035"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "strategy_runs",
        sa.Column("sitemap_comparison_snapshot", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("strategy_runs", "sitemap_comparison_snapshot")
