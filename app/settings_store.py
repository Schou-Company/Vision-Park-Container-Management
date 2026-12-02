"""Business settings: defaults below, overridable per key in the `settings` table (admin page)."""
from copy import deepcopy

from sqlalchemy.orm import Session

from .models import Setting

DEFAULTS: dict = {
    "emails": {
        "containerEmptied": {
            "to": ["schou@lns.maersk.com", "ARHlokwebbook@ancotrans.dk"],
            "bcc": ["marh@schou.com", "shipping@schou.com", "varemodtag01@schou.com"],
        },
        "longEmptying": {"to": ["marh@schou.com", "varemodtag01@schou.com"], "bcc": []},
        # Copied from the Power App as-is. Every other email uses marh@ - check whether maha@ is a typo.
        "placedAtGate": {"to": ["maha@schou.com"], "bcc": []},
        "notFullyLoadedPhoto": {"to": ["marh@schou.com"], "bcc": []},
    },
    "longEmptyingHours": 4,
    "forwarders": ["ANCOTRANS", "CONTRANS", "DHL", "DSV", "DANIA", "FREDERICIA SHIPPING", "TERRATRANS", "OTHER"],
    "defaultForwarder": "ANCOTRANS",
    "defaultPoPrefix": "PODK",
    "notesSuggestions": ["Martin Hansen", "Martin Bjerregaard", "Dhalhe Aadan"],
    "loadingTypes": ["Loose", "Slipsheet", "Pallets"],
    "emptyingMethods": ["Hand", "Conveyor Belt", "Clamp Truck", "Slipsheet Truck"],
    "maxPeople": 9,
    # Kiosk board: gate titles per column, top to bottom. Gates not placed here get an extra column.
    "kioskColumns": [
        ["17", "16", "3", "4", "18", "19", "21", "22"],
        ["23", "24", "25", "26", "27", "28", "29", "30"],
        ["31", "32", "33", "34", "35", "36", "37", "38"],
        ["39", "40"],
    ],
    # Forwarder names as found on documents -> name stored on the container.
    "forwarderMapping": {
        "ANCOTRANS": "ANCOTRANS",
        "ANCO": "ANCOTRANS",
        "ANDERS NIELSEN & CO ANCOTRANS": "ANCOTRANS",
        "FREDERICIA SHIPPING": "FREDERICIA SHIPPING",
        "FREDERICIA SHIPPING A/S": "FREDERICIA SHIPPING",
        "FREDERICIA": "FREDERICIA SHIPPING",
    },
}

# Settings the browser may read (everything except internal mapping tables).
PUBLIC_KEYS = [k for k in DEFAULTS if k != "forwarderMapping"]


def get_all(db: Session) -> dict:
    out = deepcopy(DEFAULTS)
    for row in db.query(Setting).all():
        out[row.key] = row.value
    return out


def get(db: Session, key: str):
    row = db.get(Setting, key)
    return row.value if row else deepcopy(DEFAULTS.get(key))


def put(db: Session, key: str, value, user: str | None) -> None:
    if key not in DEFAULTS:
        raise KeyError(key)
    row = db.get(Setting, key)
    if row:
        row.value = value
        row.updated_by = user
    else:
        db.add(Setting(key=key, value=value, updated_by=user))
