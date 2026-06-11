"""Add thread_id to messages and summaries

Revision ID: 0003
Revises: 0002
Create Date: 2026-06-11
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("thread_id", sa.String(length=36), nullable=True))
    op.execute(
        """
        UPDATE messages m
        SET thread_id = c.thread_id
        FROM chats c
        WHERE m.chat_id = c.telegram_chat_id
        """
    )
    op.alter_column("messages", "thread_id", nullable=False)
    op.create_index(
        "ix_messages_chat_thread_created",
        "messages",
        ["chat_id", "thread_id", "created_at"],
    )

    op.add_column("summaries", sa.Column("thread_id", sa.String(length=36), nullable=True))


def downgrade() -> None:
    op.drop_column("summaries", "thread_id")
    op.drop_index("ix_messages_chat_thread_created", table_name="messages")
    op.drop_column("messages", "thread_id")
