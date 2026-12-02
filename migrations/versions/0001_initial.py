"""Initial schema + reporting views.

Revision ID: 0001
Revises:
Create Date: 2026-12-02
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
JSON = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "intake_messages",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("graph_message_id", sa.String(300), nullable=False),
        sa.Column("internet_message_id", sa.String(300), unique=True),
        sa.Column("sender", sa.String(200)),
        sa.Column("subject", sa.String(500)),
        sa.Column("received_at", TS),
        sa.Column("mode", sa.String(10), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("error", sa.Text),
        sa.Column("processed_at", TS, nullable=False),
    )
    op.create_table(
        "intake_documents",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("message_id", sa.Integer, sa.ForeignKey("intake_messages.id", ondelete="SET NULL")),
        sa.Column("file_name", sa.String(300), nullable=False),
        sa.Column("stored_path", sa.String(500)),
        sa.Column("sha256", sa.String(64), index=True),
        sa.Column("parser", sa.String(40)),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("extracted", JSON),
        sa.Column("error", sa.Text),
        sa.Column("received_at", TS),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("reviewed_by", sa.String(120)),
        sa.Column("reviewed_at", TS),
    )
    op.create_index("ix_intake_documents_status", "intake_documents", ["status"])

    op.create_table(
        "containers",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("order_number", sa.String(32), nullable=False),
        sa.Column("container_number", sa.String(32), nullable=False),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("status_id", sa.String(4), nullable=False),
        sa.Column("forwarder", sa.String(80)),
        sa.Column("incoming_notes", sa.Text),
        sa.Column("requested_gate", sa.String(20)),
        sa.Column("gate", sa.String(20)),
        *[sa.Column(n, TS) for n in ("dropped_by_forwarder", "requested_transfer", "driving_to_gate", "placed_at_gate",
                                      "started_emptying", "emptying_paused", "emptying_resumed", "finished_emptying",
                                      "picked_from_gate", "dropped_for_return")],
        sa.Column("started_emptying_user", sa.String(120)),
        sa.Column("finished_emptying_user", sa.String(120)),
        sa.Column("number_of_people", sa.Integer),
        sa.Column("loading_type", sa.String(40)),
        sa.Column("emptying_method", sa.String(40)),
        sa.Column("unload_date", sa.Date),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("legacy_ref", sa.String(200)),
        sa.Column("intake_document_id", sa.Integer, sa.ForeignKey("intake_documents.id", ondelete="SET NULL")),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.UniqueConstraint("order_number", "container_number", name="uq_container_order"),
    )
    op.create_index("ix_containers_status", "containers", ["status"])
    op.create_index("ix_containers_container_number", "containers", ["container_number"])
    op.create_index("ix_containers_dropped", "containers", ["dropped_by_forwarder"])

    op.create_table(
        "gates",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("title", sa.String(20), nullable=False, unique=True),
        sa.Column("area", sa.String(40)),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("container", sa.String(32)),
        sa.Column("timestamp", TS),
        sa.Column("comment", sa.Text),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
    )
    op.create_table(
        "container_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("container_id", sa.Integer, sa.ForeignKey("containers.id", ondelete="CASCADE")),
        sa.Column("gate", sa.String(20)),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("from_status", sa.String(40)),
        sa.Column("to_status", sa.String(40)),
        sa.Column("at", TS, nullable=False),
        sa.Column("actor", sa.String(120)),
        sa.Column("actor_name", sa.String(120)),
        sa.Column("details", JSON),
    )
    op.create_index("ix_events_container", "container_events", ["container_id"])
    op.create_index("ix_events_at", "container_events", ["at"])

    op.create_table(
        "external_orders",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("document_id", sa.Integer, sa.ForeignKey("intake_documents.id", ondelete="SET NULL")),
        sa.Column("order_number", sa.String(32)),
        sa.Column("container_number", sa.String(32)),
        sa.Column("note", sa.Text),
        sa.Column("forwarder", sa.String(80)),
        sa.Column("delivery_address", sa.Text),
        sa.Column("unload_date", sa.Date),
        sa.Column("received_at", TS),
        sa.UniqueConstraint("order_number", "container_number", name="uq_external_order"),
    )
    op.create_table(
        "staff",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(120), nullable=False, unique=True),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
    )
    op.create_table(
        "settings",
        sa.Column("key", sa.String(80), primary_key=True),
        sa.Column("value", JSON),
        sa.Column("updated_at", TS, nullable=False),
        sa.Column("updated_by", sa.String(120)),
    )

    if op.get_bind().dialect.name == "postgresql":
        for sql in REPORTING_VIEWS:
            op.execute(sql)


# Reporting views for Excel / Power BI (read with the visionpark_reporting role). Times are UTC
# (timestamptz); *_local columns are Danish local time. Durations are in hours.
REPORTING_VIEWS = [
    """
    CREATE OR REPLACE VIEW v_containers AS
    SELECT
        c.id, c.order_number, c.container_number, c.status, c.forwarder, c.incoming_notes,
        c.requested_gate, c.gate, c.source, c.unload_date,
        c.dropped_by_forwarder, c.requested_transfer, c.driving_to_gate, c.placed_at_gate,
        c.started_emptying, c.emptying_paused, c.emptying_resumed, c.finished_emptying,
        c.picked_from_gate, c.dropped_for_return,
        c.started_emptying_user, c.finished_emptying_user, c.number_of_people, c.loading_type, c.emptying_method,
        (c.dropped_by_forwarder AT TIME ZONE 'Europe/Copenhagen')::date AS arrived_date_local,
        (c.finished_emptying AT TIME ZONE 'Europe/Copenhagen')::date AS emptied_date_local,
        EXTRACT(EPOCH FROM (c.placed_at_gate - c.dropped_by_forwarder)) / 3600.0 AS hours_waiting_for_gate,
        EXTRACT(EPOCH FROM (c.started_emptying - c.placed_at_gate)) / 3600.0 AS hours_at_gate_before_emptying,
        CASE WHEN c.started_emptying IS NOT NULL AND c.finished_emptying IS NOT NULL THEN
            (EXTRACT(EPOCH FROM (c.finished_emptying - c.started_emptying))
             - COALESCE(EXTRACT(EPOCH FROM (COALESCE(c.emptying_resumed, c.finished_emptying) - c.emptying_paused)), 0)
            ) / 3600.0 END AS emptying_hours,
        EXTRACT(EPOCH FROM (c.emptying_resumed - c.emptying_paused)) / 3600.0 AS pause_hours,
        EXTRACT(EPOCH FROM (c.picked_from_gate - c.finished_emptying)) / 3600.0 AS hours_waiting_for_pickup,
        EXTRACT(EPOCH FROM (c.dropped_for_return - c.dropped_by_forwarder)) / 3600.0 AS turnaround_hours
    FROM containers c
    """,
    """
    CREATE OR REPLACE VIEW v_container_events AS
    SELECT e.id, e.at, (e.at AT TIME ZONE 'Europe/Copenhagen') AS at_local, e.action, e.from_status, e.to_status,
           e.gate, e.actor, e.actor_name, c.id AS container_id, c.order_number, c.container_number
    FROM container_events e LEFT JOIN containers c ON c.id = e.container_id
    """,
    """
    CREATE OR REPLACE VIEW v_gate_daily AS
    SELECT gate, emptied_date_local AS day, count(*) AS containers_emptied,
           round(avg(emptying_hours)::numeric, 2) AS avg_emptying_hours,
           round(sum(emptying_hours * number_of_people)::numeric, 2) AS person_hours
    FROM v_containers
    WHERE finished_emptying IS NOT NULL
    GROUP BY gate, emptied_date_local
    """,
]


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for v in ("v_gate_daily", "v_container_events", "v_containers"):
            op.execute(f"DROP VIEW IF EXISTS {v}")
    for t in ("settings", "staff", "external_orders", "container_events", "gates", "containers", "intake_documents",
              "intake_messages"):
        op.drop_table(t)
