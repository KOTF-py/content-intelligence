"""Add durable crawl run tracking.

Revision ID: 20260604_0006
Revises: 20260604_0005
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0006"
down_revision: Union[str, None] = "20260604_0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "crawl_runs",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=False),
        sa.Column("domain_id", sa.String(), nullable=False),
        sa.Column("ingest_job_id", sa.String(length=255), nullable=False),
        sa.Column("task_id", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=50), nullable=False, server_default="queued"),
        sa.Column("initiated_by_user_id", sa.String(length=255), nullable=True),
        sa.Column("scheduled_url_count", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("processed_url_count", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("skipped_url_count", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("failed_url_count", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("pages_crawled", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("chunks_created", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("last_url", sa.String(length=2048), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("queued_at", sa.DateTime(), nullable=True, server_default=sa.text("NOW()")),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True, server_default=sa.text("NOW()")),
        sa.ForeignKeyConstraint(["domain_id"], ["domains.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_crawl_runs_project_id", "crawl_runs", ["project_id"])
    op.create_index("ix_crawl_runs_domain_id", "crawl_runs", ["domain_id"])
    op.create_index("ix_crawl_runs_ingest_job_id", "crawl_runs", ["ingest_job_id"])
    op.create_index("ix_crawl_runs_task_id", "crawl_runs", ["task_id"])
    op.create_index("ix_crawl_runs_status", "crawl_runs", ["status"])
    op.create_index("ix_crawl_runs_initiated_by_user_id", "crawl_runs", ["initiated_by_user_id"])
    op.create_index("ix_crawl_runs_queued_at", "crawl_runs", ["queued_at"])
    op.create_index(
        "ix_crawl_runs_project_status_queued",
        "crawl_runs",
        ["project_id", "status", "queued_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_crawl_runs_project_status_queued", table_name="crawl_runs")
    op.drop_index("ix_crawl_runs_queued_at", table_name="crawl_runs")
    op.drop_index("ix_crawl_runs_initiated_by_user_id", table_name="crawl_runs")
    op.drop_index("ix_crawl_runs_status", table_name="crawl_runs")
    op.drop_index("ix_crawl_runs_task_id", table_name="crawl_runs")
    op.drop_index("ix_crawl_runs_ingest_job_id", table_name="crawl_runs")
    op.drop_index("ix_crawl_runs_domain_id", table_name="crawl_runs")
    op.drop_index("ix_crawl_runs_project_id", table_name="crawl_runs")
    op.drop_table("crawl_runs")
