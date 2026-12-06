"""Backwards-compatible Research Preview wrapper delegating to `pha_research`."""

from __future__ import annotations

from .pha_research import run_research_pha

_run_research_preview_loop = run_research_pha

__all__ = ["_run_research_preview_loop"]
