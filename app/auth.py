"""Keycloak (OIDC) bearer-token validation and role checks.

Roles are Keycloak *client roles* on the `visionpark-web` client (realm roles with the same names
are accepted too): driver, gate, kiosk, management, admin.
- admin implies every role, management implies driver + gate + kiosk.
- Shared tablets / the kiosk screen are ordinary Keycloak users (e.g. vp-tablet-01) with one role.
"""
import logging
from dataclasses import dataclass, field
from functools import lru_cache

import jwt
from fastapi import Depends, HTTPException, Request, status

from .config import get_settings

log = logging.getLogger(__name__)

ROLES = ("driver", "gate", "kiosk", "management", "admin")
IMPLIED = {
    "admin": set(ROLES),
    "management": {"management", "driver", "gate", "kiosk"},
}


@dataclass
class Principal:
    username: str
    name: str
    email: str | None
    roles: set[str] = field(default_factory=set)

    def has(self, *roles: str) -> bool:
        return bool(self.roles.intersection(roles))


def expand_roles(raw: set[str]) -> set[str]:
    out = set()
    for r in raw:
        out |= IMPLIED.get(r, {r})
    return out & set(ROLES)


@lru_cache
def _jwks_client() -> jwt.PyJWKClient:
    s = get_settings()
    return jwt.PyJWKClient(f"{s.keycloak_issuer.rstrip('/')}/protocol/openid-connect/certs", cache_keys=True, lifespan=3600)


def principal_from_token(token: str) -> Principal:
    s = get_settings()
    key = _jwks_client().get_signing_key_from_jwt(token).key
    claims = jwt.decode(
        token,
        key,
        algorithms=["RS256", "RS384", "RS512", "ES256", "PS256"],
        issuer=s.keycloak_issuer.rstrip("/"),
        options={"verify_aud": False},  # Keycloak puts the client in azp; aud is often "account"
        leeway=30,
    )
    aud = claims.get("aud") or []
    aud = [aud] if isinstance(aud, str) else aud
    if not ({claims.get("azp")} | set(aud)) & set(s.audiences):
        raise jwt.InvalidAudienceError("token not issued for this app")

    raw = set(claims.get("realm_access", {}).get("roles", []))
    for client in s.audiences:
        raw |= set(claims.get("resource_access", {}).get(client, {}).get("roles", []))
    username = claims.get("preferred_username") or claims.get("sub")
    return Principal(
        username=username,
        name=claims.get("name") or username,
        email=claims.get("email"),
        roles=expand_roles(raw),
    )


DEV_PRINCIPAL = Principal(username="dev", name="Developer", email=None, roles=set(ROLES))


def current_user(request: Request) -> Principal:
    s = get_settings()
    if s.auth_disabled:
        return DEV_PRINCIPAL
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    try:
        return principal_from_token(header[7:].strip())
    except jwt.PyJWTError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"Invalid token: {e}") from e
    except Exception as e:  # Keycloak unreachable etc.
        log.exception("token validation failed")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Sign-in service unavailable") from e


def require(*roles: str):
    """Dependency: the user must have at least one of `roles` (after role implication)."""

    def dep(user: Principal = Depends(current_user)) -> Principal:
        if not user.has(*roles):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Needs role: {' or '.join(roles)}")
        return user

    return dep
