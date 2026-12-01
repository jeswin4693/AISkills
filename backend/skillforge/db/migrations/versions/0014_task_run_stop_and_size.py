"""a task run can be asked to stop while it works, and keeps the limit on how much it may change

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-01
"""
import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Two plain ADD COLUMNs with a default, so rows that exist keep working: no stop was asked, and a limit of 0 means "the tier's default" (never a table rebuild: see 0006).
    op.add_column("task_runs", sa.Column("stop_requested", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("task_runs", sa.Column("max_changed_lines", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    op.drop_column("task_runs", "max_changed_lines")  # plain DROP COLUMN: a batch rebuild could cascade-delete rows (see 0006)
    op.drop_column("task_runs", "stop_requested")
