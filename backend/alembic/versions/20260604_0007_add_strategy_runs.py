"""Add auditable strategy generation runs.

Revision ID: 20260604_0007
Revises: 20260604_0006
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0007"
down_revision: Union[str, None] = "20260604_0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "strategy_runs",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=False),
        sa.Column("task_id", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=50), nullable=False, server_default="queued"),
        sa.Column("initiated_by_user_id", sa.String(length=255), nullable=True),
        sa.Column("llm_provider", sa.String(length=50), nullable=True),
        sa.Column("llm_model", sa.String(length=100), nullable=True),
        sa.Column("prompt_version", sa.String(length=100), nullable=False, server_default="strategy-v1"),
        sa.Column("input_counts", sa.JSON(), nullable=True),
        sa.Column("source_timestamps", sa.JSON(), nullable=True),
        sa.Column("recommendation_count", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("queued_at", sa.DateTime(), nullable=True, server_default=sa.text("NOW()")),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True, server_default=sa.text("NOW()")),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_strategy_runs_project_id", "strategy_runs", ["project_id"])
    op.create_index("ix_strategy_runs_task_id", "strategy_runs", ["task_id"])
    op.create_index("ix_strategy_runs_status", "strategy_runs", ["status"])
    op.create_index("ix_strategy_runs_initiated_by_user_id", "strategy_runs", ["initiated_by_user_id"])
    op.create_index("ix_strategy_runs_queued_at", "strategy_runs", ["queued_at"])
    op.create_index(
        "ix_strategy_runs_project_status_queued",
        "strategy_runs",
        ["project_id", "status", "queued_at"],
    )

    op.add_column("strategy_recommendations", sa.Column("strategy_run_id", sa.String(), nullable=True))
    op.create_foreign_key(
        "fk_strategy_recommendations_strategy_run_id",
        "strategy_recommendations",
        "strategy_runs",
        ["strategy_run_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_strategy_recommendations_strategy_run_id",
        "strategy_recommendations",
        ["strategy_run_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_strategy_recommendations_strategy_run_id", table_name="strategy_recommendations")
    op.drop_constraint(
        "fk_strategy_recommendations_strategy_run_id",
        "strategy_recommendations",
        type_="foreignkey",
    )
    op.drop_column("strategy_recommendations", "strategy_run_id")

    op.drop_index("ix_strategy_runs_project_status_queued", table_name="strategy_runs")
    op.drop_index("ix_strategy_runs_queued_at", table_name="strategy_runs")
    op.drop_index("ix_strategy_runs_initiated_by_user_id", table_name="strategy_runs")
    op.drop_index("ix_strategy_runs_status", table_name="strategy_runs")
    op.drop_index("ix_strategy_runs_task_id", table_name="strategy_runs")
    op.drop_index("ix_strategy_runs_project_id", table_name="strategy_runs")
    op.drop_table("strategy_runs")
