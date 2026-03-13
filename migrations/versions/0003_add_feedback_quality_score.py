"""add quality_score column to feedback

Revision ID: 0003
Revises: 0002
Create Date: 2026-03-13 00:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add quality_score FLOAT column to feedback table."""
    with op.batch_alter_table("feedback") as batch_op:
        batch_op.add_column(sa.Column("quality_score", sa.Float(), nullable=True))


def downgrade() -> None:
    """Remove quality_score column from feedback table."""
    with op.batch_alter_table("feedback") as batch_op:
        batch_op.drop_column("quality_score")
