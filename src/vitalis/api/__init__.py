"""Vitalis v2 FastAPI backend package."""

from typing import Any

from .config import Settings, get_settings
from .state import AppState, build_state

__all__ = ["AppState", "Settings", "app", "build_state", "create_app", "get_settings", "main"]


def __getattr__(name: str) -> Any:
    if name in {"app", "create_app", "main"}:
        from . import main as _main

        return getattr(_main, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
