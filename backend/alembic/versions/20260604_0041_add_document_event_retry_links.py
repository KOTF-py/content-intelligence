"""Add document event retry linkage.

Revision ID: 20260604_0041
Revises: 20260604_0040
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260604_0041"
down_revision: Union[str, None] = "20260604_0040"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "document_events",
        sa.Column("retry_of_document_event_id", sa.Uuid(as_uuid=False), nullable=True),
    )
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("""
            UPDATE document_events
            SET retry_of_document_event_id = NULLIF(event_metadata ->> 'retry_of_document_event_id', '')::uuid
            WHERE event_metadata ->> 'retry_of_document_event_id' IS NOT NULL
              AND NULLIF(event_metadata ->> 'retry_of_document_event_id', '') IS NOT NULL
        """)
    op.create_index(
        "ix_document_events_retry_of_document_event_id",
        "document_events",
        ["retry_of_document_event_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_document_events_retry_of_document_event_id", table_name="document_events")
    op.drop_column("document_events", "retry_of_document_event_id")
