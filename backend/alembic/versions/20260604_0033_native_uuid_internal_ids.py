"""Convert internal identifiers to native PostgreSQL UUID columns.

Revision ID: 20260604_0033
Revises: 20260604_0032
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op


revision: str = "20260604_0033"
down_revision: Union[str, None] = "20260604_0032"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


FOREIGN_KEYS = (
    ("domains", "domains_project_id_fkey", ("project_id",), "projects", ("id",), "CASCADE"),
    (
        "competitor_domains",
        "competitor_domains_project_id_fkey",
        ("project_id",),
        "projects",
        ("id",),
        "CASCADE",
    ),
    (
        "content_gaps",
        "content_gaps_project_id_fkey",
        ("project_id",),
        "projects",
        ("id",),
        "CASCADE",
    ),
    (
        "topic_nodes",
        "topic_nodes_parent_id_fkey",
        ("parent_id",),
        "topic_nodes",
        ("id",),
        "SET NULL",
    ),
    (
        "topic_nodes",
        "topic_nodes_project_id_fkey",
        ("project_id",),
        "projects",
        ("id",),
        "CASCADE",
    ),
    (
        "strategy_recommendations",
        "strategy_recommendations_project_id_fkey",
        ("project_id",),
        "projects",
        ("id",),
        "CASCADE",
    ),
    ("pages", "pages_domain_id_fkey", ("domain_id",), "domains", ("id",), "CASCADE"),
    (
        "competitor_pages",
        "competitor_pages_competitor_domain_id_fkey",
        ("competitor_domain_id",),
        "competitor_domains",
        ("id",),
        "CASCADE",
    ),
    ("seo_data", "seo_data_gap_id_fkey", ("gap_id",), "content_gaps", ("id",), "CASCADE"),
    (
        "gap_comments",
        "gap_comments_gap_id_fkey",
        ("gap_id",),
        "content_gaps",
        ("id",),
        "CASCADE",
    ),
    (
        "gap_comments",
        "gap_comments_project_id_fkey",
        ("project_id",),
        "projects",
        ("id",),
        "CASCADE",
    ),
    (
        "crawl_runs",
        "crawl_runs_domain_id_fkey",
        ("domain_id",),
        "domains",
        ("id",),
        "CASCADE",
    ),
    (
        "crawl_runs",
        "crawl_runs_project_id_fkey",
        ("project_id",),
        "projects",
        ("id",),
        "CASCADE",
    ),
    (
        "crawl_runs",
        "fk_crawl_runs_retry_of_run_id",
        ("retry_of_run_id",),
        "crawl_runs",
        ("id",),
        "SET NULL",
    ),
    (
        "strategy_runs",
        "strategy_runs_project_id_fkey",
        ("project_id",),
        "projects",
        ("id",),
        "CASCADE",
    ),
    (
        "strategy_recommendations",
        "fk_strategy_recommendations_strategy_run_id",
        ("strategy_run_id",),
        "strategy_runs",
        ("id",),
        "SET NULL",
    ),
    (
        "document_sources",
        "document_sources_page_id_fkey",
        ("page_id",),
        "pages",
        ("id",),
        "SET NULL",
    ),
    (
        "document_sources",
        "document_sources_project_id_fkey",
        ("project_id",),
        "projects",
        ("id",),
        "CASCADE",
    ),
    (
        "crawl_run_urls",
        "crawl_run_urls_crawl_run_id_fkey",
        ("crawl_run_id",),
        "crawl_runs",
        ("id",),
        "CASCADE",
    ),
    (
        "crawl_run_urls",
        "crawl_run_urls_page_id_fkey",
        ("page_id",),
        "pages",
        ("id",),
        "SET NULL",
    ),
    (
        "document_events",
        "document_events_project_id_fkey",
        ("project_id",),
        "projects",
        ("id",),
        "CASCADE",
    ),
    (
        "strategy_recommendation_events",
        "strategy_recommendation_events_project_id_fkey",
        ("project_id",),
        "projects",
        ("id",),
        "CASCADE",
    ),
    (
        "strategy_recommendation_events",
        "strategy_recommendation_events_recommendation_id_fkey",
        ("recommendation_id",),
        "strategy_recommendations",
        ("id",),
        "CASCADE",
    ),
    (
        "task_runs",
        "task_runs_project_id_fkey",
        ("project_id",),
        "projects",
        ("id",),
        "SET NULL",
    ),
    (
        "project_members",
        "project_members_project_id_fkey",
        ("project_id",),
        "projects",
        ("id",),
        "CASCADE",
    ),
    (
        "notifications",
        "notifications_project_id_fkey",
        ("project_id",),
        "projects",
        ("id",),
        "CASCADE",
    ),
    (
        "strategy_recommendation_gap_links",
        "strategy_recommendation_gap_links_project_id_fkey",
        ("project_id",),
        "projects",
        ("id",),
        "CASCADE",
    ),
    (
        "strategy_recommendation_gap_links",
        "strategy_recommendation_gap_links_recommendation_id_fkey",
        ("recommendation_id",),
        "strategy_recommendations",
        ("id",),
        "CASCADE",
    ),
    (
        "strategy_recommendation_gap_links",
        "strategy_recommendation_gap_links_gap_id_fkey",
        ("gap_id",),
        "content_gaps",
        ("id",),
        "CASCADE",
    ),
)


UUID_COLUMNS = (
    ("projects", "id"),
    ("domains", "id"),
    ("domains", "project_id"),
    ("competitor_domains", "id"),
    ("competitor_domains", "project_id"),
    ("content_gaps", "id"),
    ("content_gaps", "project_id"),
    ("topic_nodes", "id"),
    ("topic_nodes", "project_id"),
    ("topic_nodes", "parent_id"),
    ("strategy_recommendations", "id"),
    ("strategy_recommendations", "project_id"),
    ("strategy_recommendations", "strategy_run_id"),
    ("pages", "id"),
    ("pages", "domain_id"),
    ("competitor_pages", "id"),
    ("competitor_pages", "competitor_domain_id"),
    ("seo_data", "id"),
    ("seo_data", "gap_id"),
    ("subscriptions", "id"),
    ("usage_records", "id"),
    ("usage_records", "project_id"),
    ("gap_comments", "id"),
    ("gap_comments", "gap_id"),
    ("gap_comments", "project_id"),
    ("crawl_runs", "id"),
    ("crawl_runs", "project_id"),
    ("crawl_runs", "domain_id"),
    ("crawl_runs", "retry_of_run_id"),
    ("strategy_runs", "id"),
    ("strategy_runs", "project_id"),
    ("document_sources", "id"),
    ("document_sources", "project_id"),
    ("document_sources", "page_id"),
    ("crawl_run_urls", "id"),
    ("crawl_run_urls", "crawl_run_id"),
    ("crawl_run_urls", "page_id"),
    ("document_events", "id"),
    ("document_events", "project_id"),
    ("document_events", "page_id"),
    ("document_events", "document_source_id"),
    ("strategy_recommendation_events", "id"),
    ("strategy_recommendation_events", "project_id"),
    ("strategy_recommendation_events", "recommendation_id"),
    ("task_runs", "id"),
    ("task_runs", "project_id"),
    ("project_members", "id"),
    ("project_members", "project_id"),
    ("notifications", "id"),
    ("notifications", "project_id"),
    ("strategy_recommendation_gap_links", "id"),
    ("strategy_recommendation_gap_links", "project_id"),
    ("strategy_recommendation_gap_links", "recommendation_id"),
    ("strategy_recommendation_gap_links", "gap_id"),
)


def _q(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _drop_foreign_keys() -> None:
    for table, name, *_ in reversed(FOREIGN_KEYS):
        op.drop_constraint(name, table, type_="foreignkey")


def _create_foreign_keys() -> None:
    for table, name, local_cols, remote_table, remote_cols, ondelete in FOREIGN_KEYS:
        op.create_foreign_key(
            name,
            table,
            remote_table,
            list(local_cols),
            list(remote_cols),
            ondelete=ondelete,
        )


def _alter_columns_to_uuid() -> None:
    for table, column in UUID_COLUMNS:
        quoted_column = _q(column)
        op.execute(
            f"ALTER TABLE {_q(table)} ALTER COLUMN {quoted_column} "
            f"TYPE UUID USING NULLIF({quoted_column}::text, '')::uuid"
        )


def _alter_columns_to_text() -> None:
    for table, column in reversed(UUID_COLUMNS):
        quoted_column = _q(column)
        op.execute(
            f"ALTER TABLE {_q(table)} ALTER COLUMN {quoted_column} "
            f"TYPE TEXT USING {quoted_column}::text"
        )


def upgrade() -> None:
    _drop_foreign_keys()
    _alter_columns_to_uuid()
    _create_foreign_keys()


def downgrade() -> None:
    _drop_foreign_keys()
    _alter_columns_to_text()
    _create_foreign_keys()
