"""Phase 19: the admin's client list and emails to clients

- ``clients.unsubscribed_at``: off the mailing list.
- ``client_messages``: what an admin wrote, to one client or to all of them.

Revision ID: 9c1d5f7a2e34
Revises: 42b281af21fe
Create Date: 2026-12-30 12:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9c1d5f7a2e34"
down_revision: str | None = "42b281af21fe"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "clients", sa.Column("unsubscribed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_table(
        "client_messages",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("client_id", sa.UUID(), nullable=True),
        sa.Column("subject", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("sent_by", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["client_id"],
            ["clients.id"],
            name=op.f("fk_client_messages_client_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["sent_by"], ["users.id"], name=op.f("fk_client_messages_sent_by"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_client_messages")),
    )
    op.create_index(op.f("ix_client_messages_client_id"), "client_messages", ["client_id"])


def downgrade() -> None:
    op.drop_table("client_messages")
    op.drop_column("clients", "unsubscribed_at")
