"""Accounts and revocable browser sessions for self-hosted workspaces."""

import sqlalchemy as sa
from alembic import op

revision = "20260605_0045"
down_revision = "20260604_0044"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "local_accounts",
        sa.Column("id", sa.String(48), primary_key=True),
        sa.Column("email", sa.String(254), unique=True, nullable=False),
        sa.Column("org_id", sa.String(64), nullable=False),
        sa.Column("workspace", sa.String(120), nullable=False),
        sa.Column("role", sa.String(24), nullable=False),
        sa.Column("password_hash", sa.String(512)),
        sa.Column("invitation", sa.String(64)),
        sa.Column("invite_until", sa.DateTime()),
    )
    op.create_table(
        "local_sessions",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column(
            "account_id",
            sa.String(48),
            sa.ForeignKey("local_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("expires", sa.DateTime, nullable=False),
    )
    for name in ("account_id", "expires"):
        op.create_index("ix_local_sessions_" + name, "local_sessions", [name])


def downgrade():
    op.drop_table("local_sessions")
    op.drop_table("local_accounts")
