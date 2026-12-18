"""Создать таблицу онлайн-событий online_events.

Revision ID: 0001
Revises:
Create Date: 2026-12-18 06:54:25.103413
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Таблица прослушиваний и индекс для выборки истории пользователя."""
    op.create_table(
        "online_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("track_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_online_events")),
    )
    with op.batch_alter_table("online_events") as batch_op:
        batch_op.create_index(
            batch_op.f("ix_online_events_user_id_id"),
            ["user_id", "id"],
            unique=False,
        )


def downgrade() -> None:
    """Удаляет индекс и таблицу."""
    with op.batch_alter_table("online_events") as batch_op:
        batch_op.drop_index(batch_op.f("ix_online_events_user_id_id"))
    op.drop_table("online_events")
