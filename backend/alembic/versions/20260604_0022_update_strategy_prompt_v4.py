"""Update strategy run prompt default to v4.

Revision ID: 20260604_0022
Revises: 20260604_0021
Create Date: 2026-06-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260604_0022"
down_revision: Union[str, None] = "20260604_0021"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "strategy_runs",
        "prompt_version",
        existing_type=sa.String(length=100),
        server_default="strategy-v4",
    )


def downgrade() -> None:
    op.alter_column(
        "strategy_runs",
        "prompt_version",
        existing_type=sa.String(length=100),
        server_default="strategy-v3",
    )
