"""a task plan can say which earlier plan's answers it was made again from

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-30
"""
import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Plans that already exist were made from the request alone, so they have no origin. A plain ADD COLUMN, never a table rebuild (see 0006).
    op.add_column("plan_sessions", sa.Column("origin", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("plan_sessions", "origin")  # plain DROP COLUMN: a batch rebuild could cascade-delete rows (see 0006)
