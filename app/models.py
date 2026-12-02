"""Tables. Any change here needs a matching Alembic migration in migrations/versions/."""
from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base
from .domain import utcnow

JSONType = JSON().with_variant(JSONB(), "postgresql")
TS = DateTime(timezone=True)


class Container(Base):
    __tablename__ = "containers"
    __table_args__ = (
        UniqueConstraint("order_number", "container_number", name="uq_container_order"),
        Index("ix_containers_status", "status"),
        Index("ix_containers_container_number", "container_number"),
        Index("ix_containers_dropped", "dropped_by_forwarder"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_number: Mapped[str] = mapped_column(String(32))  # "Title" in SharePoint (PODK...)
    container_number: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(40))
    status_id: Mapped[str] = mapped_column(String(4))
    forwarder: Mapped[str | None] = mapped_column(String(80))
    incoming_notes: Mapped[str | None] = mapped_column(Text)
    requested_gate: Mapped[str | None] = mapped_column(String(20))
    gate: Mapped[str | None] = mapped_column(String(20))

    dropped_by_forwarder: Mapped[datetime | None] = mapped_column(TS)
    requested_transfer: Mapped[datetime | None] = mapped_column(TS)
    driving_to_gate: Mapped[datetime | None] = mapped_column(TS)
    placed_at_gate: Mapped[datetime | None] = mapped_column(TS)
    started_emptying: Mapped[datetime | None] = mapped_column(TS)
    emptying_paused: Mapped[datetime | None] = mapped_column(TS)
    emptying_resumed: Mapped[datetime | None] = mapped_column(TS)
    finished_emptying: Mapped[datetime | None] = mapped_column(TS)
    picked_from_gate: Mapped[datetime | None] = mapped_column(TS)
    dropped_for_return: Mapped[datetime | None] = mapped_column(TS)

    started_emptying_user: Mapped[str | None] = mapped_column(String(120))
    finished_emptying_user: Mapped[str | None] = mapped_column(String(120))
    number_of_people: Mapped[int | None] = mapped_column(Integer)
    loading_type: Mapped[str | None] = mapped_column(String(40))
    emptying_method: Mapped[str | None] = mapped_column(String(40))
    unload_date: Mapped[date | None] = mapped_column(Date)  # date printed on the forwarder's receipt

    source: Mapped[str] = mapped_column(String(20), default="manual")  # email | manual | legacy_import
    legacy_ref: Mapped[str | None] = mapped_column(String(200))  # SharePoint item id / original_email_id
    intake_document_id: Mapped[int | None] = mapped_column(ForeignKey("intake_documents.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(TS, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(TS, default=utcnow, onupdate=utcnow)


class Gate(Base):
    __tablename__ = "gates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(20), unique=True)
    area: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(40), default="empty")
    container: Mapped[str | None] = mapped_column(String(32))  # container number at / heading to the gate
    timestamp: Mapped[datetime | None] = mapped_column(TS)
    comment: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class ContainerEvent(Base):
    """Append-only history of every change: who did what, when, from which device."""

    __tablename__ = "container_events"
    __table_args__ = (Index("ix_events_container", "container_id"), Index("ix_events_at", "at"))

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    container_id: Mapped[int | None] = mapped_column(ForeignKey("containers.id", ondelete="CASCADE"))
    gate: Mapped[str | None] = mapped_column(String(20))
    action: Mapped[str] = mapped_column(String(40))
    from_status: Mapped[str | None] = mapped_column(String(40))
    to_status: Mapped[str | None] = mapped_column(String(40))
    at: Mapped[datetime] = mapped_column(TS, default=utcnow)
    actor: Mapped[str | None] = mapped_column(String(120))  # Keycloak username (person or device account)
    actor_name: Mapped[str | None] = mapped_column(String(120))  # staff member picked on a shared device
    details: Mapped[dict | None] = mapped_column(JSONType)


class IntakeMessage(Base):
    __tablename__ = "intake_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    graph_message_id: Mapped[str] = mapped_column(String(300))
    internet_message_id: Mapped[str | None] = mapped_column(String(300), unique=True)
    sender: Mapped[str | None] = mapped_column(String(200))
    subject: Mapped[str | None] = mapped_column(String(500))
    received_at: Mapped[datetime | None] = mapped_column(TS)
    mode: Mapped[str] = mapped_column(String(10))  # shadow | live
    status: Mapped[str] = mapped_column(String(20))  # processed | error | ignored
    error: Mapped[str | None] = mapped_column(Text)
    processed_at: Mapped[datetime] = mapped_column(TS, default=utcnow)

    documents: Mapped[list["IntakeDocument"]] = relationship(back_populates="message")


class IntakeDocument(Base):
    __tablename__ = "intake_documents"
    __table_args__ = (Index("ix_intake_documents_status", "status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    message_id: Mapped[int | None] = mapped_column(ForeignKey("intake_messages.id", ondelete="SET NULL"))
    file_name: Mapped[str] = mapped_column(String(300))
    stored_path: Mapped[str | None] = mapped_column(String(500))  # relative to DATA_DIR
    sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    parser: Mapped[str | None] = mapped_column(String(40))  # template:ancotrans | template:fredericia | llm | manual | legacy
    # created | duplicate | non_schou | needs_review | dismissed | shadow | error
    status: Mapped[str] = mapped_column(String(20))
    extracted: Mapped[list | dict | None] = mapped_column(JSONType)
    error: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[datetime | None] = mapped_column(TS)
    created_at: Mapped[datetime] = mapped_column(TS, default=utcnow)
    reviewed_by: Mapped[str | None] = mapped_column(String(120))
    reviewed_at: Mapped[datetime | None] = mapped_column(TS)

    message: Mapped[IntakeMessage | None] = relationship(back_populates="documents")


class ExternalOrder(Base):
    """Orders on forwarder receipts that were delivered somewhere other than Schou (customer drops)."""

    __tablename__ = "external_orders"
    __table_args__ = (UniqueConstraint("order_number", "container_number", name="uq_external_order"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_id: Mapped[int | None] = mapped_column(ForeignKey("intake_documents.id", ondelete="SET NULL"))
    order_number: Mapped[str | None] = mapped_column(String(32))
    container_number: Mapped[str | None] = mapped_column(String(32))
    note: Mapped[str | None] = mapped_column(Text)
    forwarder: Mapped[str | None] = mapped_column(String(80))
    delivery_address: Mapped[str | None] = mapped_column(Text)
    unload_date: Mapped[date | None] = mapped_column(Date)
    received_at: Mapped[datetime | None] = mapped_column(TS)


class Staff(Base):
    """Names shown in the "who is working" picker on shared tablets."""

    __tablename__ = "staff"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Setting(Base):
    """UI/business settings editable by admins (forwarders, recipients, kiosk layout, ...)."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[dict | list | str | int | None] = mapped_column(JSONType)
    updated_at: Mapped[datetime] = mapped_column(TS, default=utcnow, onupdate=utcnow)
    updated_by: Mapped[str | None] = mapped_column(String(120))
