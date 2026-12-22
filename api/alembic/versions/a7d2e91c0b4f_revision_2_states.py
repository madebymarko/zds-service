"""Revision 2: the owner's workflow replaces the quote-and-accept gate

- ``triaged`` is renamed ``in_progress`` (same meaning: the technician is working).
- ``system`` joins ``user_role``, as the actor for auto-assignment. A check
  constraint keeps it off ``users``.
- ``faults`` gains the charge notice the client was shown, and ``started_at``.
- Live faults leave the retired states, each with an audit row naming why:
    quoted, declined -> cancelled    the client never agreed to go ahead
    accepted         -> reported     agreed; waiting for the admin to assign
    resolved         -> in_progress  the technician now closes the job themselves
  ``reported`` faults stay where they are: under Revision 2 that means
  "unassigned", which is what the admin needs to see.

The downgrade renames the state back and drops the columns, but does not move
faults back into retired states: the audit rows say where they were.

Revision ID: a7d2e91c0b4f
Revises: ce6163b6a656
Create Date: 2026-12-22 10:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7d2e91c0b4f"
down_revision: str | None = "ce6163b6a656"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MOVES = (
    ("quoted", "cancelled", "Revision 2: an unfinished report under the old quote rule"),
    ("declined", "cancelled", "Revision 2: the client declined the charge under the old rule"),
    ("accepted", "reported", "Revision 2: agreed under the old rule; awaiting assignment"),
    ("resolved", "in_progress", "Revision 2: the technician now closes the job with the invoice"),
)


def upgrade() -> None:
    # A new enum label cannot be used in the transaction that adds it.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE user_role ADD VALUE IF NOT EXISTS 'system'")

    op.execute("ALTER TYPE fault_state RENAME VALUE 'triaged' TO 'in_progress'")

    op.create_check_constraint("role_not_system", "users", "role <> 'system'")
    op.add_column("faults", sa.Column("charge_notice_text", sa.Text(), nullable=True))
    op.add_column(
        "faults", sa.Column("charge_notice_shown_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("faults", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))

    for from_state, to_state, reason in MOVES:
        op.execute(
            sa.text(
                """
                WITH moved AS (
                    UPDATE faults SET state = CAST(:to_state AS fault_state), updated_at = now()
                    WHERE state = CAST(:from_state AS fault_state)
                    RETURNING id
                )
                INSERT INTO fault_transitions
                    (fault_id, from_state, to_state, actor_id, actor_role, reason, occurred_at)
                SELECT id, CAST(:from_state AS fault_state), CAST(:to_state AS fault_state),
                       NULL, 'system', :reason, now()
                FROM moved
                """
            ).bindparams(from_state=from_state, to_state=to_state, reason=reason)
        )


def downgrade() -> None:
    op.drop_column("faults", "started_at")
    op.drop_column("faults", "charge_notice_shown_at")
    op.drop_column("faults", "charge_notice_text")
    op.drop_constraint("role_not_system", "users", type_="check")
    op.execute("ALTER TYPE fault_state RENAME VALUE 'in_progress' TO 'triaged'")
    # 'system' stays in user_role: Postgres cannot drop an enum label, and the
    # audit rows written by the upgrade still name it.
