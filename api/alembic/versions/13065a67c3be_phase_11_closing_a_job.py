"""Phase 11: the technician's report and invoice close the job

- ``fault_reports``: the resolution report (as found, how resolved, minutes spent).
- ``invoice_lines``: the call-out and each spare part, as the technician wrote them.
- ``invoices`` gains who wrote it, and void-and-reissue: ``voided_at``,
  ``voided_by``, ``void_reason``, ``replaces_id``. The unique constraint on
  ``fault_id`` becomes a partial unique index over live (unvoided) invoices.
- Issued invoices are immutable in the database, not just in the API: a
  trigger allows only marking one paid or voided, each once. Lines never change.
- Existing invoices get lines backfilled from their call-out and the parts
  logged under the old rule, so every invoice prints the same way.

Revision ID: 13065a67c3be
Revises: a7d2e91c0b4f
Create Date: 2026-12-23 17:32:55
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "13065a67c3be"
down_revision: str | None = "a7d2e91c0b4f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "fault_reports",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("fault_id", sa.UUID(), nullable=False),
        sa.Column("technician_id", sa.UUID(), nullable=False),
        sa.Column("found", sa.Text(), nullable=False),
        sa.Column("resolution", sa.Text(), nullable=False),
        sa.Column("minutes_spent", sa.Integer(), nullable=False),
        sa.Column(
            "filed_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "minutes_spent >= 0", name=op.f("ck_fault_reports_minutes_spent_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["fault_id"], ["faults.id"], name=op.f("fk_fault_reports_fault_id"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["technician_id"],
            ["users.id"],
            name=op.f("fk_fault_reports_technician_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fault_reports")),
        sa.UniqueConstraint("fault_id", name=op.f("uq_fault_reports_fault_id")),
    )
    op.create_index(
        op.f("ix_fault_reports_technician_id"), "fault_reports", ["technician_id"], unique=False
    )

    op.create_table(
        "invoice_lines",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("invoice_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Enum("call_out", "part", name="invoice_line_kind"), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.CheckConstraint("amount >= 0", name=op.f("ck_invoice_lines_amount_non_negative")),
        sa.ForeignKeyConstraint(
            ["invoice_id"],
            ["invoices.id"],
            name=op.f("fk_invoice_lines_invoice_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invoice_lines")),
    )
    op.create_index(
        op.f("ix_invoice_lines_invoice_id"), "invoice_lines", ["invoice_id"], unique=False
    )

    op.add_column("invoices", sa.Column("written_by", sa.UUID(), nullable=True))
    op.add_column("invoices", sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("invoices", sa.Column("voided_by", sa.UUID(), nullable=True))
    op.add_column("invoices", sa.Column("void_reason", sa.Text(), nullable=True))
    op.add_column("invoices", sa.Column("replaces_id", sa.UUID(), nullable=True))
    op.drop_constraint(op.f("uq_invoices_fault_id"), "invoices", type_="unique")
    op.create_index(op.f("ix_invoices_written_by"), "invoices", ["written_by"], unique=False)
    op.create_index(
        "uq_invoices_live_fault_id",
        "invoices",
        ["fault_id"],
        unique=True,
        postgresql_where=sa.text("voided_at IS NULL"),
    )
    op.create_unique_constraint(op.f("uq_invoices_replaces_id"), "invoices", ["replaces_id"])
    op.create_foreign_key(
        op.f("fk_invoices_voided_by"),
        "invoices",
        "users",
        ["voided_by"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_invoices_replaces_id"),
        "invoices",
        "invoices",
        ["replaces_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_invoices_written_by"),
        "invoices",
        "users",
        ["written_by"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "void_is_complete",
        "invoices",
        "(voided_at IS NULL AND voided_by IS NULL AND void_reason IS NULL)"
        " OR (voided_at IS NOT NULL AND voided_by IS NOT NULL AND void_reason IS NOT NULL)",
    )

    # Backfill lines on invoices computed under the old rule, before the
    # trigger below forbids touching them.
    op.execute(
        """
        INSERT INTO invoice_lines (invoice_id, position, kind, description, amount)
        SELECT id, 0, 'call_out', 'Call-out', call_out_amount FROM invoices
        """
    )
    op.execute(
        """
        INSERT INTO invoice_lines (invoice_id, position, kind, description, amount)
        SELECT i.id,
               row_number() OVER (PARTITION BY i.id ORDER BY p.logged_at, p.id),
               'part', p.description, p.part_cost
        FROM invoices i JOIN parts_replaced p ON p.fault_id = i.fault_id
        """
    )

    op.execute(
        """
        CREATE FUNCTION invoices_immutable() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF (NEW.fault_id, NEW.call_out_amount, NEW.parts_amount, NEW.total, NEW.currency,
                NEW.warranty_applied, NEW.reason_text, NEW.issued_at, NEW.written_by,
                NEW.replaces_id)
               IS DISTINCT FROM
               (OLD.fault_id, OLD.call_out_amount, OLD.parts_amount, OLD.total, OLD.currency,
                OLD.warranty_applied, OLD.reason_text, OLD.issued_at, OLD.written_by,
                OLD.replaces_id)
            THEN
                RAISE EXCEPTION 'an issued invoice cannot be edited. Void it and reissue.'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF OLD.voided_at IS NOT NULL
               AND (NEW.voided_at, NEW.voided_by, NEW.void_reason)
                   IS DISTINCT FROM (OLD.voided_at, OLD.voided_by, OLD.void_reason)
            THEN
                RAISE EXCEPTION 'a voided invoice stays voided'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF OLD.paid_at IS NOT NULL AND NEW.paid_at IS DISTINCT FROM OLD.paid_at THEN
                RAISE EXCEPTION 'an invoice is marked paid once'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER invoices_only_paid_or_voided
        BEFORE UPDATE ON invoices
        FOR EACH ROW EXECUTE FUNCTION invoices_immutable();
        """
    )
    op.execute(
        """
        CREATE FUNCTION invoice_lines_immutable() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'invoice lines cannot be edited. Void the invoice and reissue.'
                USING ERRCODE = 'restrict_violation';
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER invoice_lines_no_update
        BEFORE UPDATE ON invoice_lines
        FOR EACH ROW EXECUTE FUNCTION invoice_lines_immutable();
        """
    )


def downgrade() -> None:
    """Refuses if a fault has a voided invoice beside its live one: the old
    unique constraint cannot hold both, and dropping either would lose history."""
    op.execute("DROP TRIGGER IF EXISTS invoice_lines_no_update ON invoice_lines")
    op.execute("DROP FUNCTION IF EXISTS invoice_lines_immutable()")
    op.execute("DROP TRIGGER IF EXISTS invoices_only_paid_or_voided ON invoices")
    op.execute("DROP FUNCTION IF EXISTS invoices_immutable()")

    op.drop_constraint(op.f("ck_invoices_void_is_complete"), "invoices", type_="check")
    op.drop_constraint(op.f("fk_invoices_written_by"), "invoices", type_="foreignkey")
    op.drop_constraint(op.f("fk_invoices_replaces_id"), "invoices", type_="foreignkey")
    op.drop_constraint(op.f("fk_invoices_voided_by"), "invoices", type_="foreignkey")
    op.drop_constraint(op.f("uq_invoices_replaces_id"), "invoices", type_="unique")
    op.drop_index("uq_invoices_live_fault_id", table_name="invoices")
    op.drop_index(op.f("ix_invoices_written_by"), table_name="invoices")
    op.create_unique_constraint(op.f("uq_invoices_fault_id"), "invoices", ["fault_id"])
    op.drop_column("invoices", "replaces_id")
    op.drop_column("invoices", "void_reason")
    op.drop_column("invoices", "voided_by")
    op.drop_column("invoices", "voided_at")
    op.drop_column("invoices", "written_by")

    op.drop_index(op.f("ix_invoice_lines_invoice_id"), table_name="invoice_lines")
    op.drop_table("invoice_lines")
    op.execute("DROP TYPE IF EXISTS invoice_line_kind")
    op.drop_index(op.f("ix_fault_reports_technician_id"), table_name="fault_reports")
    op.drop_table("fault_reports")
