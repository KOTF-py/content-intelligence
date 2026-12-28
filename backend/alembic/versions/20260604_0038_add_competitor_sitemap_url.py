"""Add configured sitemap URL to competitor domains.

Revision ID: 20260604_0038
Revises: 20260604_0037
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0038"
down_revision: Union[str, None] = "20260604_0037"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "competitor_domains",
        sa.Column("sitemap_url", sa.String(length=2048), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("competitor_domains", "sitemap_url")
