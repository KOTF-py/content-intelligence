"""Store per-project provider credentials, snapshots and one-time OAuth states."""

import sqlalchemy as sa
from alembic import op

revision = "20260604_0044"
down_revision = "20260604_0043"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "marketing_links",
        sa.Column(
            "project_id",
            sa.Uuid(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("provider", sa.String(16), primary_key=True),
        sa.Column("target", sa.String(1024), nullable=False),
        sa.Column("site", sa.String(512), nullable=False),
        sa.Column("credential", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("next_sync", sa.DateTime(), nullable=False),
        sa.Column("synced_at", sa.DateTime()),
        sa.Column("lease", sa.String(64)),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.Column("error", sa.String(160)),
        sa.Column("snapshot", sa.JSON()),
    )
    op.create_index("ix_marketing_links_project_id", "marketing_links", ["project_id"])
    op.create_index("ix_marketing_links_next_sync", "marketing_links", ["next_sync"])
    op.create_table(
        "marketing_flows",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "project_id",
            sa.Uuid(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(16), nullable=False),
        sa.Column("actor", sa.String(255), nullable=False),
        sa.Column("expires", sa.DateTime(), nullable=False),
        sa.Column("sealed", sa.Text(), nullable=False),
    )
    op.create_index("ix_marketing_flows_project_id", "marketing_flows", ["project_id"])
    op.create_index("ix_marketing_flows_expires", "marketing_flows", ["expires"])


def downgrade():
    op.drop_table("marketing_flows")
    op.drop_table("marketing_links")
