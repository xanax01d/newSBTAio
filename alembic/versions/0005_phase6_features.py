"""Store favorites, group chat bindings and personal notes."""

import sqlalchemy as sa
from alembic import op

revision = "0005_phase6_features"
down_revision = "0004_add_user_notifications"


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("favorite_groups", sa.String(256), server_default="", nullable=False)
    )
    op.create_table(
        "chat_bindings",
        sa.Column("chat_id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("group_name", sa.String(32), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "lesson_notes",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("group_name", sa.String(32), nullable=False),
        sa.Column("subject", sa.String(256), nullable=False),
        sa.Column("note_text", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "group_name", "subject", name="uq_user_subject_note"),
    )
    op.create_index("ix_lesson_notes_user_id", "lesson_notes", ["user_id"])


def downgrade() -> None:
    op.drop_table("lesson_notes")
    op.drop_table("chat_bindings")
    op.drop_column("users", "favorite_groups")
