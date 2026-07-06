"""Add thread_meta for custom titles and soft-deleted threads

Revision ID: 0007
Revises: 0006
Create Date: 2026-07-04
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0007"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "thread_meta",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("chat_id", sa.String(length=36), sa.ForeignKey("chats.id"), nullable=False),
        sa.Column("thread_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=256), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_thread_meta_chat_thread",
        "thread_meta",
        ["chat_id", "thread_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_thread_meta_chat_thread", table_name="thread_meta")
    op.drop_table("thread_meta")
