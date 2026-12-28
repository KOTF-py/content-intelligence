"""Add project-scoped usage records.

Revision ID: 20260604_0026
Revises: 20260604_0025
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0026"
down_revision: Union[str, None] = "20260604_0025"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("usage_records", sa.Column("project_id", sa.String(), nullable=True))
    op.drop_constraint("uq_usage_org_metric_period", "usage_records", type_="unique")
    op.create_index("ix_usage_project_period", "usage_records", ["project_id", "period"])
    op.create_index(
        "uq_usage_org_metric_period",
        "usage_records",
        ["org_id", "metric", "period"],
        unique=True,
        postgresql_where=sa.text("project_id IS NULL"),
    )
    op.create_index(
        "uq_usage_org_project_metric_period",
        "usage_records",
        ["org_id", "project_id", "metric", "period"],
        unique=True,
        postgresql_where=sa.text("project_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_usage_org_project_metric_period", table_name="usage_records")
    op.drop_index("uq_usage_org_metric_period", table_name="usage_records")
    op.drop_index("ix_usage_project_period", table_name="usage_records")
    op.execute("DELETE FROM usage_records WHERE project_id IS NOT NULL")
    op.create_unique_constraint("uq_usage_org_metric_period", "usage_records", ["org_id", "metric", "period"])
    op.drop_column("usage_records", "project_id")
