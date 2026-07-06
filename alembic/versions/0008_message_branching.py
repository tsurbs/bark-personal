"""Add message branching: parent_id and active_leaf_id

Revision ID: 0008
Revises: 0007
Create Date: 2026-07-05
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0008"
down_revision: str | Sequence[str] | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("parent_id", sa.String(length=36), nullable=True))
    op.create_index(
        "ix_messages_chat_parent",
        "messages",
        ["chat_id", "parent_id"],
    )
    op.add_column(
        "thread_meta",
        sa.Column("active_leaf_id", sa.String(length=36), nullable=True),
    )

    op.execute(
        """
        UPDATE messages AS m
        SET parent_id = sub.prev_id
        FROM (
            SELECT
                id,
                LAG(id) OVER (
                    PARTITION BY chat_id, thread_id
                    ORDER BY created_at, id
                ) AS prev_id
            FROM messages
        ) AS sub
        WHERE m.id = sub.id AND sub.prev_id IS NOT NULL
        """
    )


def downgrade() -> None:
    op.drop_column("thread_meta", "active_leaf_id")
    op.drop_index("ix_messages_chat_parent", table_name="messages")
    op.drop_column("messages", "parent_id")
