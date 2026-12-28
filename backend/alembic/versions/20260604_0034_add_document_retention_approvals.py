"""Add document retention approval queue.

Revision ID: 20260604_0034
Revises: 20260604_0033
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20260604_0034"
down_revision: Union[str, None] = "20260604_0033"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "document_retention_approvals",
        sa.Column("id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("page_id", postgresql.UUID(as_uuid=False), nullable=True),
        sa.Column("document_source_id", postgresql.UUID(as_uuid=False), nullable=True),
        sa.Column("status", sa.String(length=50), nullable=False, server_default="pending"),
        sa.Column("requested_by_user_id", sa.String(length=255), nullable=False),
        sa.Column("reviewed_by_user_id", sa.String(length=255), nullable=True),
        sa.Column("consumed_by_user_id", sa.String(length=255), nullable=True),
        sa.Column("request_reason", sa.Text(), nullable=False),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("approval_reference", sa.String(length=255), nullable=True),
        sa.Column("retention_block_reason", sa.Text(), nullable=True),
        sa.Column("document_title", sa.String(length=500), nullable=True),
        sa.Column("document_url", sa.String(length=2048), nullable=True),
        sa.Column("request_metadata", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True, server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(), nullable=True, server_default=sa.text("NOW()")),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("consumed_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "approval_reference", name="uq_doc_retention_approvals_project_reference"),
    )
    op.create_index("ix_doc_retention_approvals_project_status", "document_retention_approvals", ["project_id", "status"])
    op.create_index("ix_document_retention_approvals_project_id", "document_retention_approvals", ["project_id"])
    op.create_index("ix_document_retention_approvals_page_id", "document_retention_approvals", ["page_id"])
    op.create_index("ix_document_retention_approvals_document_source_id", "document_retention_approvals", ["document_source_id"])
    op.create_index("ix_document_retention_approvals_status", "document_retention_approvals", ["status"])
    op.create_index("ix_document_retention_approvals_requested_by_user_id", "document_retention_approvals", ["requested_by_user_id"])
    op.create_index("ix_document_retention_approvals_reviewed_by_user_id", "document_retention_approvals", ["reviewed_by_user_id"])
    op.create_index("ix_document_retention_approvals_consumed_by_user_id", "document_retention_approvals", ["consumed_by_user_id"])
    op.create_index("ix_document_retention_approvals_approval_reference", "document_retention_approvals", ["approval_reference"])
    op.create_index("ix_document_retention_approvals_created_at", "document_retention_approvals", ["created_at"])
    op.create_index("ix_document_retention_approvals_reviewed_at", "document_retention_approvals", ["reviewed_at"])
    op.create_index("ix_document_retention_approvals_consumed_at", "document_retention_approvals", ["consumed_at"])


def downgrade() -> None:
    op.drop_index("ix_document_retention_approvals_consumed_at", table_name="document_retention_approvals")
    op.drop_index("ix_document_retention_approvals_reviewed_at", table_name="document_retention_approvals")
    op.drop_index("ix_document_retention_approvals_created_at", table_name="document_retention_approvals")
    op.drop_index("ix_document_retention_approvals_approval_reference", table_name="document_retention_approvals")
    op.drop_index("ix_document_retention_approvals_consumed_by_user_id", table_name="document_retention_approvals")
    op.drop_index("ix_document_retention_approvals_reviewed_by_user_id", table_name="document_retention_approvals")
    op.drop_index("ix_document_retention_approvals_requested_by_user_id", table_name="document_retention_approvals")
    op.drop_index("ix_document_retention_approvals_status", table_name="document_retention_approvals")
    op.drop_index("ix_document_retention_approvals_document_source_id", table_name="document_retention_approvals")
    op.drop_index("ix_document_retention_approvals_page_id", table_name="document_retention_approvals")
    op.drop_index("ix_document_retention_approvals_project_id", table_name="document_retention_approvals")
    op.drop_index("ix_doc_retention_approvals_project_status", table_name="document_retention_approvals")
    op.drop_table("document_retention_approvals")
