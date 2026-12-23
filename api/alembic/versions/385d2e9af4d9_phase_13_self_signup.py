"""Phase 13: clients sign up and add their own sites and systems

- ``installed_on`` becomes nullable on sites and installations: a client adding
  their own gate motor may not know when it went in.
- ``installations.source``: ``zds`` (installed and enrolled by a technician) or
  ``client`` (added at self-signup). Existing rows are ZDS installations.

The downgrade fills unknown dates with the day the row was created, since the
old schema cannot hold an unknown date.

Revision ID: 385d2e9af4d9
Revises: 62fb48f8f878
Create Date: 2026-12-23 21:54:18.668052
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "385d2e9af4d9"
down_revision: str | None = "62fb48f8f878"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    source = postgresql.ENUM("zds", "client", name="installation_source")
    source.create(op.get_bind(), checkfirst=True)
    op.add_column(
        "installations",
        sa.Column(
            "source",
            postgresql.ENUM(name="installation_source", create_type=False),
            server_default="zds",
            nullable=False,
        ),
    )
    op.alter_column("installations", "installed_on", existing_type=sa.DATE(), nullable=True)
    op.alter_column("sites", "installed_on", existing_type=sa.DATE(), nullable=True)


def downgrade() -> None:
    op.execute("UPDATE sites SET installed_on = created_at::date WHERE installed_on IS NULL")
    op.execute(
        "UPDATE installations SET installed_on = created_at::date WHERE installed_on IS NULL"
    )
    op.alter_column("sites", "installed_on", existing_type=sa.DATE(), nullable=False)
    op.alter_column("installations", "installed_on", existing_type=sa.DATE(), nullable=False)
    op.drop_column("installations", "source")
    op.execute("DROP TYPE IF EXISTS installation_source")
