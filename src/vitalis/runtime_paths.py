"""Runtime path helpers supporting both source checkouts and PyInstaller bundles."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller frozen executable."""
    return bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))


def bundle_root() -> Path:
    """Return the read-only root containing bundled static data/assets."""
    if is_frozen():
        return Path(sys._MEIPASS).resolve()  # type: ignore[attr-defined]
    return Path(__file__).resolve().parents[2]


def default_data_dir() -> Path:
    """Return the writable per-user data directory for runtime DB, cache, and logs."""
    if not is_frozen():
        return Path("./var")
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else (Path.home() / "AppData" / "Local")
        return root / "Vitalis"
    return Path.home() / ".local" / "share" / "vitalis"


__all__ = ["bundle_root", "default_data_dir", "is_frozen"]
