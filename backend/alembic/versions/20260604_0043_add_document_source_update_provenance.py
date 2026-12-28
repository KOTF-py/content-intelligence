"""Add retained-source update provenance.

Revision ID: 20260604_0043
Revises: 20260604_0042
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260604_0043"
down_revision: Union[str, None] = "20260604_0042"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("document_sources", sa.Column("updated_by_user_id", sa.String(length=255), nullable=True))
    op.add_column("document_sources", sa.Column("updated_at", sa.DateTime(), nullable=True))
    op.execute(
        """
        UPDATE document_sources
        SET updated_by_user_id = created_by_user_id,
            updated_at = created_at
        WHERE updated_at IS NULL
        """
    )
    op.create_index("ix_document_sources_updated_by_user_id", "document_sources", ["updated_by_user_id"])
    op.create_index("ix_document_sources_updated_at", "document_sources", ["updated_at"])


def downgrade() -> None:
    op.drop_index("ix_document_sources_updated_at", table_name="document_sources")
    op.drop_index("ix_document_sources_updated_by_user_id", table_name="document_sources")
    op.drop_column("document_sources", "updated_at")
    op.drop_column("document_sources", "updated_by_user_id")
