"""Application bootstrap: discovers and runs every ``register(app, settings)`` module (task 6.1).

Later tasks add a module to this package; none edits ``main.py``.
"""
from __future__ import annotations

import importlib
import pkgutil
from typing import Any


def register_all(app: Any, settings: Any) -> list[str]:
    """Import each sub-module exposing ``register`` and call it, in name order. Returns their names."""
    registered: list[str] = []
    for info in sorted(pkgutil.iter_modules(__path__), key=lambda i: i.name):
        module = importlib.import_module(f"{__name__}.{info.name}")
        register = getattr(module, "register", None)
        if callable(register):
            register(app, settings)
            registered.append(info.name)
    return registered
