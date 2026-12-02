"""The whole container life cycle through the HTTP API (port of the old web app's selftest.js)."""
from datetime import timedelta

from app.db import SessionLocal
from app.domain import G, S, SID, emptying_hours, expected_gate_state, utcnow
from app.models import Container, ContainerEvent
from app.services import mailer


class World:
    def __init__(self, client):
        self.http = client
        self.reload()

    def reload(self):
        r = self.http.get("/api/state")
        assert r.status_code == 200, r.text
        self.state = r.json()

    def c(self, num):
        return next((x for x in self.state["containers"] if x["container_number"] == num), None)

    def g(self, title):
        return next(x for x in self.state["gates"] if x["Title"] == title)

    def act(self, num, action, body=None, expect=200, headers=None):
        cid = self.c(num)["id"]
        r = self.http.post(f"/api/containers/{cid}/{action}", json=body, headers=headers or {})
        assert r.status_code == expect, f"{action}: {r.status_code} {r.text}"
        self.reload()
        return r.json()


def test_state_loads(client):
    w = World(client)
    assert len(w.state["containers"]) == 12  # returned one hidden
    assert len(w.state["gates"]) == 26
    assert [g["Title"] for g in w.state["gates"][:2]] == ["3", "4"]  # numeric sort


def test_full_life_cycle(client):
    w = World(client)
    num = "MSKU1234565"

    w.act(num, "drive-to-gate", {"gate": "23"})
    assert w.c(num)["status"] == S.DRIVING_TO and w.c(num)["status_id"] == "4"
    assert w.g("23")["gate_status"] == G.DRIVING_TO and w.g("23")["container"] == num
    w.act(num, "drive-to-gate", {"gate": "23"}, expect=409)  # twice -> conflict

    # change gate on the way: placed at 27, 23 released
    w.act(num, "placed-at-gate", {"gate": "27"})
    assert w.c(num)["status"] == S.PLACED and w.c(num)["gate"] == "27"
    assert w.g("27")["gate_status"] == G.OCCUPIED and w.g("27")["container"] == num
    assert w.g("23")["gate_status"] == G.EMPTY and w.g("23")["container"] == ""
    assert mailer.sent_log[-1].subject == f"Container placed at gate - {num} - Gate 27"

    w.act(num, "start-emptying", headers={"X-Staff-Name": "Martin%20Hansen"})
    assert w.c(num)["status"] == S.BEING_EMPTIED and w.c(num)["started_emptying_user"] == "Martin Hansen"
    assert w.g("27")["gate_status"] == G.BEING_EMPTIED

    w.act(num, "pause-emptying")
    assert w.c(num)["status"] == S.PAUSED and w.c(num)["status_id"] == "6"
    w.act(num, "resume-emptying")
    assert w.c(num)["status"] == S.BEING_EMPTIED and w.c(num)["emptying_resumed"]
    w.act(num, "pause-emptying", expect=409)  # only one pause

    before = len(mailer.sent_log)
    w.act(num, "finish-emptying", {"people": 3, "loadingType": "Pallets", "method": "Clamp Truck"})
    f = w.c(num)
    assert f["status"] == S.EMPTIED and f["number_of_people"] == 3
    assert f["loading_type"] == "Pallets" and f["emptying_method"] == "Clamp Truck"
    assert w.g("27")["gate_status"] == G.READY_PICKUP
    m = mailer.sent_log[before]
    assert m.subject.startswith(f"Container empty - {num} // {f['Title']} - Gate 27 - ")
    assert "schou@lns.maersk.com" in m.to and "shipping@schou.com" in m.bcc and num in m.html
    assert len(mailer.sent_log) == before + 1  # no long-emptying mail for a short job

    w.act(num, "picked-from-gate")
    assert w.c(num)["status"] == S.DRIVING_FROM
    assert w.g("27")["gate_status"] == G.EMPTY and w.g("27")["container"] == ""
    w.act(num, "dropped-for-return")
    assert w.c(num) is None  # leaves the active list

    with SessionLocal() as db:
        actions = [e.action for e in db.query(ContainerEvent).order_by(ContainerEvent.id)]
    assert actions == ["driveToGate", "placedAtGate", "startEmptying", "pauseEmptying", "resumeEmptying",
                       "finishEmptying", "pickedFromGate", "droppedForReturn"]


def test_long_emptying_sends_two_mails(client):
    w = World(client)
    before = len(mailer.sent_log)
    w.act("TCNU6677889", "finish-emptying", {"people": 2, "loadingType": "Loose", "method": "Hand"})
    subjects = [m.subject for m in list(mailer.sent_log)[before:]]
    assert len(subjects) == 2 and subjects[-1].startswith("Long emptying time - TCNU6677889")


def test_finish_validates_choices(client):
    w = World(client)
    w.act("TCNU6677889", "finish-emptying", {"people": 2, "loadingType": "Nope", "method": "Hand"}, expect=400)
    w.act("TCNU6677889", "finish-emptying", {"people": 0, "loadingType": "Loose", "method": "Hand"}, expect=400)


def test_transfer_releases_old_gate(client):
    w = World(client)
    t = "CAIU5544332"  # at 32, transfer requested to 35
    w.act(t, "drive-to-gate", {"gate": "35"})
    assert w.g("32")["gate_status"] == G.EMPTY
    assert w.g("35")["gate_status"] == G.DRIVING_TO and w.g("35")["container"] == t


def test_blocked_gate_refused(client):
    w = World(client)
    w.act("CMAU4455667", "drive-to-gate", {"gate": "39"}, expect=409)
    w.act("CMAU4455667", "drive-to-gate", {"gate": "999"}, expect=400)


def test_management(client):
    w = World(client)
    w.act("OOLU5566778", "request-transfer", {"gate": "18"})
    c = w.c("OOLU5566778")
    assert c["status"] == S.REQUESTED_TRANSFER and c["requested_gate"] == "18" and c["status_id"] == "1"
    w.act("CMAU4455667", "requested-gate", {"gate": "30"})
    assert w.c("CMAU4455667")["requested_gate"] == "30"
    w.act("SEGU3344556", "requested-gate", {"gate": "30"}, expect=409)  # not Ready

    r = client.post("/api/containers", json={"number": "abcu 7777777", "po": "PODK999", "date": "2026-11-20",
                                             "notes": "Martin Hansen", "forwarder": "DSV"})
    assert r.status_code == 200, r.text
    w.reload()
    added = w.c("ABCU7777777")
    assert added["status"] == S.READY and added["status_id"] == SID[S.READY]
    assert added["dropped_by_forwarder"].startswith("2026-11-2")  # chosen date (+ current local time)
    r = client.post("/api/containers", json={"number": "ABCU7777777", "po": "PODK999", "date": "2026-11-20"})
    assert r.status_code == 409  # duplicate


def test_gates_block_unblock_fix(client):
    w = World(client)
    gid = lambda t: w.g(t)["id"]  # noqa: E731
    assert client.post(f"/api/gates/{gid('40')}/block", json={"reason": "test"}).status_code == 200
    w.reload()
    assert w.g("40")["gate_status"] == G.BLOCKED and w.g("40")["comment"] == "Block reason: test"
    client.post(f"/api/gates/{gid('40')}/unblock")
    w.reload()
    assert w.g("40")["gate_status"] == G.EMPTY and w.g("40")["comment"] == ""
    client.post(f"/api/gates/{gid('17')}/block", json={"reason": "x"})
    client.post(f"/api/gates/{gid('17')}/unblock")
    w.reload()
    assert w.g("17")["gate_status"] == G.OCCUPIED and w.g("17")["container"] == "OOLU5566778"


def test_every_gate_consistent_after_actions(client):
    w = World(client)
    w.act("MSKU1234565", "drive-to-gate", {"gate": "23"})
    w.act("MSKU1234565", "placed-at-gate", {"gate": "27"})
    w.act("BMOU8899001", "picked-from-gate")
    with SessionLocal() as db:
        active = db.query(Container).filter(Container.status != S.RETURNED).all()
    bad = [g for g in w.state["gates"] if g["gate_status"] != G.BLOCKED
           and expected_gate_state(g["Title"], active)[0] != g["gate_status"]]
    assert not bad, bad


def test_emptying_hours_excludes_pause():
    t0 = utcnow()
    h = emptying_hours(t0, t0 + timedelta(hours=1), t0 + timedelta(hours=3), t0 + timedelta(hours=4))
    assert h == 2


def test_config_and_export(client):
    cfg = client.get("/api/config").json()
    assert "Pallets" in cfg["loadingTypes"] and cfg["emailMode"] == "off"
    r = client.get("/api/export/containers.csv")
    assert r.status_code == 200 and "container_number" in r.text.splitlines()[0]
    assert client.get("/healthz").json() == {"ok": True}


def test_edit_container_logged(client):
    w = World(client)
    c = w.c("BMOU8899001")
    r = client.patch(f"/api/containers/{c['id']}", json={"incoming_notes": "Martin Hansen", "number_of_people": 4,
                                                          "finished_emptying": "2026-11-20T14:30:00Z", "Title": "podk 1234567"})
    assert r.status_code == 200, r.text
    w.reload()
    c = w.c("BMOU8899001")
    assert c["incoming_notes"] == "Martin Hansen" and c["number_of_people"] == 4
    assert c["finished_emptying"] == "2026-11-20T14:30:00Z" and c["Title"] == "PODK1234567"
    assert client.patch(f"/api/containers/{c['id']}", json={"status": "Ready"}).status_code == 400  # use actions
    assert client.patch(f"/api/containers/{c['id']}", json={"started_emptying": "yesterday"}).status_code == 400
    ev = client.get(f"/api/containers/{c['id']}/events").json()[-1]
    assert ev["action"] == "edit" and ev["details"]["changes"]["number_of_people"] == [3, 4]


def test_search_history_includes_returned(client):
    r = client.get("/api/containers", params={"q": "temu"})
    assert [c["container_number"] for c in r.json()] == ["TEMU0000001"]
