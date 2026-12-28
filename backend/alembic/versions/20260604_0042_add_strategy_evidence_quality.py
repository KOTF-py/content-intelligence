"""Add strategy recommendation evidence-quality metadata.

Revision ID: 20260604_0042
Revises: 20260604_0041
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260604_0042"
down_revision: Union[str, None] = "20260604_0041"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "strategy_recommendations",
        sa.Column("evidence_quality", sa.JSON(), nullable=True),
    )
    op.execute("UPDATE strategy_recommendations SET evidence_quality = '{}' WHERE evidence_quality IS NULL")


def downgrade() -> None:
    op.drop_column("strategy_recommendations", "evidence_quality")
