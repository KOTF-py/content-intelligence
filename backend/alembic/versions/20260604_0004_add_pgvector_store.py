"""Add pgvector-backed vector chunk store.

Revision ID: 20260604_0004
Revises: 20260415_0003
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op

revision: str = "20260604_0004"
down_revision: Union[str, None] = "20260415_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("""
        CREATE TABLE vector_chunks (
            collection_name TEXT NOT NULL,
            id TEXT NOT NULL,
            document TEXT NOT NULL,
            embedding vector(1024) NOT NULL,
            metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
            updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
            PRIMARY KEY (collection_name, id)
        )
    """)
    op.execute(
        "CREATE INDEX ix_vector_chunks_collection_name "
        "ON vector_chunks (collection_name)"
    )
    op.execute(
        "CREATE INDEX ix_vector_chunks_metadata_gin "
        "ON vector_chunks USING gin (metadata)"
    )
    op.execute(
        "CREATE INDEX ix_vector_chunks_project_id "
        "ON vector_chunks (collection_name, ((metadata ->> 'project_id')))"
    )
    op.execute(
        "CREATE INDEX ix_vector_chunks_org_id "
        "ON vector_chunks (collection_name, ((metadata ->> 'org_id')))"
    )
    op.execute(
        "CREATE INDEX ix_vector_chunks_domain_id "
        "ON vector_chunks (collection_name, ((metadata ->> 'domain_id')))"
    )
    op.execute(
        "CREATE INDEX ix_vector_chunks_embedding_hnsw "
        "ON vector_chunks USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE vector_chunks")
