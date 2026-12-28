"""Add SEO search intent metadata.

Revision ID: 20260604_0029
Revises: 20260604_0028
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260604_0029"
down_revision: Union[str, None] = "20260604_0028"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("seo_data", sa.Column("search_intent", sa.String(length=50), nullable=True))
    op.add_column("seo_data", sa.Column("intent_confidence", sa.Float(), nullable=True))
    op.add_column("seo_data", sa.Column("intent_signals", sa.JSON(), nullable=True))
    op.create_index("ix_seo_data_search_intent", "seo_data", ["search_intent"])
    op.alter_column(
        "strategy_runs",
        "prompt_version",
        existing_type=sa.String(length=100),
        server_default="strategy-v7",
    )


def downgrade() -> None:
    op.alter_column(
        "strategy_runs",
        "prompt_version",
        existing_type=sa.String(length=100),
        server_default="strategy-v6",
    )
    op.drop_index("ix_seo_data_search_intent", table_name="seo_data")
    op.drop_column("seo_data", "intent_signals")
    op.drop_column("seo_data", "intent_confidence")
    op.drop_column("seo_data", "search_intent")
