"""Parser tests on anonymised copies of real layouts.

For a check against the real archive run:  python -m scripts.validate_parsers --pdfs ... --csv ...
"""
from datetime import date

from app.parsers import parse_text
from app.parsers.normalize import iso6346_ok, norm_forwarder

HEAD = [(36, 626, "Schou Company A/S"), (36, 613, "Andreas Schous Vej 63"), (36, 599, "DK 6000 Kolding"),
        (36, 586, "Denmark"), (36, 573, "Att.: Maersk Schou"), (234, 537, "KVITTERINGSBILAG"),
        (36, 520, "Fakturareference:"), (247, 520, " Vores reference:"), (417, 520, " Losse dato:")]
LABELS = [(36, 431, "Losse dato:"), (220, 431, " Containernr.:"), (348, 431, " Seglnr.:"),
          (36, 389, "Leveret til:"), (218, 389, " Leveringsref.:"), (348, 389, "Kvittering:")]


def receipt(ref, container_field, delivery, leveringsref=None, date_s="16-11-26"):
    frags = HEAD + LABELS + [(36, 508, ref), (247, 508, " 2L261100001"), (417, 508, f" {date_s}"),
                             (36, 418, date_s), (220, 418, f" {container_field}"), (348, 418, " ML-CN0000001")]
    for i, line in enumerate(delivery):
        frags.append((36, 372 - 17 * i, line))
    if leveringsref:
        frags.append((218, 372, f" {leveringsref}"))
    # signature row below the delivery block - must not leak into address or note
    frags += [(148, 286, "Underskrivers navn:"), (218, 286, " Kolding ")]
    text = " ".join(t for _, _, t in frags)  # column-merged text, like newer pypdf
    return text, frags


SCHOU = ["Schou Company A/S", "Andreas Schous Vej 62", "6000 Kolding", "DK"]


def test_ancotrans_schou_with_leveringsref():
    text, frags = receipt("PODK1107634+MRSU3281124", "MRSU 3281124", SCHOU, "Martin Bjerregaard")
    r = parse_text(text, use_llm=False, frags=frags)
    assert r.complete and r.parser == "template:ancotrans"
    (o,) = r.orders
    assert (o.order_number, o.container_number) == ("PODK1107634", "MRSU3281124")
    assert o.note == "MARTIN BJERREGAARD"
    assert o.delivery_address == "SCHOU COMPANY A/S, ANDREAS SCHOUS VEJ 62, 6000 KOLDING, DK"
    assert o.is_schou and o.forwarder == "ANCOTRANS"
    assert o.unload_date == date(2026, 11, 16)  # DD-MM-YY, not swapped


def test_ancotrans_customer_delivery_has_no_note():
    text, frags = receipt("PODK1106647+MRSU4125255", "MRSU 4125255",
                          ["Havemøbelshoppen", "Alfarvejen 61", "4320 Lejre", "DK"])
    (o,) = parse_text(text, use_llm=False, frags=frags).orders
    assert not o.is_schou and o.note is None  # "Att.: Maersk Schou" is on every receipt - not a note
    assert o.delivery_address == "HAVEMØBELSHOPPEN, ALFARVEJEN 61, 4320 LEJRE, DK"


def test_ancotrans_reversed_reference_and_po_as_leveringsref():
    text, frags = receipt("FFAU5382573/PODK1077865", "FFAU 5382573", SCHOU, "PODK1077865")
    r = parse_text(text, use_llm=False, frags=frags)
    (o,) = r.orders
    assert r.complete and o.order_number == "PODK1077865" and o.container_number == "FFAU5382573"
    assert o.note is None  # a PO number in Leveringsref is not a person


def test_conflicting_containers_go_to_review():
    text, frags = receipt("PODK1062612+MRSU5862160", "MRSU 6822120", SCHOU, "Martin Hansen")
    r = parse_text(text, use_llm=False, frags=frags)
    (o,) = r.orders
    assert not r.complete  # a person decides
    assert o.container_number == "MRSU6822120"  # review form is pre-filled with the field value
    assert any("MRSU5862160" in p for p in r.problems)


def test_text_only_fallback_old_pypdf_layout():
    text = "\n".join(["Att.: Maersk Schou", "KVITTERINGSBILAG", "Fakturareference:", "Vores reference:", "Losse dato:",
                      "PODK1107634+MRSU3281124", "2L261106756", "16-11-26", "Losse dato:", "Containernr.:", "Seglnr.:",
                      "16-11-26", "MRSU 3281124", "Leveret til:", "Leveringsref.:", *SCHOU[:1], "Martin Bjerregaard",
                      *SCHOU[1:], "Kvittering:"])
    r = parse_text(text, use_llm=False)
    (o,) = r.orders
    assert r.complete and o.note == "MARTIN BJERREGAARD" and o.is_schou


def test_fredericia_freight_letter():
    text = """Fragtbrev FB285527-001
Bookingnr. C_1225_285527-001
Laste/Losseadresse: Schou - Martin Hansen Container udlev.: RT
Andreas Schous Vej 62 Europavej 28
6000 Kolding 7000 Fredericia
Leveringsrefference: PODK1061671
Bestilt mødetid: 30-12-25 Udleveringsnr.: 425135
Containernr. Type Varebeskrivelse Antal Vægt
MRSU 350380-7 4096DC 1
Note: Martin Hansen"""
    r = parse_text(text, use_llm=False)
    (o,) = r.orders
    assert r.complete and r.parser == "template:fredericia"
    assert (o.order_number, o.container_number, o.note) == ("PODK1061671", "MRSU3503807", "MARTIN HANSEN")
    assert o.is_schou and o.forwarder == "FREDERICIA SHIPPING" and o.unload_date == date(2025, 12, 30)


def test_unknown_layout_needs_review():
    r = parse_text("Some invoice PODK1234567", use_llm=False)
    assert not r.complete and r.orders == []


def test_helpers():
    assert iso6346_ok("MRSU3503807") and not iso6346_ok("MRSU3503808")
    assert norm_forwarder("ANDERS NIELSEN & CO / ANCOTRANS") == "ANCOTRANS"
    assert norm_forwarder("FREDERICIA SHIPPING A/S") == "FREDERICIA SHIPPING"
    assert norm_forwarder("dsv") == "DSV"
