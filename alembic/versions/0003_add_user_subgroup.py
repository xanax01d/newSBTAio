"""Store the user's subgroup preference."""

import sqlalchemy as sa
from alembic import op

revision = "0003_add_user_subgroup"
down_revision = "0002_add_lesson_type"


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("selected_subgroup", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("users", "selected_subgroup")
