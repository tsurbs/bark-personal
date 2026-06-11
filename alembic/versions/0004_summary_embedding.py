"""Add embedding column to summaries

Revision ID: 0004
Revises: 0003
Create Date: 2026-06-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

from alembic import op

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("summaries", sa.Column("embedding", Vector(1536), nullable=True))


def downgrade() -> None:
    op.drop_column("summaries", "embedding")
