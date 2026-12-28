"""Add indexes on foreign key columns for query performance."""

revision = "20260412_0002"
down_revision = "20260410_0001"

from alembic import op


def upgrade():
    op.create_index("ix_domains_project_id", "domains", ["project_id"])
    op.create_index("ix_pages_domain_id", "pages", ["domain_id"])
    op.create_index("ix_content_gaps_project_id", "content_gaps", ["project_id"])
    op.create_index("ix_competitor_domains_project_id", "competitor_domains", ["project_id"])
    op.create_index("ix_competitor_pages_competitor_domain_id", "competitor_pages", ["competitor_domain_id"])
    op.create_index("ix_topic_nodes_project_id", "topic_nodes", ["project_id"])
    op.create_index("ix_topic_nodes_parent_id", "topic_nodes", ["parent_id"])
    op.create_index("ix_seo_data_gap_id", "seo_data", ["gap_id"])
    op.create_index("ix_strategy_recommendations_project_id", "strategy_recommendations", ["project_id"])


def downgrade():
    op.drop_index("ix_strategy_recommendations_project_id")
    op.drop_index("ix_seo_data_gap_id")
    op.drop_index("ix_topic_nodes_parent_id")
    op.drop_index("ix_topic_nodes_project_id")
    op.drop_index("ix_competitor_pages_competitor_domain_id")
    op.drop_index("ix_competitor_domains_project_id")
    op.drop_index("ix_content_gaps_project_id")
    op.drop_index("ix_pages_domain_id")
    op.drop_index("ix_domains_project_id")
