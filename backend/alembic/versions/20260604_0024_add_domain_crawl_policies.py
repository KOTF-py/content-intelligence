"""Add per-domain crawl politeness controls.

Revision ID: 20260604_0024
Revises: 20260604_0023
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0024"
down_revision: Union[str, None] = "20260604_0023"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("domains", sa.Column("crawl_delay_seconds", sa.Float(), nullable=True))
    op.add_column(
        "domains",
        sa.Column("crawl_robots_policy", sa.String(length=50), nullable=False, server_default="respect"),
    )
    op.add_column(
        "domains",
        sa.Column("crawl_max_concurrency", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_index("ix_domains_crawl_robots_policy", "domains", ["crawl_robots_policy"])


def downgrade() -> None:
    op.drop_index("ix_domains_crawl_robots_policy", table_name="domains")
    op.drop_column("domains", "crawl_max_concurrency")
    op.drop_column("domains", "crawl_robots_policy")
    op.drop_column("domains", "crawl_delay_seconds")
