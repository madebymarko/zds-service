"""Phase 12: the client confirms the fix, rates it and comments

One ``feedback`` row per subject (a fault now, an installation report from
Phase 14). ``resolved`` is set for faults only. The technician and system kind
are copied in so the admin's list filters without joins.

Revision ID: 62fb48f8f878
Revises: 13065a67c3be
Create Date: 2026-12-23 17:50:31
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "62fb48f8f878"
down_revision: str | None = "13065a67c3be"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "feedback",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("client_id", sa.UUID(), nullable=False),
        sa.Column(
            "subject_kind",
            sa.Enum("fault", "installation", name="feedback_subject"),
            nullable=False,
        ),
        sa.Column("subject_id", sa.UUID(), nullable=False),
        sa.Column("technician_id", sa.UUID(), nullable=True),
        sa.Column(
            "system_kind",
            postgresql.ENUM(name="installation_kind", create_type=False),
            nullable=True,
        ),
        sa.Column("resolved", sa.Boolean(), nullable=True),
        sa.Column("rating", sa.SmallInteger(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("submitted_by", sa.UUID(), nullable=False),
        sa.Column(
            "submitted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(subject_kind = 'fault') = (resolved IS NOT NULL)",
            name=op.f("ck_feedback_resolved_for_faults_only"),
        ),
        sa.CheckConstraint("rating BETWEEN 1 AND 5", name=op.f("ck_feedback_rating_one_to_five")),
        sa.ForeignKeyConstraint(
            ["client_id"], ["clients.id"], name=op.f("fk_feedback_client_id"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["submitted_by"],
            ["users.id"],
            name=op.f("fk_feedback_submitted_by"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["technician_id"],
            ["users.id"],
            name=op.f("fk_feedback_technician_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_feedback")),
        sa.UniqueConstraint(
            "subject_kind", "subject_id", name=op.f("uq_feedback_subject_kind_subject_id")
        ),
    )
    op.create_index(op.f("ix_feedback_submitted_at"), "feedback", ["submitted_at"], unique=False)
    op.create_index(op.f("ix_feedback_technician_id"), "feedback", ["technician_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_feedback_technician_id"), table_name="feedback")
    op.drop_index(op.f("ix_feedback_submitted_at"), table_name="feedback")
    op.drop_table("feedback")
    op.execute("DROP TYPE IF EXISTS feedback_subject")
