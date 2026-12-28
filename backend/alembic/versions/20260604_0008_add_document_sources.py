"""Add durable upload source records.

Revision ID: 20260604_0008
Revises: 20260604_0007
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0008"
down_revision: Union[str, None] = "20260604_0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "document_sources",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=False),
        sa.Column("page_id", sa.String(), nullable=True),
        sa.Column("source_type", sa.String(length=50), nullable=False, server_default="upload"),
        sa.Column("source_label", sa.String(length=500), nullable=True),
        sa.Column("filename", sa.String(length=500), nullable=True),
        sa.Column("content_type", sa.String(length=255), nullable=True),
        sa.Column("byte_size", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("storage_backend", sa.String(length=50), nullable=False, server_default="postgres"),
        sa.Column("content_bytes", sa.LargeBinary(), nullable=True),
        sa.Column("text_preview", sa.Text(), nullable=True),
        sa.Column("ingest_job_id", sa.String(length=255), nullable=True),
        sa.Column("created_by_user_id", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True, server_default=sa.text("NOW()")),
        sa.ForeignKeyConstraint(["page_id"], ["pages.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_document_sources_project_id", "document_sources", ["project_id"])
    op.create_index("ix_document_sources_page_id", "document_sources", ["page_id"], unique=True)
    op.create_index("ix_document_sources_source_type", "document_sources", ["source_type"])
    op.create_index("ix_document_sources_sha256", "document_sources", ["sha256"])
    op.create_index("ix_document_sources_ingest_job_id", "document_sources", ["ingest_job_id"])
    op.create_index(
        "ix_document_sources_created_by_user_id",
        "document_sources",
        ["created_by_user_id"],
    )
    op.create_index("ix_document_sources_created_at", "document_sources", ["created_at"])
    op.create_index(
        "ix_document_sources_project_created_at",
        "document_sources",
        ["project_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_document_sources_project_created_at", table_name="document_sources")
    op.drop_index("ix_document_sources_created_at", table_name="document_sources")
    op.drop_index("ix_document_sources_created_by_user_id", table_name="document_sources")
    op.drop_index("ix_document_sources_ingest_job_id", table_name="document_sources")
    op.drop_index("ix_document_sources_sha256", table_name="document_sources")
    op.drop_index("ix_document_sources_source_type", table_name="document_sources")
    op.drop_index("ix_document_sources_page_id", table_name="document_sources")
    op.drop_index("ix_document_sources_project_id", table_name="document_sources")
    op.drop_table("document_sources")
