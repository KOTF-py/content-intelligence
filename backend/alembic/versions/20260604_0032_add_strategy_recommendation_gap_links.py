"""Normalize strategy recommendation gap links.

Revision ID: 20260604_0032
Revises: 20260604_0031
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0032"
down_revision: Union[str, None] = "20260604_0031"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "strategy_recommendation_gap_links",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=False),
        sa.Column("recommendation_id", sa.String(), nullable=False),
        sa.Column("gap_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True, server_default=sa.text("NOW()")),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["recommendation_id"], ["strategy_recommendations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["gap_id"], ["content_gaps.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("recommendation_id", "gap_id", name="uq_strategy_rec_gap_link"),
    )
    op.create_index(
        "ix_strategy_recommendation_gap_links_project_id",
        "strategy_recommendation_gap_links",
        ["project_id"],
    )
    op.create_index(
        "ix_strategy_recommendation_gap_links_recommendation_id",
        "strategy_recommendation_gap_links",
        ["recommendation_id"],
    )
    op.create_index(
        "ix_strategy_recommendation_gap_links_gap_id",
        "strategy_recommendation_gap_links",
        ["gap_id"],
    )
    op.create_index(
        "ix_strategy_rec_gap_project_gap",
        "strategy_recommendation_gap_links",
        ["project_id", "gap_id"],
    )

    op.execute("""
        INSERT INTO strategy_recommendation_gap_links
            (id, project_id, recommendation_id, gap_id, created_at)
        SELECT
            md5(sr.id || ':' || gap_ids.gap_id),
            sr.project_id,
            sr.id,
            gap_ids.gap_id,
            NOW()
        FROM strategy_recommendations sr
        CROSS JOIN LATERAL jsonb_array_elements_text(
            CASE
                WHEN sr.gap_ids IS NOT NULL
                 AND jsonb_typeof(sr.gap_ids::jsonb) = 'array'
                THEN sr.gap_ids::jsonb
                ELSE '[]'::jsonb
            END
        ) AS gap_ids(gap_id)
        JOIN content_gaps cg
            ON cg.id = gap_ids.gap_id
           AND cg.project_id = sr.project_id
        ON CONFLICT (recommendation_id, gap_id) DO NOTHING
    """)

    op.drop_column("strategy_recommendations", "gap_ids")


def downgrade() -> None:
    op.add_column(
        "strategy_recommendations",
        sa.Column("gap_ids", sa.JSON(), nullable=True),
    )
    op.execute("""
        UPDATE strategy_recommendations sr
        SET gap_ids = linked.gap_ids::json
        FROM (
            SELECT
                recommendation_id,
                jsonb_agg(gap_id ORDER BY created_at, gap_id) AS gap_ids
            FROM strategy_recommendation_gap_links
            GROUP BY recommendation_id
        ) linked
        WHERE sr.id = linked.recommendation_id
    """)
    op.execute("UPDATE strategy_recommendations SET gap_ids = '[]'::json WHERE gap_ids IS NULL")

    op.drop_index("ix_strategy_rec_gap_project_gap", table_name="strategy_recommendation_gap_links")
    op.drop_index("ix_strategy_recommendation_gap_links_gap_id", table_name="strategy_recommendation_gap_links")
    op.drop_index("ix_strategy_recommendation_gap_links_recommendation_id", table_name="strategy_recommendation_gap_links")
    op.drop_index("ix_strategy_recommendation_gap_links_project_id", table_name="strategy_recommendation_gap_links")
    op.drop_table("strategy_recommendation_gap_links")
