"""initial schema

Creates every table, and the trigger that makes `fee_schedules` append-only:
changing a fee inserts a new version, so an existing quote's pinned amount can
never be rewritten.

Revision ID: ce6163b6a656
Revises:
Create Date: 2026-12-17 01:20:17.650270
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "ce6163b6a656"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "clients",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("contact_name", sa.String(length=200), nullable=True),
        sa.Column("contact_email", sa.String(length=320), nullable=True),
        sa.Column("contact_phone", sa.String(length=40), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_clients")),
    )
    op.create_table(
        "otp_codes",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("code_hash", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("requested_ip", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_otp_codes")),
    )
    op.create_index(op.f("ix_otp_codes_created_at"), "otp_codes", ["created_at"], unique=False)
    op.create_index(op.f("ix_otp_codes_email"), "otp_codes", ["email"], unique=False)
    op.create_index(op.f("ix_otp_codes_requested_ip"), "otp_codes", ["requested_ip"], unique=False)
    op.create_table(
        "sites",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("client_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("address", sa.Text(), nullable=False),
        sa.Column("installed_on", sa.Date(), nullable=False),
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
            ["client_id"], ["clients.id"], name=op.f("fk_sites_client_id"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sites")),
    )
    op.create_index(op.f("ix_sites_client_id"), "sites", ["client_id"], unique=False)
    op.create_table(
        "users",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "role", sa.Enum("client", "office", "technician", name="user_role"), nullable=False
        ),
        sa.Column("client_id", sa.UUID(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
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
            ["client_id"], ["clients.id"], name=op.f("fk_users_client_id"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
    )
    op.create_index(op.f("ix_users_client_id"), "users", ["client_id"], unique=False)
    op.create_index(op.f("ix_users_email"), "users", ["email"], unique=True)
    op.create_table(
        "fee_schedules",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("call_out_fee", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("created_by", sa.UUID(), nullable=True),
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
        sa.CheckConstraint(
            "call_out_fee >= 0", name=op.f("ck_fee_schedules_call_out_fee_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_fee_schedules_created_by"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fee_schedules")),
        sa.UniqueConstraint("version", name=op.f("uq_fee_schedules_version")),
    )
    op.create_index(op.f("ix_fee_schedules_version"), "fee_schedules", ["version"], unique=False)
    op.create_table(
        "installations",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("site_id", sa.UUID(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum("cctv", "gate", "intercom", "alarm", name="installation_kind"),
            nullable=False,
        ),
        sa.Column("installed_on", sa.Date(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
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
            ["site_id"], ["sites.id"], name=op.f("fk_installations_site_id"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_installations")),
    )
    op.create_index(op.f("ix_installations_site_id"), "installations", ["site_id"], unique=False)
    op.create_table(
        "notification_outbox",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("target_user_id", sa.UUID(), nullable=False),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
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
            ["target_user_id"],
            ["users.id"],
            name=op.f("fk_notification_outbox_target_user_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_outbox")),
    )
    op.create_index(
        op.f("ix_notification_outbox_available_at"),
        "notification_outbox",
        ["available_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_notification_outbox_delivered_at"),
        "notification_outbox",
        ["delivered_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_notification_outbox_target_user_id"),
        "notification_outbox",
        ["target_user_id"],
        unique=False,
    )
    op.create_table(
        "push_subscriptions",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("endpoint", sa.Text(), nullable=False),
        sa.Column("p256dh", sa.Text(), nullable=False),
        sa.Column("auth", sa.Text(), nullable=False),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_push_subscriptions_user_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_push_subscriptions")),
        sa.UniqueConstraint("endpoint", name=op.f("uq_push_subscriptions_endpoint")),
    )
    op.create_index(
        op.f("ix_push_subscriptions_user_id"), "push_subscriptions", ["user_id"], unique=False
    )
    op.create_table(
        "technician_skills",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum("cctv", "gate", "intercom", "alarm", name="installation_kind"),
            nullable=False,
        ),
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
            ["user_id"], ["users.id"], name=op.f("fk_technician_skills_user_id"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_technician_skills")),
        sa.UniqueConstraint("user_id", "kind", name=op.f("uq_technician_skills_user_id_kind")),
    )
    op.create_index(
        op.f("ix_technician_skills_user_id"), "technician_skills", ["user_id"], unique=False
    )
    op.create_table(
        "faults",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("installation_id", sa.UUID(), nullable=False),
        sa.Column("client_id", sa.UUID(), nullable=False),
        sa.Column(
            "state",
            sa.Enum(
                "reported",
                "quoted",
                "accepted",
                "declined",
                "assigned",
                "triaged",
                "resolved",
                "closed",
                "reopened",
                "cancelled",
                name="fault_state",
            ),
            nullable=False,
        ),
        sa.Column("reported_by", sa.UUID(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column(
            "classification",
            sa.Enum(
                "cctv_no_picture",
                "cctv_offline",
                "cctv_image_quality",
                "cctv_recording",
                "cctv_remote_view",
                "gate_not_opening",
                "gate_not_closing",
                "gate_remote_or_keypad",
                "gate_mechanical",
                "intercom_audio",
                "intercom_video",
                "intercom_door_release",
                "alarm_false_trigger",
                "alarm_will_not_arm",
                "alarm_siren",
                "alarm_keypad_or_fault",
                "alarm_no_signal",
                "alarm_detector",
                "alarm_tamper",
                "mains_power",
                "battery_backup",
                "network_connectivity",
                "physical_damage",
                "other",
                name="fault_classification",
            ),
            nullable=True,
        ),
        sa.Column("assigned_to", sa.UUID(), nullable=True),
        sa.Column("reopened_from", sa.UUID(), nullable=True),
        sa.Column("parent_call_out_waived", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("resolved_on", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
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
            ["assigned_to"], ["users.id"], name=op.f("fk_faults_assigned_to"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["client_id"], ["clients.id"], name=op.f("fk_faults_client_id"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["installation_id"],
            ["installations.id"],
            name=op.f("fk_faults_installation_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reopened_from"],
            ["faults.id"],
            name=op.f("fk_faults_reopened_from"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reported_by"], ["users.id"], name=op.f("fk_faults_reported_by"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_faults")),
    )
    op.create_index(op.f("ix_faults_assigned_to"), "faults", ["assigned_to"], unique=False)
    op.create_index(op.f("ix_faults_classification"), "faults", ["classification"], unique=False)
    op.create_index(op.f("ix_faults_client_id"), "faults", ["client_id"], unique=False)
    op.create_index(op.f("ix_faults_installation_id"), "faults", ["installation_id"], unique=False)
    op.create_index(op.f("ix_faults_reopened_from"), "faults", ["reopened_from"], unique=False)
    op.create_index(op.f("ix_faults_state"), "faults", ["state"], unique=False)
    op.create_table(
        "fault_transitions",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("fault_id", sa.UUID(), nullable=False),
        sa.Column(
            "from_state",
            sa.Enum(
                "reported",
                "quoted",
                "accepted",
                "declined",
                "assigned",
                "triaged",
                "resolved",
                "closed",
                "reopened",
                "cancelled",
                name="fault_state",
            ),
            nullable=True,
        ),
        sa.Column(
            "to_state",
            sa.Enum(
                "reported",
                "quoted",
                "accepted",
                "declined",
                "assigned",
                "triaged",
                "resolved",
                "closed",
                "reopened",
                "cancelled",
                name="fault_state",
            ),
            nullable=False,
        ),
        sa.Column("actor_id", sa.UUID(), nullable=True),
        sa.Column(
            "actor_role", sa.Enum("client", "office", "technician", name="user_role"), nullable=True
        ),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
            name=op.f("fk_fault_transitions_actor_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["fault_id"],
            ["faults.id"],
            name=op.f("fk_fault_transitions_fault_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fault_transitions")),
    )
    op.create_index(
        op.f("ix_fault_transitions_fault_id"), "fault_transitions", ["fault_id"], unique=False
    )
    op.create_index(
        op.f("ix_fault_transitions_occurred_at"), "fault_transitions", ["occurred_at"], unique=False
    )
    op.create_table(
        "invoices",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("fault_id", sa.UUID(), nullable=False),
        sa.Column("call_out_amount", sa.Integer(), nullable=False),
        sa.Column("parts_amount", sa.Integer(), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("warranty_applied", sa.Boolean(), nullable=False),
        sa.Column("reason_text", sa.Text(), nullable=False),
        sa.Column(
            "issued_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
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
            ["fault_id"], ["faults.id"], name=op.f("fk_invoices_fault_id"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invoices")),
        sa.UniqueConstraint("fault_id", name=op.f("uq_invoices_fault_id")),
    )
    op.create_index(op.f("ix_invoices_fault_id"), "invoices", ["fault_id"], unique=False)
    op.create_table(
        "parts_replaced",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("fault_id", sa.UUID(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("part_cost", sa.Integer(), nullable=False),
        sa.Column("logged_by", sa.UUID(), nullable=False),
        sa.Column(
            "logged_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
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
        sa.CheckConstraint("part_cost >= 0", name=op.f("ck_parts_replaced_part_cost_non_negative")),
        sa.ForeignKeyConstraint(
            ["fault_id"], ["faults.id"], name=op.f("fk_parts_replaced_fault_id"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["logged_by"],
            ["users.id"],
            name=op.f("fk_parts_replaced_logged_by"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_parts_replaced")),
    )
    op.create_index(
        op.f("ix_parts_replaced_fault_id"), "parts_replaced", ["fault_id"], unique=False
    )
    op.create_table(
        "quotes",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("fault_id", sa.UUID(), nullable=False),
        sa.Column("fee_schedule_version", sa.Integer(), nullable=False),
        sa.Column("call_out_fee", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("warranty_condition_text", sa.Text(), nullable=False),
        sa.Column(
            "issued_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("declined_at", sa.DateTime(timezone=True), nullable=True),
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
            ["fault_id"], ["faults.id"], name=op.f("fk_quotes_fault_id"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_quotes")),
    )
    op.create_index(op.f("ix_quotes_fault_id"), "quotes", ["fault_id"], unique=False)

    # `fee_schedules` is append-only. Changing a fee inserts a new row; the
    # quote pins a version and the invoice reads the pinned version, so history
    # never rewrites itself. Enforce that in the database, not only in code.
    op.execute(
        """
        CREATE FUNCTION fee_schedules_append_only() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION
                'fee_schedules is append-only: % is not allowed. Insert a new version instead.',
                TG_OP
                USING ERRCODE = 'restrict_violation';
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER fee_schedules_no_update_or_delete
        BEFORE UPDATE OR DELETE ON fee_schedules
        FOR EACH ROW EXECUTE FUNCTION fee_schedules_append_only();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS fee_schedules_no_update_or_delete ON fee_schedules")
    op.execute("DROP FUNCTION IF EXISTS fee_schedules_append_only()")
    op.drop_index(op.f("ix_quotes_fault_id"), table_name="quotes")
    op.drop_table("quotes")
    op.drop_index(op.f("ix_parts_replaced_fault_id"), table_name="parts_replaced")
    op.drop_table("parts_replaced")
    op.drop_index(op.f("ix_invoices_fault_id"), table_name="invoices")
    op.drop_table("invoices")
    op.drop_index(op.f("ix_fault_transitions_occurred_at"), table_name="fault_transitions")
    op.drop_index(op.f("ix_fault_transitions_fault_id"), table_name="fault_transitions")
    op.drop_table("fault_transitions")
    op.drop_index(op.f("ix_faults_state"), table_name="faults")
    op.drop_index(op.f("ix_faults_reopened_from"), table_name="faults")
    op.drop_index(op.f("ix_faults_installation_id"), table_name="faults")
    op.drop_index(op.f("ix_faults_client_id"), table_name="faults")
    op.drop_index(op.f("ix_faults_classification"), table_name="faults")
    op.drop_index(op.f("ix_faults_assigned_to"), table_name="faults")
    op.drop_table("faults")
    op.drop_index(op.f("ix_technician_skills_user_id"), table_name="technician_skills")
    op.drop_table("technician_skills")
    op.drop_index(op.f("ix_push_subscriptions_user_id"), table_name="push_subscriptions")
    op.drop_table("push_subscriptions")
    op.drop_index(op.f("ix_notification_outbox_target_user_id"), table_name="notification_outbox")
    op.drop_index(op.f("ix_notification_outbox_delivered_at"), table_name="notification_outbox")
    op.drop_index(op.f("ix_notification_outbox_available_at"), table_name="notification_outbox")
    op.drop_table("notification_outbox")
    op.drop_index(op.f("ix_installations_site_id"), table_name="installations")
    op.drop_table("installations")
    op.drop_index(op.f("ix_fee_schedules_version"), table_name="fee_schedules")
    op.drop_table("fee_schedules")
    op.drop_index(op.f("ix_users_email"), table_name="users")
    op.drop_index(op.f("ix_users_client_id"), table_name="users")
    op.drop_table("users")
    op.drop_index(op.f("ix_sites_client_id"), table_name="sites")
    op.drop_table("sites")
    op.drop_index(op.f("ix_otp_codes_requested_ip"), table_name="otp_codes")
    op.drop_index(op.f("ix_otp_codes_email"), table_name="otp_codes")
    op.drop_index(op.f("ix_otp_codes_created_at"), table_name="otp_codes")
    op.drop_table("otp_codes")
    op.drop_table("clients")

    # Autogenerate does not drop the enum types it created; without this a
    # downgrade followed by an upgrade fails on CREATE TYPE.
    for enum_name in ("fault_classification", "fault_state", "installation_kind", "user_role"):
        op.execute(f"DROP TYPE IF EXISTS {enum_name}")
