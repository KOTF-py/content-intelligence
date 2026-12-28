"""Add project billing override fields.

Revision ID: 20260604_0025
Revises: 20260604_0024
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0025"
down_revision: Union[str, None] = "20260604_0024"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("billing_mode_override", sa.String(length=50), nullable=True))
    op.add_column("projects", sa.Column("billing_plan_override", sa.String(length=50), nullable=True))
    op.add_column("projects", sa.Column("billing_override_notes", sa.Text(), nullable=True))
    op.add_column(
        "projects",
        sa.Column("billing_override_updated_by_user_id", sa.String(length=255), nullable=True),
    )
    op.add_column("projects", sa.Column("billing_override_updated_at", sa.DateTime(), nullable=True))
    op.create_index("ix_projects_billing_mode_override", "projects", ["billing_mode_override"])
    op.create_index(
        "ix_projects_billing_override_updated_by_user_id",
        "projects",
        ["billing_override_updated_by_user_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_projects_billing_override_updated_by_user_id", table_name="projects")
    op.drop_index("ix_projects_billing_mode_override", table_name="projects")
    op.drop_column("projects", "billing_override_updated_at")
    op.drop_column("projects", "billing_override_updated_by_user_id")
    op.drop_column("projects", "billing_override_notes")
    op.drop_column("projects", "billing_plan_override")
    op.drop_column("projects", "billing_mode_override")
