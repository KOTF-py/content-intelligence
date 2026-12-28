"""Add object storage metadata for document sources.

Revision ID: 20260604_0019
Revises: 20260604_0018
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0019"
down_revision: Union[str, None] = "20260604_0018"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("document_sources", sa.Column("storage_key", sa.String(length=1024), nullable=True))
    op.add_column("document_sources", sa.Column("storage_bucket", sa.String(length=255), nullable=True))
    op.add_column("document_sources", sa.Column("storage_etag", sa.String(length=255), nullable=True))
    op.create_index("ix_document_sources_storage_backend", "document_sources", ["storage_backend"])
    op.create_index("ix_document_sources_storage_key", "document_sources", ["storage_key"])


def downgrade() -> None:
    op.drop_index("ix_document_sources_storage_key", table_name="document_sources")
    op.drop_index("ix_document_sources_storage_backend", table_name="document_sources")
    op.drop_column("document_sources", "storage_etag")
    op.drop_column("document_sources", "storage_bucket")
    op.drop_column("document_sources", "storage_key")
