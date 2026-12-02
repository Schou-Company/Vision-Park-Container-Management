"""Sample data (same scenario as the old web app's ?demo mode). Used by tests and `scripts/seed_demo.py`."""
from datetime import timedelta

from sqlalchemy.orm import Session

from . import settings_store
from .domain import SID, G, S, utcnow
from .models import Container, Gate, Staff


def seed(db: Session) -> None:
    now = utcnow()
    ago = lambda minutes: now - timedelta(minutes=minutes)  # noqa: E731
    areas = ["North", "North", "South", "East"]
    gates: dict[str, Gate] = {}
    for i, col in enumerate(settings_store.DEFAULTS["kioskColumns"]):
        for t in col:
            gates[t] = Gate(title=t, area=areas[i] if i < len(areas) else "Other", status=G.EMPTY, container="",
                            timestamp=ago(900), comment="")
    db.add_all(gates.values())

    def gate(t, status, container, minutes):
        g = gates[t]
        g.status, g.container, g.timestamp = status, container, ago(minutes)

    po = iter(range(1104200, 1104300))

    def add(**f):
        status = f["status"]
        db.add(Container(order_number=f"PODK{next(po)}", forwarder=f.pop("forwarder", "ANCOTRANS"),
                         incoming_notes=f.pop("incoming_notes", ""), source="manual", legacy_ref="demo",
                         status_id=SID[status], **f))

    add(container_number="MSKU1234565", status=S.READY, dropped_by_forwarder=ago(300), requested_gate="23")
    add(container_number="TGHU7654321", status=S.READY, dropped_by_forwarder=ago(180), requested_gate="17",
        incoming_notes="Martin Hansen")
    add(container_number="CMAU4455667", status=S.READY, dropped_by_forwarder=ago(45), forwarder="DSV")
    add(container_number="HLXU9988776", status=S.READY, dropped_by_forwarder=ago(20), forwarder="DHL")
    add(container_number="MRKU1122334", status=S.DRIVING_TO, gate="24", dropped_by_forwarder=ago(400),
        driving_to_gate=ago(4))
    gate("24", G.DRIVING_TO, "MRKU1122334", 4)
    add(container_number="OOLU5566778", status=S.PLACED, gate="17", dropped_by_forwarder=ago(600), placed_at_gate=ago(60))
    gate("17", G.OCCUPIED, "OOLU5566778", 60)
    add(container_number="SEGU3344556", status=S.BEING_EMPTIED, gate="3", dropped_by_forwarder=ago(700),
        placed_at_gate=ago(200), started_emptying=ago(95), started_emptying_user="demo@schou.com")
    gate("3", G.BEING_EMPTIED, "SEGU3344556", 95)
    add(container_number="TCNU6677889", status=S.BEING_EMPTIED, gate="31", dropped_by_forwarder=ago(800),
        placed_at_gate=ago(400), started_emptying=ago(320), incoming_notes="Dhalhe Aadan")
    gate("31", G.BEING_EMPTIED, "TCNU6677889", 320)
    add(container_number="FSCU2233445", status=S.PAUSED, gate="25", dropped_by_forwarder=ago(2000),
        placed_at_gate=ago(1500), started_emptying=ago(1440), emptying_paused=ago(1300))
    gate("25", G.BEING_EMPTIED, "FSCU2233445", 1440)
    add(container_number="BMOU8899001", status=S.EMPTIED, gate="26", dropped_by_forwarder=ago(900),
        placed_at_gate=ago(300), started_emptying=ago(200), finished_emptying=ago(30), number_of_people=3,
        loading_type="Loose", emptying_method="Hand")
    gate("26", G.READY_PICKUP, "BMOU8899001", 30)
    add(container_number="CAIU5544332", status=S.REQUESTED_TRANSFER, gate="32", requested_gate="35",
        dropped_by_forwarder=ago(500), placed_at_gate=ago(120), requested_transfer=ago(10))
    gate("32", G.OCCUPIED, "CAIU5544332", 120)
    add(container_number="GESU1029384", status=S.DRIVING_FROM, gate="28", dropped_by_forwarder=ago(1000),
        finished_emptying=ago(90), picked_from_gate=ago(6))
    add(container_number="TEMU0000001", status=S.RETURNED, gate="29", dropped_by_forwarder=ago(3000),
        dropped_for_return=ago(500))
    gates["39"].status, gates["39"].comment = G.BLOCKED, "Block reason: door broken"
    db.add_all([Staff(name=n) for n in ("Martin Hansen", "Martin Bjerregaard", "Dhalhe Aadan")])
    db.commit()
