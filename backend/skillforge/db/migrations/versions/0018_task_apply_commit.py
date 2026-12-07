"""an apply can be put on a new git branch as one commit, and the commit is recorded on the apply

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-07
"""
import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

COLUMNS = ("commit_state", "commit_branch", "commit_id", "committed_at", "commit_error")


def upgrade() -> None:
    # Five plain ADD COLUMNs with an empty default, never a table rebuild: a batch rebuild of task_applies could cascade-delete rows that hang off it (see 0006). An apply made before this slice
    # has no commit, and says so with empty values.
    op.add_column("task_applies", sa.Column("commit_state", sa.String(16), nullable=False, server_default=""))
    op.add_column("task_applies", sa.Column("commit_branch", sa.String(120), nullable=False, server_default=""))
    op.add_column("task_applies", sa.Column("commit_id", sa.String(64), nullable=False, server_default=""))
    op.add_column("task_applies", sa.Column("committed_at", sa.String(32), nullable=False, server_default=""))
    op.add_column("task_applies", sa.Column("commit_error", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    for name in reversed(COLUMNS):
        op.drop_column("task_applies", name)  # plain DROP COLUMN: the table and its rows stay
