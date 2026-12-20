"""Store exams, consultations and credits."""

import sqlalchemy as sa
from alembic import op

revision = "0006_add_session_entries"
down_revision = "0005_phase6_features"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "session_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("group_name", sa.String(32), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("event_date", sa.String(32), nullable=False),
        sa.Column("event_time", sa.String(16), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("teacher", sa.String(128)),
        sa.Column("auditorium", sa.String(64)),
    )
    op.create_index("ix_session_entries_group_name", "session_entries", ["group_name"])


def downgrade() -> None:
    op.drop_table("session_entries")
