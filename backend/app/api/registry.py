"""Router discovery: includes every ``app/api/routes_*.py`` module that exposes ``router``.

Routers define their own ``/api`` prefix.
"""
from __future__ import annotations

import importlib
import pkgutil

from fastapi import Depends, FastAPI

from app.core.security import require_auth

_PACKAGE = "app.api"
# Only the health router is exempt from bearer authentication (Req 15.6).
_PUBLIC_MODULES = frozenset({"routes_health"})


def register_routers(app: FastAPI) -> list[str]:
    import app.api as package

    included: list[str] = []
    for info in sorted(pkgutil.iter_modules(package.__path__), key=lambda i: i.name):
        if not info.name.startswith("routes_"):
            continue
        module = importlib.import_module(f"{_PACKAGE}.{info.name}")
        router = getattr(module, "router", None)
        if router is not None:
            if info.name in _PUBLIC_MODULES:
                app.include_router(router)
            else:
                app.include_router(router, dependencies=[Depends(require_auth)])
            included.append(info.name)
    return included
