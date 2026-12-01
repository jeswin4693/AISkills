"""a task plan that is approved can be run, read-only, and the run is kept

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-01
"""
import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A new table: nothing to carry over, and nothing that existing rows hang off, so no rebuild of any other table (see 0006).
    op.create_table(
        "task_runs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.String(32), nullable=False),
        sa.Column("updated_at", sa.String(32), nullable=False),
        sa.Column("user_id", sa.String(32), nullable=False, server_default="local"),
        sa.Column("plan_id", sa.String(32), nullable=False),
        sa.Column("plan_fingerprint", sa.String(64), nullable=False),
        sa.Column("tier", sa.Integer(), nullable=False),
        sa.Column("task", sa.Text(), nullable=False),
        sa.Column("repo_name", sa.String(200), nullable=False),
        sa.Column("repo_ref", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("outcome", sa.String(24), nullable=False),
        sa.Column("rev", sa.Integer(), nullable=False),
        sa.Column("reading_budget", sa.Integer(), nullable=False),
        sa.Column("max_model_tokens", sa.Integer(), nullable=False),
        sa.Column("state", sa.JSON(), nullable=False),
        sa.Column("pause", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("retryable", sa.Boolean(), nullable=False),
    )
    op.create_index("ix_task_runs_user_id", "task_runs", ["user_id"])
    op.create_index("ix_task_runs_plan_id", "task_runs", ["plan_id"])
    op.create_index("ix_task_runs_status", "task_runs", ["status"])


def downgrade() -> None:
    op.drop_index("ix_task_runs_status", table_name="task_runs")
    op.drop_index("ix_task_runs_plan_id", table_name="task_runs")
    op.drop_index("ix_task_runs_user_id", table_name="task_runs")
    op.drop_table("task_runs")
