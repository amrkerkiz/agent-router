"""add hybrid route metadata columns

Revision ID: 0004
Revises: 0003
Create Date: 2026-03-13 00:00:02
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add hybrid routing metadata to routing_log."""
    with op.batch_alter_table("routing_log") as batch_op:
        batch_op.add_column(sa.Column("complexity_score", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("complexity_tier", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("task_family", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("assigned_model", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("assigned_provider", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("assigned_reasoning_level", sa.Text(), nullable=True))


def downgrade() -> None:
    """Remove hybrid routing metadata from routing_log."""
    with op.batch_alter_table("routing_log") as batch_op:
        batch_op.drop_column("assigned_reasoning_level")
        batch_op.drop_column("assigned_provider")
        batch_op.drop_column("assigned_model")
        batch_op.drop_column("task_family")
        batch_op.drop_column("complexity_tier")
        batch_op.drop_column("complexity_score")
