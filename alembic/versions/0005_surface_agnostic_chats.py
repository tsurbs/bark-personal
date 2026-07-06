"""Surface-agnostic chat identity and push subscriptions

Revision ID: 0005
Revises: 0004
Create Date: 2026-07-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # --- chats: add UUID id before repointing FKs ---
    op.add_column("chats", sa.Column("id", sa.String(length=36), nullable=True))
    op.add_column(
        "chats",
        sa.Column("surface", sa.String(length=16), server_default="telegram", nullable=False),
    )
    op.add_column("chats", sa.Column("owner_id", sa.String(length=64), nullable=True))

    op.execute("UPDATE chats SET id = gen_random_uuid()::text WHERE id IS NULL")
    op.alter_column("chats", "id", nullable=False)

    # --- messages: repoint FK to chats.id while PK is still telegram_chat_id ---
    op.add_column("messages", sa.Column("chat_uuid", sa.String(length=36), nullable=True))
    op.execute(
        """
        UPDATE messages m
        SET chat_uuid = c.id
        FROM chats c
        WHERE m.chat_id = c.telegram_chat_id
        """
    )
    op.drop_constraint("messages_chat_id_fkey", "messages", type_="foreignkey")
    op.drop_index("ix_messages_chat_created", table_name="messages")
    op.drop_index("ix_messages_chat_thread_created", table_name="messages")
    op.drop_column("messages", "chat_id")
    op.alter_column("messages", "chat_uuid", new_column_name="chat_id", nullable=False)

    # --- reminders: repoint FK to chats.id ---
    op.add_column("reminders", sa.Column("chat_uuid", sa.String(length=36), nullable=True))
    op.execute(
        """
        UPDATE reminders r
        SET chat_uuid = c.id
        FROM chats c
        WHERE r.chat_id = c.telegram_chat_id
        """
    )
    op.drop_constraint("reminders_chat_id_fkey", "reminders", type_="foreignkey")
    op.drop_column("reminders", "chat_id")
    op.alter_column("reminders", "chat_uuid", new_column_name="chat_id", nullable=False)

    # --- summaries: repoint FK to chats.id ---
    op.add_column("summaries", sa.Column("chat_uuid", sa.String(length=36), nullable=True))
    op.execute(
        """
        UPDATE summaries s
        SET chat_uuid = c.id
        FROM chats c
        WHERE s.chat_id = c.telegram_chat_id
        """
    )
    op.drop_constraint("summaries_chat_id_fkey", "summaries", type_="foreignkey")
    op.drop_column("summaries", "chat_id")
    op.alter_column("summaries", "chat_uuid", new_column_name="chat_id", nullable=False)

    # --- chats: swap primary key now that child FKs are dropped ---
    op.drop_constraint("chats_pkey", "chats", type_="primary")
    op.create_primary_key("chats_pkey", "chats", ["id"])
    op.alter_column("chats", "telegram_chat_id", nullable=True)
    op.create_index("ix_chats_telegram_chat_id", "chats", ["telegram_chat_id"], unique=True)
    op.create_index("ix_chats_surface_owner", "chats", ["surface", "owner_id"], unique=True)

    op.create_foreign_key("messages_chat_id_fkey", "messages", "chats", ["chat_id"], ["id"])
    op.create_index("ix_messages_chat_created", "messages", ["chat_id", "created_at"])
    op.create_index(
        "ix_messages_chat_thread_created",
        "messages",
        ["chat_id", "thread_id", "created_at"],
    )
    op.create_foreign_key("reminders_chat_id_fkey", "reminders", "chats", ["chat_id"], ["id"])
    op.create_foreign_key("summaries_chat_id_fkey", "summaries", "chats", ["chat_id"], ["id"])

    # --- push subscriptions ---
    op.create_table(
        "push_subscriptions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("chat_id", sa.String(length=36), nullable=False),
        sa.Column("endpoint", sa.Text(), nullable=False),
        sa.Column("subscription_json", JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["chat_id"], ["chats.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("endpoint"),
    )
    op.create_index("ix_push_subscriptions_chat_id", "push_subscriptions", ["chat_id"])


def downgrade() -> None:
    conn = op.get_bind()
    non_telegram = conn.execute(
        sa.text("SELECT count(*) FROM chats WHERE telegram_chat_id IS NULL")
    ).scalar_one()
    if non_telegram:
        raise RuntimeError(
            "Cannot downgrade past revision 0005: "
            f"{non_telegram} chat(s) have no telegram_chat_id (created via a "
            "non-Telegram surface) and cannot be represented by the legacy schema."
        )

    op.drop_index("ix_push_subscriptions_chat_id", table_name="push_subscriptions")
    op.drop_table("push_subscriptions")

    # summaries
    op.add_column("summaries", sa.Column("chat_tg_id", sa.BigInteger(), nullable=True))
    op.execute(
        """
        UPDATE summaries s
        SET chat_tg_id = c.telegram_chat_id
        FROM chats c
        WHERE s.chat_id = c.id
        """
    )
    op.drop_constraint("summaries_chat_id_fkey", "summaries", type_="foreignkey")
    op.drop_column("summaries", "chat_id")
    op.alter_column("summaries", "chat_tg_id", new_column_name="chat_id", nullable=False)
    op.create_foreign_key(
        "summaries_chat_id_fkey",
        "summaries",
        "chats",
        ["chat_id"],
        ["telegram_chat_id"],
    )

    # reminders
    op.add_column("reminders", sa.Column("chat_tg_id", sa.BigInteger(), nullable=True))
    op.execute(
        """
        UPDATE reminders r
        SET chat_tg_id = c.telegram_chat_id
        FROM chats c
        WHERE r.chat_id = c.id
        """
    )
    op.drop_constraint("reminders_chat_id_fkey", "reminders", type_="foreignkey")
    op.drop_column("reminders", "chat_id")
    op.alter_column("reminders", "chat_tg_id", new_column_name="chat_id", nullable=False)
    op.create_foreign_key(
        "reminders_chat_id_fkey",
        "reminders",
        "chats",
        ["chat_id"],
        ["telegram_chat_id"],
    )

    # messages
    op.add_column("messages", sa.Column("chat_tg_id", sa.BigInteger(), nullable=True))
    op.execute(
        """
        UPDATE messages m
        SET chat_tg_id = c.telegram_chat_id
        FROM chats c
        WHERE m.chat_id = c.id
        """
    )
    op.drop_constraint("messages_chat_id_fkey", "messages", type_="foreignkey")
    op.drop_index("ix_messages_chat_created", table_name="messages")
    op.drop_index("ix_messages_chat_thread_created", table_name="messages")
    op.drop_column("messages", "chat_id")
    op.alter_column("messages", "chat_tg_id", new_column_name="chat_id", nullable=False)
    op.create_foreign_key(
        "messages_chat_id_fkey",
        "messages",
        "chats",
        ["chat_id"],
        ["telegram_chat_id"],
    )
    op.create_index("ix_messages_chat_created", "messages", ["chat_id", "created_at"])
    op.create_index(
        "ix_messages_chat_thread_created",
        "messages",
        ["chat_id", "thread_id", "created_at"],
    )

    # chats
    op.drop_index("ix_chats_surface_owner", table_name="chats")
    op.drop_index("ix_chats_telegram_chat_id", table_name="chats")
    op.drop_constraint("chats_pkey", "chats", type_="primary")
    op.create_primary_key("chats_pkey", "chats", ["telegram_chat_id"])
    op.drop_column("chats", "owner_id")
    op.drop_column("chats", "surface")
    op.drop_column("chats", "id")
