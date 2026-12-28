"""Add document source extraction metadata.

Revision ID: 20260604_0018
Revises: 20260604_0017
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0018"
down_revision: Union[str, None] = "20260604_0017"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "document_sources",
        sa.Column("extraction_status", sa.String(length=50), nullable=True),
    )
    op.add_column(
        "document_sources",
        sa.Column("extraction_method", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "document_sources",
        sa.Column("extraction_error", sa.Text(), nullable=True),
    )
    op.execute(
        "UPDATE document_sources "
        "SET extraction_status = 'completed', extraction_method = 'legacy_text_decode' "
        "WHERE extraction_status IS NULL"
    )
    op.alter_column(
        "document_sources",
        "extraction_status",
        nullable=False,
        server_default="completed",
        existing_type=sa.String(length=50),
    )
    op.create_index(
        "ix_document_sources_extraction_status",
        "document_sources",
        ["extraction_status"],
    )


def downgrade() -> None:
    op.drop_index("ix_document_sources_extraction_status", table_name="document_sources")
    op.drop_column("document_sources", "extraction_error")
    op.drop_column("document_sources", "extraction_method")
    op.drop_column("document_sources", "extraction_status")
