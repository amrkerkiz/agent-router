"""add anchor_phrases column to agents

Revision ID: 0002
Revises: 0001
Create Date: 2026-03-12 00:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add anchor_phrases TEXT column to agents table."""
    with op.batch_alter_table("agents") as batch_op:
        batch_op.add_column(
            sa.Column("anchor_phrases", sa.Text(), nullable=False, server_default="[]")
        )


def downgrade() -> None:
    """Remove anchor_phrases column from agents table."""
    with op.batch_alter_table("agents") as batch_op:
        batch_op.drop_column("anchor_phrases")
