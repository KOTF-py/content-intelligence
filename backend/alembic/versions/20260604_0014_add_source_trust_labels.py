"""Add RAG source trust labels.

Revision ID: 20260604_0014
Revises: 20260604_0013
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0014"
down_revision: Union[str, None] = "20260604_0013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "pages",
        sa.Column("source_trust_label", sa.String(length=50), nullable=True),
    )
    op.add_column(
        "document_sources",
        sa.Column("source_trust_label", sa.String(length=50), nullable=True),
    )

    op.execute("""
        UPDATE pages
        SET source_trust_label = CASE
            WHEN source_type = 'upload' THEN 'uploaded_doc'
            WHEN source_type = 'url' THEN 'manual_url'
            ELSE 'owned_site'
        END
        WHERE source_trust_label IS NULL
    """)
    op.execute("""
        UPDATE document_sources
        SET source_trust_label = 'uploaded_doc'
        WHERE source_trust_label IS NULL
    """)

    op.alter_column(
        "pages",
        "source_trust_label",
        nullable=False,
        server_default="owned_site",
        existing_type=sa.String(length=50),
    )
    op.alter_column(
        "document_sources",
        "source_trust_label",
        nullable=False,
        server_default="uploaded_doc",
        existing_type=sa.String(length=50),
    )

    op.create_index("ix_pages_source_trust_label", "pages", ["source_trust_label"])
    op.create_index(
        "ix_document_sources_source_trust_label",
        "document_sources",
        ["source_trust_label"],
    )


def downgrade() -> None:
    op.drop_index("ix_document_sources_source_trust_label", table_name="document_sources")
    op.drop_index("ix_pages_source_trust_label", table_name="pages")
    op.drop_column("document_sources", "source_trust_label")
    op.drop_column("pages", "source_trust_label")
