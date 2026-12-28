"""Add RAG document retention controls.

Revision ID: 20260604_0015
Revises: 20260604_0014
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0015"
down_revision: Union[str, None] = "20260604_0014"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("pages", sa.Column("retention_policy", sa.String(length=50), nullable=True))
    op.add_column("pages", sa.Column("retention_expires_at", sa.DateTime(), nullable=True))
    op.add_column("pages", sa.Column("legal_hold", sa.Boolean(), nullable=True))
    op.add_column("document_sources", sa.Column("retention_policy", sa.String(length=50), nullable=True))
    op.add_column("document_sources", sa.Column("retention_expires_at", sa.DateTime(), nullable=True))
    op.add_column("document_sources", sa.Column("legal_hold", sa.Boolean(), nullable=True))

    op.execute("UPDATE pages SET retention_policy = 'standard' WHERE retention_policy IS NULL")
    op.execute("UPDATE pages SET legal_hold = FALSE WHERE legal_hold IS NULL")
    op.execute(
        "UPDATE document_sources SET retention_policy = 'standard' "
        "WHERE retention_policy IS NULL"
    )
    op.execute("UPDATE document_sources SET legal_hold = FALSE WHERE legal_hold IS NULL")

    op.alter_column(
        "pages",
        "retention_policy",
        nullable=False,
        server_default="standard",
        existing_type=sa.String(length=50),
    )
    op.alter_column(
        "pages",
        "legal_hold",
        nullable=False,
        server_default=sa.text("FALSE"),
        existing_type=sa.Boolean(),
    )
    op.alter_column(
        "document_sources",
        "retention_policy",
        nullable=False,
        server_default="standard",
        existing_type=sa.String(length=50),
    )
    op.alter_column(
        "document_sources",
        "legal_hold",
        nullable=False,
        server_default=sa.text("FALSE"),
        existing_type=sa.Boolean(),
    )

    op.create_index("ix_pages_retention_policy", "pages", ["retention_policy"])
    op.create_index("ix_pages_retention_expires_at", "pages", ["retention_expires_at"])
    op.create_index("ix_pages_legal_hold", "pages", ["legal_hold"])
    op.create_index(
        "ix_document_sources_retention_policy",
        "document_sources",
        ["retention_policy"],
    )
    op.create_index(
        "ix_document_sources_retention_expires_at",
        "document_sources",
        ["retention_expires_at"],
    )
    op.create_index(
        "ix_document_sources_legal_hold",
        "document_sources",
        ["legal_hold"],
    )


def downgrade() -> None:
    op.drop_index("ix_document_sources_legal_hold", table_name="document_sources")
    op.drop_index("ix_document_sources_retention_expires_at", table_name="document_sources")
    op.drop_index("ix_document_sources_retention_policy", table_name="document_sources")
    op.drop_index("ix_pages_legal_hold", table_name="pages")
    op.drop_index("ix_pages_retention_expires_at", table_name="pages")
    op.drop_index("ix_pages_retention_policy", table_name="pages")
    op.drop_column("document_sources", "legal_hold")
    op.drop_column("document_sources", "retention_expires_at")
    op.drop_column("document_sources", "retention_policy")
    op.drop_column("pages", "legal_hold")
    op.drop_column("pages", "retention_expires_at")
    op.drop_column("pages", "retention_policy")
