"""Add durable background task run registry.

Revision ID: 20260604_0017
Revises: 20260604_0016
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0017"
down_revision: Union[str, None] = "20260604_0016"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "task_runs",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("task_id", sa.String(length=255), nullable=False),
        sa.Column("org_id", sa.String(length=255), nullable=False),
        sa.Column("project_id", sa.String(), nullable=True),
        sa.Column("task_type", sa.String(length=100), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False, server_default="PENDING"),
        sa.Column("source_route", sa.String(length=255), nullable=True),
        sa.Column("celery_name", sa.String(length=255), nullable=True),
        sa.Column("resource_type", sa.String(length=100), nullable=True),
        sa.Column("resource_id", sa.String(length=255), nullable=True),
        sa.Column("initiated_by_user_id", sa.String(length=255), nullable=True),
        sa.Column("task_metadata", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("queued_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("task_id", name="uq_task_runs_task_id"),
    )
    op.create_index("ix_task_runs_org_id", "task_runs", ["org_id"])
    op.create_index("ix_task_runs_project_id", "task_runs", ["project_id"])
    op.create_index("ix_task_runs_task_type", "task_runs", ["task_type"])
    op.create_index("ix_task_runs_status", "task_runs", ["status"])
    op.create_index("ix_task_runs_resource_type", "task_runs", ["resource_type"])
    op.create_index("ix_task_runs_resource_id", "task_runs", ["resource_id"])
    op.create_index("ix_task_runs_initiated_by_user_id", "task_runs", ["initiated_by_user_id"])
    op.create_index("ix_task_runs_queued_at", "task_runs", ["queued_at"])
    op.create_index("ix_task_runs_org_status", "task_runs", ["org_id", "status"])
    op.create_index("ix_task_runs_project_status", "task_runs", ["project_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_task_runs_project_status", table_name="task_runs")
    op.drop_index("ix_task_runs_org_status", table_name="task_runs")
    op.drop_index("ix_task_runs_queued_at", table_name="task_runs")
    op.drop_index("ix_task_runs_initiated_by_user_id", table_name="task_runs")
    op.drop_index("ix_task_runs_resource_id", table_name="task_runs")
    op.drop_index("ix_task_runs_resource_type", table_name="task_runs")
    op.drop_index("ix_task_runs_status", table_name="task_runs")
    op.drop_index("ix_task_runs_task_type", table_name="task_runs")
    op.drop_index("ix_task_runs_project_id", table_name="task_runs")
    op.drop_index("ix_task_runs_org_id", table_name="task_runs")
    op.drop_table("task_runs")
