"""Store the lesson type separately from the subject."""

import sqlalchemy as sa
from alembic import op

revision = "0002_add_lesson_type"
down_revision = "0001_initial"


def upgrade() -> None:
    op.add_column("schedule_entries", sa.Column("lesson_type", sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column("schedule_entries", "lesson_type")
