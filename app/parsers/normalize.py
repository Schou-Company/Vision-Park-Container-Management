"""Normalisation + validation shared by all parsers (and the legacy import)."""
import re
from dataclasses import asdict, dataclass, field
from datetime import date

ORDER_RE = re.compile(r"\bPODK\s?(\d{7})\b")
# ISO 6346: owner code (3 letters) + category (U/J/Z) + 6 digits + check digit. Forwarders print
# it as "MRSU 3281124", "MRSU3281124" or "MRSU 350380-7".
CONTAINER_RE = re.compile(r"\b([A-Z]{3}[UJZ])\s?(\d{6})\s?-?\s?(\d)\b")


@dataclass
class ParsedOrder:
    order_number: str | None
    container_number: str | None
    note: str | None = None
    forwarder: str | None = None
    delivery_address: str | None = None
    unload_date: date | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def is_schou(self) -> bool:
        return "SCHOU" in (self.delivery_address or "").upper()

    @property
    def valid(self) -> bool:
        return bool(valid_order(self.order_number) and valid_container_format(self.container_number))

    def to_json(self) -> dict:
        d = asdict(self)
        d["unload_date"] = self.unload_date.isoformat() if self.unload_date else None
        d["is_schou"] = self.is_schou
        return d


@dataclass
class ParseResult:
    parser: str  # template:ancotrans | template:fredericia | llm
    orders: list[ParsedOrder]
    complete: bool  # True when every order has a valid order + container number and an address
    problems: list[str] = field(default_factory=list)
    ambiguous: bool = False  # the document contradicts itself - a person must decide (no LLM guessing)


def clean(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def upper(s: str | None) -> str | None:
    s = clean(s).upper()
    return s or None


def norm_order(s: str | None) -> str | None:
    s = (s or "").upper().replace(" ", "").strip()
    return s or None


def norm_container(s: str | None) -> str | None:
    s = re.sub(r"[\s\-/]", "", (s or "").upper())
    return s or None


def valid_order(s: str | None) -> bool:
    return bool(s and re.fullmatch(r"PODK\d{7}", s))


def valid_container_format(s: str | None) -> bool:
    return bool(s and re.fullmatch(r"[A-Z]{4}\d{7}", s))


def iso6346_ok(s: str | None) -> bool:
    """True when the container number's check digit is correct."""
    if not valid_container_format(s):
        return False
    values, v = {}, 10
    for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        if v % 11 == 0:
            v += 1
        values[ch] = v
        v += 1
    total = sum((values[ch] if ch.isalpha() else int(ch)) * (2**i) for i, ch in enumerate(s[:10]))
    return total % 11 % 10 == int(s[10])


def find_orders(text: str) -> list[str]:
    seen: dict[str, None] = {}
    for m in ORDER_RE.finditer(text.upper()):
        seen["PODK" + m.group(1)] = None
    return list(seen)


def find_containers(text: str) -> list[str]:
    seen: dict[str, None] = {}
    for m in CONTAINER_RE.finditer(text.upper()):
        seen["".join(m.groups())] = None
    return list(seen)


def dmy(s: str) -> date | None:
    """'16-11-26' or '16-11-2026' (day first, as printed on Danish receipts) -> date."""
    m = re.fullmatch(r"(\d{1,2})[-./](\d{1,2})[-./](\d{2}|\d{4})", s.strip())
    if not m:
        return None
    d, mo, y = (int(x) for x in m.groups())
    y = y + 2000 if y < 100 else y
    try:
        return date(y, mo, d)
    except ValueError:
        return None


DEFAULT_MAPPING = {
    "ANCOTRANS": "ANCOTRANS",
    "ANCO": "ANCOTRANS",
    "FREDERICIA SHIPPING": "FREDERICIA SHIPPING",
    "FREDERICIA": "FREDERICIA SHIPPING",
}


def norm_forwarder(name: str | None, mapping: dict | None = None) -> str | None:
    """Exact mapping first, then keyword rules so variants like 'ANDERS NIELSEN & CO / ANCOTRANS'
    or 'FREDERICIA SHIPPING A/S' all end up as one name."""
    n = upper(name)
    if not n:
        return None
    mapping = {k.upper(): v for k, v in (mapping or DEFAULT_MAPPING).items()}
    if n in mapping:
        return mapping[n]
    if "ANCOTRANS" in n or "ANDERS NIELSEN" in n:
        return "ANCOTRANS"
    if "FREDERICIA" in n:
        return "FREDERICIA SHIPPING"
    return n
