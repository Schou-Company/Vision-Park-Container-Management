"""Intake plumbing with a fake mailbox: live vs shadow, duplicates, customer drops, review queue, idempotency."""
from datetime import date

import pytest

from app.config import get_settings
from app.db import SessionLocal
from app.models import Container, ExternalOrder, IntakeDocument, IntakeMessage
from app.parsers.normalize import ParsedOrder, ParseResult
from app.services import intake

SCHOU = "SCHOU COMPANY A/S, ANDREAS SCHOUS VEJ 62, 6000 KOLDING, DK"


def order(po, cont, addr=SCHOU):
    return ParsedOrder(po, cont, "MARTIN HANSEN", "ANCOTRANS", addr, date(2026, 11, 16))


class FakeGraph:
    def __init__(self, mails):
        self.mails = mails  # id -> (subject, sender, [(name, bytes)])
        self.moved, self.read = [], {}

    def list_messages(self, mailbox, folder, since):
        if folder != "inbox":
            return []
        return [{"id": k, "internetMessageId": f"<{k}@x>", "subject": s, "from": {"emailAddress": {"address": f}},
                 "receivedDateTime": "2026-11-16T06:52:26Z"} for k, (s, f, _) in self.mails.items()]

    def pdf_attachments(self, mailbox, mid):
        return self.mails[mid][2]

    def set_read(self, mailbox, mid, read):
        self.read[mid] = read

    def move(self, mailbox, mid, folder):
        self.moved.append(mid)


@pytest.fixture()
def fake_parse(monkeypatch, db_reset):
    results = {}
    monkeypatch.setattr(intake, "parse_pdf", lambda data, **kw: results[data])
    return results


def run(mode, monkeypatch, graph):
    monkeypatch.setattr(get_settings(), "intake_mode", mode)
    return intake.run_once(SessionLocal, graph)


def test_live_run(fake_parse, monkeypatch):
    fake_parse[b"A"] = ParseResult("template:ancotrans", [order("PODK1000001", "MRSU3281124")], True)
    fake_parse[b"B"] = ParseResult("template:ancotrans", [order("PODK1000002", "MRSU4125255", "HAVEMØBELSHOPPEN, 4320 LEJRE")], True)
    fake_parse[b"C"] = ParseResult("template:ancotrans", [order("PODK1000003", None)], False, ["no container"])
    fake_parse[b"D"] = ParseResult("template:ancotrans", [order("PODK1000001", "MRSU3281124")], True)  # same again
    g = FakeGraph({
        "m1": ("Transportkvittering 2L1", "NoReply@ancotrans.dk", [("a.pdf", b"A"), ("b.pdf", b"B")]),
        "m2": ("Transportkvittering 2L2", "mail_agent@picit.dk", [("c.pdf", b"C")]),
        "m3": ("Transportkvittering 2L3", "noreply@ancotrans.dk", [("d.pdf", b"D")]),
        "m4": ("Something else", "NoReply@ancotrans.dk", [("x.pdf", b"X")]),  # wrong subject -> ignored
        "m5": ("Transportkvittering", "spam@example.com", [("x.pdf", b"X")]),  # wrong sender -> ignored
        "m6": ("Transportkvittering 2L6", "NoReply@ancotrans.dk", []),  # no PDF -> error, left unread
    })
    res = run("live", monkeypatch, g)
    assert (res.messages, res.created, res.duplicates, res.external, res.needs_review) == (4, 1, 1, 1, 1)
    assert len(res.errors) == 1 and "no PDF" in res.errors[0]
    assert sorted(g.moved) == ["m1", "m2", "m3"] and g.read["m6"] is False

    with SessionLocal() as db:
        (c,) = db.query(Container).all()
        assert (c.order_number, c.status, c.source, c.incoming_notes) == ("PODK1000001", "Ready", "email", "MARTIN HANSEN")
        assert c.unload_date == date(2026, 11, 16) and c.dropped_by_forwarder.isoformat().startswith("2026-11-16T06:52:26")
        assert db.query(ExternalOrder).count() == 1
        statuses = sorted(d.status for d in db.query(IntakeDocument))
        assert statuses == ["created", "duplicate", "needs_review", "non_schou"]

    # second run: everything already handled (idempotent on internetMessageId)
    res2 = run("live", monkeypatch, g)
    assert res2.messages == 0


def test_shadow_changes_nothing(fake_parse, monkeypatch):
    fake_parse[b"A"] = ParseResult("template:ancotrans", [order("PODK1000001", "MRSU3281124")], True)
    g = FakeGraph({"m1": ("Transportkvittering 2L1", "NoReply@ancotrans.dk", [("a.pdf", b"A")])})
    run("shadow", monkeypatch, g)
    assert g.moved == [] and g.read == {}
    with SessionLocal() as db:
        assert db.query(Container).count() == 0
        (d,) = db.query(IntakeDocument).all()
        assert d.status == "shadow" and d.extracted["outcome"] == ["created"]
        assert db.query(IntakeMessage).one().mode == "shadow"


def test_review_resolve_creates_container(fake_parse, monkeypatch, seeded):
    from fastapi.testclient import TestClient
    from app.main import app

    fake_parse[b"C"] = ParseResult("template:ancotrans", [order("PODK1000003", None)], False, ["no container"])
    run("live", monkeypatch, FakeGraph({"m2": ("Transportkvittering 2", "mail_agent@picit.dk", [("c.pdf", b"C")])}))
    with TestClient(app) as client:
        (doc,) = client.get("/api/intake/documents?status=needs_review").json()
        assert client.get(f"/api/intake/documents/{doc['id']}/pdf").status_code == 200
        bad = client.post(f"/api/intake/documents/{doc['id']}/resolve",
                          json={"orders": [{"order_number": "PODK1000003", "container_number": "nope"}]})
        assert bad.status_code == 400
        r = client.post(f"/api/intake/documents/{doc['id']}/resolve",
                        json={"orders": [{"order_number": "podk1000003", "container_number": "MRSU 3281124", "note": "x"}]})
        assert r.status_code == 200 and r.json()["status"] == "created"
        assert any(c["Title"] == "PODK1000003" for c in client.get("/api/state").json()["containers"])
