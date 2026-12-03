"""a task run can carry the check settings the person chose, so its model may check its own change

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-03
"""
import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # One plain nullable ADD COLUMN: a run that exists has no check settings, which is a run with checks off (never a table rebuild: see 0006).
    op.add_column("task_runs", sa.Column("check_plan", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("task_runs", "check_plan")  # plain DROP COLUMN: a batch rebuild could cascade-delete rows (see 0006)
