"""Add durable document event history.

Revision ID: 20260604_0020
Revises: 20260604_0019
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0020"
down_revision: Union[str, None] = "20260604_0019"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "document_events",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=False),
        sa.Column("page_id", sa.String(), nullable=True),
        sa.Column("document_source_id", sa.String(), nullable=True),
        sa.Column("actor_user_id", sa.String(length=255), nullable=True),
        sa.Column("event_type", sa.String(length=50), nullable=False),
        sa.Column("event_metadata", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True, server_default=sa.text("NOW()")),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_document_events_project_id", "document_events", ["project_id"])
    op.create_index("ix_document_events_page_id", "document_events", ["page_id"])
    op.create_index("ix_document_events_document_source_id", "document_events", ["document_source_id"])
    op.create_index("ix_document_events_actor_user_id", "document_events", ["actor_user_id"])
    op.create_index("ix_document_events_event_type", "document_events", ["event_type"])
    op.create_index("ix_document_events_created_at", "document_events", ["created_at"])
    op.create_index("ix_document_events_project_created_at", "document_events", ["project_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_document_events_project_created_at", table_name="document_events")
    op.drop_index("ix_document_events_created_at", table_name="document_events")
    op.drop_index("ix_document_events_event_type", table_name="document_events")
    op.drop_index("ix_document_events_actor_user_id", table_name="document_events")
    op.drop_index("ix_document_events_document_source_id", table_name="document_events")
    op.drop_index("ix_document_events_page_id", table_name="document_events")
    op.drop_index("ix_document_events_project_id", table_name="document_events")
    op.drop_table("document_events")
