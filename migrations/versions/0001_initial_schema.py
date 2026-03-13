"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-03-13 00:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the initial Agent Router schema."""
    op.create_table(
        "agents",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("tags", sa.Text(), nullable=False),
        sa.Column("anchor_embedding", sa.LargeBinary(), nullable=True),
        sa.Column("updated_at", sa.Text(), nullable=False),
    )
    op.create_table(
        "rule_set",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("rule_type", sa.Text(), nullable=False),
        sa.Column("pattern", sa.Text(), nullable=False),
        sa.Column("agent_ids", sa.Text(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("effect", sa.Text(), nullable=False),
    )
    op.create_table(
        "routing_log",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("request_id", sa.Text(), nullable=False, unique=True),
        sa.Column("task", sa.Text(), nullable=False),
        sa.Column("chosen_agent_id", sa.Text(), nullable=False),
        sa.Column("strategy", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("latency_ms", sa.Float(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
    )
    op.create_table(
        "routing_log_alternatives",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("routing_log_id", sa.Text(), nullable=False),
        sa.Column("agent_id", sa.Text(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["routing_log_id"], ["routing_log.id"]),
    )
    op.create_table(
        "bandit_state",
        sa.Column("agent_id", sa.Text(), primary_key=True),
        sa.Column("a_matrix", sa.LargeBinary(), nullable=False),
        sa.Column("b_vector", sa.LargeBinary(), nullable=False),
        sa.Column("dims", sa.Text(), nullable=False),
    )
    op.create_table(
        "feedback",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("request_id", sa.Text(), nullable=False, unique=True),
        sa.Column("agent_id", sa.Text(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("reward", sa.Float(), nullable=False),
        sa.Column("latency_ms", sa.Float(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("processed_at", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    """Drop the initial Agent Router schema."""
    op.drop_table("feedback")
    op.drop_table("bandit_state")
    op.drop_table("routing_log_alternatives")
    op.drop_table("routing_log")
    op.drop_table("rule_set")
    op.drop_table("agents")
