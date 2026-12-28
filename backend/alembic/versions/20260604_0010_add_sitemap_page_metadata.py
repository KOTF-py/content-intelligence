"""Add sitemap metadata to owned and competitor pages.

Revision ID: 20260604_0010
Revises: 20260604_0009
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0010"
down_revision: Union[str, None] = "20260604_0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "strategy_runs",
        "prompt_version",
        server_default="strategy-v2",
        existing_type=sa.String(length=100),
    )

    op.add_column("pages", sa.Column("sitemap_url", sa.String(length=2048), nullable=True))
    op.add_column("pages", sa.Column("sitemap_lastmod", sa.DateTime(), nullable=True))
    op.add_column("pages", sa.Column("sitemap_changefreq", sa.String(length=50), nullable=True))
    op.add_column("pages", sa.Column("sitemap_priority", sa.Float(), nullable=True))
    op.create_index("ix_pages_sitemap_lastmod", "pages", ["sitemap_lastmod"])

    op.add_column("competitor_pages", sa.Column("sitemap_url", sa.String(length=2048), nullable=True))
    op.add_column("competitor_pages", sa.Column("sitemap_lastmod", sa.DateTime(), nullable=True))
    op.add_column("competitor_pages", sa.Column("sitemap_changefreq", sa.String(length=50), nullable=True))
    op.add_column("competitor_pages", sa.Column("sitemap_priority", sa.Float(), nullable=True))
    op.create_index("ix_competitor_pages_sitemap_lastmod", "competitor_pages", ["sitemap_lastmod"])


def downgrade() -> None:
    op.drop_index("ix_competitor_pages_sitemap_lastmod", table_name="competitor_pages")
    op.drop_column("competitor_pages", "sitemap_priority")
    op.drop_column("competitor_pages", "sitemap_changefreq")
    op.drop_column("competitor_pages", "sitemap_lastmod")
    op.drop_column("competitor_pages", "sitemap_url")

    op.drop_index("ix_pages_sitemap_lastmod", table_name="pages")
    op.drop_column("pages", "sitemap_priority")
    op.drop_column("pages", "sitemap_changefreq")
    op.drop_column("pages", "sitemap_lastmod")
    op.drop_column("pages", "sitemap_url")

    op.alter_column(
        "strategy_runs",
        "prompt_version",
        server_default="strategy-v1",
        existing_type=sa.String(length=100),
    )
