"""Ancotrans "KVITTERINGSBILAG" / Transportkvittering (sent via mail_agent@picit.dk / NoReply@ancotrans.dk).

pypdf text comes out label-block then value-block, e.g.:

    Att.: Maersk Schou
    KVITTERINGSBILAG
    Fakturareference: / Vores reference: / Losse dato:
    PODK1107634+MRSU3281124        <- reference: "PODK+container" or "container/PODK"
    2L261106756
    16-11-26                       <- unload date, DD-MM-YY
    ...
    Containernr.: / Seglnr.:
    16-11-26
    MRSU 3281124
    Leveret til:
    Leveringsref.:
    Schou Company A/S              <- company
    Martin Bjerregaard             <- optional: Leveringsref. value(s)
    Andreas Schous Vej 62          <- street
    6000 Kolding                   <- postcode + city
    DK
    Kvittering:
"""
import re

from .normalize import (ParsedOrder, ParseResult, clean, dmy, find_containers, find_orders, iso6346_ok, upper,
                        valid_order)

POSTAL = re.compile(r"^(?:[A-Z]{1,2}-?)?\d{4,5}\s+\S")


# Danish and English versions of the same layout.
TITLES = ("KVITTERINGSBILAG", "TRANSPORT RECEIPT")
L_DELIVERED = ("leveret til", "delivered to")
L_REF = ("leveringsref", "unload ref")
L_RECEIPT = ("kvittering", "receipt")
L_UNLOAD = ("losse dato", "unload date")
L_CONTAINER = ("containernr", "container no")
L_SIGNER = ("underskrivers navn", "signers name", "signer")


def matches(text: str) -> bool:
    t = text.upper()
    return any(x in t for x in TITLES)


def _starts(t: str, labels: tuple[str, ...]) -> bool:
    t = clean(t).lower()
    return any(t.startswith(l) for l in labels)


Frag = tuple[float, float, str]  # (x, y, text) - y grows upwards (PDF coordinates)


def _columns(frags: list[Frag]) -> tuple[list[str], list[str]] | None:
    """Use positions: values under "Leveret til:" (address) and under "Leveringsref.:" (reference),
    down to the next big gap. Returns None if the labels aren't found."""
    def find(labels):
        return next(((x, y) for x, y, t in frags if _starts(t, labels)), None)

    lev, ref = find(L_DELIVERED), find(L_REF)
    if not lev or not ref:
        return None
    kv = next((x for x, y, t in frags if _starts(t, L_RECEIPT) and abs(y - lev[1]) < 3), 10_000)
    # The block ends above the signature row ("Underskrivers navn: <name>"), which shares the same columns.
    sig = max((y for x, y, t in frags if _starts(t, L_SIGNER) and y < lev[1]), default=lev[1] - 120)
    below = sorted(((x, y, clean(t)) for x, y, t in frags if sig + 3 < y < lev[1] - 3 and clean(t)),
                   key=lambda f: (-f[1], f[0]))
    addr = [t for x, y, t in below if lev[0] - 5 <= x < ref[0] - 5]
    refs = [t for x, y, t in below if ref[0] - 5 <= x < kv - 5]
    return addr, refs


def _container_field(frags: list[Frag]) -> list[str]:
    """Container number(s) printed under the "Containernr." label - the container actually delivered.
    (The reference line may quote a different container from the booking.)"""
    lab = next(((x, y) for x, y, t in frags if _starts(t, L_CONTAINER)), None)
    if not lab:
        return []
    below = [t for x, y, t in frags if abs(x - lab[0]) < 8 and lab[1] - 40 < y < lab[1] - 3]
    return find_containers(" | ".join(below))


def _delivery_block(lines: list[str]) -> list[str]:
    try:
        start = next(i for i, l in enumerate(lines) if _starts(l, L_REF))
    except StopIteration:
        return []
    out = []
    for l in lines[start + 1:]:
        if _starts(l, L_RECEIPT) or _starts(l, L_SIGNER):
            break
        out.append(l)
    return out


def parse(text: str, frags: list[Frag] | None = None) -> ParseResult:
    if frags:  # one fragment per line, in reading order - robust against column merging
        text = "\n".join(t for x, y, t in sorted(frags, key=lambda f: (-round(f[1]), f[0])))
    lines = [clean(l) for l in text.splitlines() if clean(l)]
    problems: list[str] = []

    orders = find_orders(text)
    containers = find_containers(text)

    # Unload date: first DD-MM-YY after the first "Losse dato" label.
    unload = None
    idx = next((i for i, l in enumerate(lines) if _starts(l, L_UNLOAD)), None)
    if idx is not None:
        for l in lines[idx:]:
            for word in l.split():
                if d := dmy(word):
                    unload = d
                    break
            if unload:
                break

    cols = _columns(frags) if frags else None
    if cols:
        addr, ref_lines = cols
    else:  # text only: company, [reference lines], street, postcode+city, country
        block = _delivery_block(lines)
        p = next((i for i, l in enumerate(block) if POSTAL.match(l)), None)
        if block and p is not None and p >= 2:
            addr, ref_lines = [block[0], *block[p - 1:]], block[1:p - 1]
        else:
            addr, ref_lines = block, []
    if not any(POSTAL.match(a) for a in addr):
        problems.append("delivery address not found")
    address = upper(", ".join(addr))

    leveringsref = clean(" ".join(ref_lines))
    # Note = the person in "Leveringsref." (unless it is just a PO number). The "Att.: Maersk Schou" header is
    # the same on every receipt, so it is NOT used as a fallback (the AI flow did, and people overwrote it by hand).
    note = leveringsref if leveringsref and not valid_order(leveringsref.upper().replace(" ", "")) else None

    if not orders:
        problems.append("no PODK order number")
    field_containers = _container_field(frags) if frags else []
    warnings: list[str] = []
    others: list[str] = []
    if len(field_containers) == 1:
        others = sorted(set(containers) - set(field_containers))
        if others:
            # History shows both readings have been right, so let a person decide (pre-filled with the field value).
            msg = (f"reference mentions container {', '.join(others)} but the container number field says "
                   f"{field_containers[0]} - check which one was delivered")
            warnings.append(msg)
            problems.append(msg)
        containers = field_containers
    if len(containers) != 1:
        problems.append(f"expected 1 container number, found {len(containers)}: {', '.join(containers)}")

    container = containers[0] if len(containers) == 1 else None
    result = []
    for o in orders or [None]:
        po = ParsedOrder(order_number=o, container_number=container, note=upper(note), forwarder="ANCOTRANS",
                         delivery_address=address, unload_date=unload, warnings=list(warnings))
        if container and not iso6346_ok(container):
            po.warnings.append(f"container {container} fails the ISO 6346 check digit")
        result.append(po)
    complete = not problems and all(o.valid for o in result)
    return ParseResult("template:ancotrans", result, complete, problems, ambiguous=bool(field_containers and others))
