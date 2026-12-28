"""Add competitor page provenance fields.

Revision ID: 20260604_0039
Revises: 20260604_0038
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0039"
down_revision: Union[str, None] = "20260604_0038"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "competitor_pages",
        sa.Column("created_by_user_id", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "competitor_pages",
        sa.Column("updated_by_user_id", sa.String(length=255), nullable=True),
    )
    op.create_index(
        "ix_competitor_pages_created_by_user_id",
        "competitor_pages",
        ["created_by_user_id"],
    )
    op.create_index(
        "ix_competitor_pages_updated_by_user_id",
        "competitor_pages",
        ["updated_by_user_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_competitor_pages_updated_by_user_id", table_name="competitor_pages")
    op.drop_index("ix_competitor_pages_created_by_user_id", table_name="competitor_pages")
    op.drop_column("competitor_pages", "updated_by_user_id")
    op.drop_column("competitor_pages", "created_by_user_id")
