"""Prevent duplicate active task runs for one resource.

Revision ID: 20260604_0035
Revises: 20260604_0034
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260604_0035"
down_revision: Union[str, None] = "20260604_0034"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "uq_task_runs_active_resource",
        "task_runs",
        ["org_id", "project_id", "task_type", "resource_type", "resource_id"],
        unique=True,
        postgresql_where=sa.text(
            "status IN ('PENDING', 'STARTED', 'RETRY') "
            "AND project_id IS NOT NULL "
            "AND resource_type IS NOT NULL "
            "AND resource_id IS NOT NULL"
        ),
    )


def downgrade() -> None:
    op.drop_index("uq_task_runs_active_resource", table_name="task_runs")
