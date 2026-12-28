"""Add durable per-URL crawl run state.

Revision ID: 20260604_0012
Revises: 20260604_0011
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0012"
down_revision: Union[str, None] = "20260604_0011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "crawl_run_urls",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("crawl_run_id", sa.String(), nullable=False),
        sa.Column("page_id", sa.String(), nullable=True),
        sa.Column("url", sa.String(length=2048), nullable=False),
        sa.Column("position", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("status", sa.String(length=50), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("word_count", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("chunks_created", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("sitemap_url", sa.String(length=2048), nullable=True),
        sa.Column("sitemap_lastmod", sa.DateTime(), nullable=True),
        sa.Column("sitemap_changefreq", sa.String(length=50), nullable=True),
        sa.Column("sitemap_priority", sa.Float(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True, server_default=sa.text("NOW()")),
        sa.ForeignKeyConstraint(["crawl_run_id"], ["crawl_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["page_id"], ["pages.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("crawl_run_id", "url", name="uq_crawl_run_urls_run_url"),
    )
    op.create_index("ix_crawl_run_urls_crawl_run_id", "crawl_run_urls", ["crawl_run_id"])
    op.create_index("ix_crawl_run_urls_page_id", "crawl_run_urls", ["page_id"])
    op.create_index("ix_crawl_run_urls_status", "crawl_run_urls", ["status"])
    op.create_index("ix_crawl_run_urls_sitemap_lastmod", "crawl_run_urls", ["sitemap_lastmod"])
    op.create_index(
        "ix_crawl_run_urls_run_status_position",
        "crawl_run_urls",
        ["crawl_run_id", "status", "position"],
    )


def downgrade() -> None:
    op.drop_index("ix_crawl_run_urls_run_status_position", table_name="crawl_run_urls")
    op.drop_index("ix_crawl_run_urls_sitemap_lastmod", table_name="crawl_run_urls")
    op.drop_index("ix_crawl_run_urls_status", table_name="crawl_run_urls")
    op.drop_index("ix_crawl_run_urls_page_id", table_name="crawl_run_urls")
    op.drop_index("ix_crawl_run_urls_crawl_run_id", table_name="crawl_run_urls")
    op.drop_table("crawl_run_urls")
