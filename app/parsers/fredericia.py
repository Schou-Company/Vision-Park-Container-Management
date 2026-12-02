"""Fredericia Shipping "Fragtbrev" (freight letter).

    Fragtbrev FB285527-001
    Laste/Losseadresse: Schou - Martin Hansen Container udlev.: RT
    Andreas Schous Vej 62 Europavej 28
    6000 Kolding 7000 Fredericia
    Leveringsrefference: PODK1061671
    Bestilt mødetid: 30-12-25 Udleveringsnr.: 425135
    ...
    Containernr. Type Varebeskrivelse Antal Vægt
    MRSU 350380-7 4096DC 1
    Note: Martin Hansen
"""
import re

from .normalize import ParsedOrder, ParseResult, clean, dmy, find_containers, find_orders, iso6346_ok, upper


def matches(text: str) -> bool:
    t = text.upper()
    return "FRAGTBREV" in t and "LEVERINGSREF" in t


def parse(text: str, frags=None) -> ParseResult:  # noqa: ARG001 - plain text is enough for this layout
    lines = [clean(l) for l in text.splitlines() if clean(l)]
    problems: list[str] = []
    orders = find_orders(text)
    containers = find_containers(text)

    # Left column of the two-column address block: "Laste/Losseadresse: <name> Container udlev.: ..."
    address = None
    for i, l in enumerate(lines):
        if m := re.match(r"^Laste/Losseadresse:\s*(.*?)(?:Container udlev.*)?$", l, re.I):
            parts = [m.group(1)]
            # next two lines hold "<street> <depot street>" and "<zip city> <depot zip city>"; keep the left halves
            for nxt in lines[i + 1:i + 3]:
                halves = re.split(r"\s(?=[A-ZÆØÅ][a-zæøå]+vej\b|\d{4}\s)", nxt)
                parts.append(halves[0] if halves else nxt)
            address = upper(", ".join(p for p in parts if p))
            break
    if not address:
        problems.append("delivery address not found")

    note = next((m.group(1) for l in lines if (m := re.match(r"^Note:\s*(.+)$", l, re.I))), None)
    unload = None
    for l in lines:
        if m := re.search(r"Bestilt m.detid:\s*(\d{2}-\d{2}-\d{2,4})", l, re.I):
            unload = dmy(m.group(1))
            break
    if not orders:
        problems.append("no PODK order number")
    if len(containers) != 1:
        problems.append(f"expected 1 container number, found {len(containers)}: {', '.join(containers)}")
    container = containers[0] if len(containers) == 1 else None

    result = []
    for o in orders or [None]:
        po = ParsedOrder(order_number=o, container_number=container, note=upper(note), forwarder="FREDERICIA SHIPPING",
                         delivery_address=address, unload_date=unload)
        if container and not iso6346_ok(container):
            po.warnings.append(f"container {container} fails the ISO 6346 check digit")
        result.append(po)
    complete = not problems and all(o.valid for o in result)
    return ParseResult("template:fredericia", result, complete, problems)
