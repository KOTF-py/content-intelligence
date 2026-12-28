"""Add crawl retry and stale run state.

Revision ID: 20260604_0009
Revises: 20260604_0008
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0009"
down_revision: Union[str, None] = "20260604_0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("crawl_runs", sa.Column("retry_of_run_id", sa.String(), nullable=True))
    op.add_column("crawl_runs", sa.Column("stale_at", sa.DateTime(), nullable=True))
    op.create_foreign_key(
        "fk_crawl_runs_retry_of_run_id",
        "crawl_runs",
        "crawl_runs",
        ["retry_of_run_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_crawl_runs_retry_of_run_id", "crawl_runs", ["retry_of_run_id"])
    op.create_index("ix_crawl_runs_stale_at", "crawl_runs", ["stale_at"])


def downgrade() -> None:
    op.drop_index("ix_crawl_runs_stale_at", table_name="crawl_runs")
    op.drop_index("ix_crawl_runs_retry_of_run_id", table_name="crawl_runs")
    op.drop_constraint("fk_crawl_runs_retry_of_run_id", "crawl_runs", type_="foreignkey")
    op.drop_column("crawl_runs", "stale_at")
    op.drop_column("crawl_runs", "retry_of_run_id")
