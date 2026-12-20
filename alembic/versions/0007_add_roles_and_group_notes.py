"""Add teacher preferences, group heads and shared lesson notes."""

import sqlalchemy as sa
from alembic import op

revision = "0007_add_roles_and_group_notes"
down_revision = "0006_add_session_entries"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("role", sa.String(16), nullable=False, server_default="student")
    )
    op.add_column("users", sa.Column("teacher_name", sa.String(128)))
    op.add_column("users", sa.Column("head_group", sa.String(32)))
    with op.batch_alter_table("lesson_notes") as batch:
        batch.add_column(
            sa.Column("is_shared", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.drop_constraint("uq_user_subject_note", type_="unique")
        batch.create_unique_constraint(
            "uq_user_subject_note", ["user_id", "group_name", "subject", "is_shared"]
        )


def downgrade() -> None:
    op.execute("DELETE FROM lesson_notes WHERE is_shared")
    with op.batch_alter_table("lesson_notes") as batch:
        batch.drop_constraint("uq_user_subject_note", type_="unique")
        batch.drop_column("is_shared")
        batch.create_unique_constraint("uq_user_subject_note", ["user_id", "group_name", "subject"])
    for column in ("head_group", "teacher_name", "role"):
        op.drop_column("users", column)
