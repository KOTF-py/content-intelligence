"""Store the self-hosted workspace generation choice on its permanent owner."""

import sqlalchemy as sa
from alembic import op

revision = "20261226_0046"
down_revision = "20260605_0045"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("local_accounts", sa.Column("generation", sa.String(110)))


def downgrade():
    op.drop_column("local_accounts", "generation")
