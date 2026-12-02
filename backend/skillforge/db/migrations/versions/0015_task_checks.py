"""a task run's proposed change can be checked on a throwaway copy, and the check is kept

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-02
"""
import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A new table that hangs off task_runs: nothing to carry over and no rebuild of any other table (see 0006). A check goes with its run (ON DELETE CASCADE).
    op.create_table(
        "task_checks",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.String(32), nullable=False),
        sa.Column("updated_at", sa.String(32), nullable=False),
        sa.Column("user_id", sa.String(32), nullable=False, server_default="local"),
        sa.Column("run_id", sa.String(32), sa.ForeignKey("task_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("outcome", sa.String(24), nullable=False),
        sa.Column("tests_choice", sa.String(24), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
    )
    op.create_index("ix_task_checks_user_id", "task_checks", ["user_id"])
    op.create_index("ix_task_checks_run_id", "task_checks", ["run_id"])
    op.create_index("ix_task_checks_status", "task_checks", ["status"])


def downgrade() -> None:
    op.drop_index("ix_task_checks_status", table_name="task_checks")
    op.drop_index("ix_task_checks_run_id", table_name="task_checks")
    op.drop_index("ix_task_checks_user_id", table_name="task_checks")
    op.drop_table("task_checks")  # a plain drop of the new table: the runs it hangs off are not touched
