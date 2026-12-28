"""Add RAG document provenance and gap collaboration.

Revision ID: 20260604_0005
Revises: 20260604_0004
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0005"
down_revision: Union[str, None] = "20260604_0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("pages", sa.Column("source_type", sa.String(length=50), nullable=True))
    op.add_column("pages", sa.Column("source_label", sa.String(length=500), nullable=True))
    op.add_column("pages", sa.Column("created_by_user_id", sa.String(length=255), nullable=True))
    op.add_column("pages", sa.Column("updated_by_user_id", sa.String(length=255), nullable=True))
    op.add_column("pages", sa.Column("ingest_job_id", sa.String(length=255), nullable=True))
    op.create_index("ix_pages_source_type", "pages", ["source_type"])
    op.create_index("ix_pages_created_by_user_id", "pages", ["created_by_user_id"])
    op.create_index("ix_pages_updated_by_user_id", "pages", ["updated_by_user_id"])
    op.create_index("ix_pages_ingest_job_id", "pages", ["ingest_job_id"])
    op.execute("UPDATE pages SET source_type = 'crawl' WHERE source_type IS NULL")

    op.add_column("content_gaps", sa.Column("assigned_to_user_id", sa.String(length=255), nullable=True))
    op.add_column("content_gaps", sa.Column("last_activity_at", sa.DateTime(), nullable=True))
    op.create_index("ix_content_gaps_assigned_to_user_id", "content_gaps", ["assigned_to_user_id"])
    op.execute("UPDATE content_gaps SET last_activity_at = COALESCE(updated_at, created_at, NOW())")

    op.create_table(
        "gap_comments",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("gap_id", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=False),
        sa.Column("author_user_id", sa.String(length=255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("event_type", sa.String(length=50), nullable=False, server_default="comment"),
        sa.Column("event_metadata", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["gap_id"], ["content_gaps.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_gap_comments_gap_id", "gap_comments", ["gap_id"])
    op.create_index("ix_gap_comments_project_id", "gap_comments", ["project_id"])
    op.create_index("ix_gap_comments_author_user_id", "gap_comments", ["author_user_id"])
    op.create_index("ix_gap_comments_event_type", "gap_comments", ["event_type"])
    op.create_index("ix_gap_comments_created_at", "gap_comments", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_gap_comments_created_at", table_name="gap_comments")
    op.drop_index("ix_gap_comments_event_type", table_name="gap_comments")
    op.drop_index("ix_gap_comments_author_user_id", table_name="gap_comments")
    op.drop_index("ix_gap_comments_project_id", table_name="gap_comments")
    op.drop_index("ix_gap_comments_gap_id", table_name="gap_comments")
    op.drop_table("gap_comments")

    op.drop_index("ix_content_gaps_assigned_to_user_id", table_name="content_gaps")
    op.drop_column("content_gaps", "last_activity_at")
    op.drop_column("content_gaps", "assigned_to_user_id")

    op.drop_index("ix_pages_ingest_job_id", table_name="pages")
    op.drop_index("ix_pages_updated_by_user_id", table_name="pages")
    op.drop_index("ix_pages_created_by_user_id", table_name="pages")
    op.drop_index("ix_pages_source_type", table_name="pages")
    op.drop_column("pages", "ingest_job_id")
    op.drop_column("pages", "updated_by_user_id")
    op.drop_column("pages", "created_by_user_id")
    op.drop_column("pages", "source_label")
    op.drop_column("pages", "source_type")
