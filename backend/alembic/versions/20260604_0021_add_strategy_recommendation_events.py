"""Add strategy recommendation review events.

Revision ID: 20260604_0021
Revises: 20260604_0020
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0021"
down_revision: Union[str, None] = "20260604_0020"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "strategy_recommendation_events",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=False),
        sa.Column("recommendation_id", sa.String(), nullable=False),
        sa.Column("actor_user_id", sa.String(length=255), nullable=True),
        sa.Column("event_type", sa.String(length=50), nullable=False, server_default="comment"),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("event_metadata", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True, server_default=sa.text("NOW()")),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["recommendation_id"], ["strategy_recommendations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_strategy_recommendation_events_project_id",
        "strategy_recommendation_events",
        ["project_id"],
    )
    op.create_index(
        "ix_strategy_recommendation_events_recommendation_id",
        "strategy_recommendation_events",
        ["recommendation_id"],
    )
    op.create_index(
        "ix_strategy_recommendation_events_actor_user_id",
        "strategy_recommendation_events",
        ["actor_user_id"],
    )
    op.create_index(
        "ix_strategy_recommendation_events_event_type",
        "strategy_recommendation_events",
        ["event_type"],
    )
    op.create_index(
        "ix_strategy_recommendation_events_created_at",
        "strategy_recommendation_events",
        ["created_at"],
    )
    op.create_index(
        "ix_strategy_recommendation_events_project_created_at",
        "strategy_recommendation_events",
        ["project_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_strategy_recommendation_events_project_created_at", table_name="strategy_recommendation_events")
    op.drop_index("ix_strategy_recommendation_events_created_at", table_name="strategy_recommendation_events")
    op.drop_index("ix_strategy_recommendation_events_event_type", table_name="strategy_recommendation_events")
    op.drop_index("ix_strategy_recommendation_events_actor_user_id", table_name="strategy_recommendation_events")
    op.drop_index("ix_strategy_recommendation_events_recommendation_id", table_name="strategy_recommendation_events")
    op.drop_index("ix_strategy_recommendation_events_project_id", table_name="strategy_recommendation_events")
    op.drop_table("strategy_recommendation_events")
