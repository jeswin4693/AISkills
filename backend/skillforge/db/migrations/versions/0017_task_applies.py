"""a task run's change can be applied to the person's folder, and the apply is kept so it can be undone

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-03
"""
import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

LIVE = "status IN ('applying','applied','interrupted','restore_failed')"  # an apply that still holds the way back (the model says the same)


def upgrade() -> None:
    # A new table that hangs off task_runs: nothing to carry over and no rebuild of any other table (see 0006). An apply goes with its run (ON DELETE CASCADE).
    op.create_table(
        "task_applies",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.String(32), nullable=False),
        sa.Column("updated_at", sa.String(32), nullable=False),
        sa.Column("user_id", sa.String(32), nullable=False, server_default="local"),
        sa.Column("run_id", sa.String(32), sa.ForeignKey("task_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("files", sa.JSON(), nullable=False),
        sa.Column("dirs", sa.JSON(), nullable=False),
        sa.Column("digest", sa.String(16), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
    )
    op.create_index("ix_task_applies_user_id", "task_applies", ["user_id"])
    op.create_index("ix_task_applies_run_id", "task_applies", ["run_id"])
    op.create_index("ix_task_applies_status", "task_applies", ["status"])
    # At most ONE live apply per run, whatever the code above does: a partial unique index, so history (undone, failed, kept) can be many.
    op.create_index("ux_task_applies_live", "task_applies", ["run_id"], unique=True, sqlite_where=sa.text(LIVE))
    # One plain nullable ADD COLUMN: a check made before this slice names no change (never a table rebuild: see 0006).
    op.add_column("task_checks", sa.Column("proposals_digest", sa.String(16), nullable=True))


def downgrade() -> None:
    op.drop_column("task_checks", "proposals_digest")  # plain DROP COLUMN: a batch rebuild could cascade-delete rows (see 0006)
    op.drop_index("ux_task_applies_live", table_name="task_applies")
    op.drop_index("ix_task_applies_status", table_name="task_applies")
    op.drop_index("ix_task_applies_run_id", table_name="task_applies")
    op.drop_index("ix_task_applies_user_id", table_name="task_applies")
    op.drop_table("task_applies")  # a plain drop of the new table: the runs it hangs off are not touched
