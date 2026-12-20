"""Store notification and display preferences."""

import sqlalchemy as sa
from alembic import op

revision = "0004_add_user_notifications"
down_revision = "0003_add_user_subgroup"


def upgrade() -> None:
    for name in ("notify_changes", "compact_mode"):
        op.add_column(
            "users", sa.Column(name, sa.Boolean(), server_default=sa.false(), nullable=False)
        )
    op.add_column(
        "users", sa.Column("digest_mode", sa.String(16), server_default="off", nullable=False)
    )


def downgrade() -> None:
    for name in ("digest_mode", "compact_mode", "notify_changes"):
        op.drop_column("users", name)
