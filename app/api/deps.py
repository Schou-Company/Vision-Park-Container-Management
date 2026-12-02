from urllib.parse import unquote

from fastapi import Depends, Request

from ..auth import Principal, current_user
from ..services.workflow import Actor


def actor(request: Request, user: Principal = Depends(current_user)) -> Actor:
    """Who is acting. On shared tablets the device account is the user and the person picked in the
    "who is working" list arrives in the X-Staff-Name header (URL-encoded)."""
    staff = unquote(request.headers.get("x-staff-name", "")).strip()[:120] or None
    return Actor(username=user.username, email=user.email, staff=staff)
