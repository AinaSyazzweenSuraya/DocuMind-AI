"""Bearer-token authentication (Req 15.6, 15.7).

When ``API_AUTH_TOKEN`` is configured every protected route needs
``Authorization: Bearer <token>``, whatever the client address (no loopback detection,
forwarded headers are ignored). Missing, malformed and wrong credentials are
indistinguishable. With no token configured nothing is enforced.
"""
from __future__ import annotations

import hmac

from fastapi import Depends, Request

from app.config import Settings
from app.core.errors import AuthRequiredError
from app.dependencies import get_settings


def _unauthorized() -> AuthRequiredError:
    return AuthRequiredError(headers={"WWW-Authenticate": "Bearer"})


def require_auth(request: Request, settings: Settings = Depends(get_settings)) -> None:
    secret = settings.API_AUTH_TOKEN
    if secret is None:
        return
    expected = secret.get_secret_value().encode("utf-8")
    header = request.headers.get("authorization", "")
    scheme, _, presented = header.partition(" ")
    if scheme.lower() != "bearer" or not presented.strip():
        # Still compare so timing does not separate malformed from wrong.
        hmac.compare_digest(expected, expected)
        raise _unauthorized()
    if not hmac.compare_digest(presented.strip().encode("utf-8"), expected):
        raise _unauthorized()
