"""Deterministic build-time parameter fitting shared by model adapters."""

from __future__ import annotations

from collections.abc import Callable


def fit_coordinates(
    evaluate: Callable[[dict[str, float]], float],
    initial: dict[str, float],
    bounds: dict[str, tuple[float, float]],
    *,
    iterations: int = 6,
    start_step: float = 0.08,
) -> dict[str, float]:
    """Small coordinate search with shrinking steps; no runtime dependency."""
    params = dict(initial)
    best = evaluate(params)
    step = start_step
    for _ in range(iterations):
        improved = False
        for name, (low, high) in bounds.items():
            for direction in (1.0, -1.0):
                trial = dict(params)
                trial[name] = min(high, max(low, trial[name] + direction * step))
                score = evaluate(trial)
                if score < best - 1e-9:
                    params, best = trial, score
                    improved = True
        if not improved:
            step *= 0.5
    return params
