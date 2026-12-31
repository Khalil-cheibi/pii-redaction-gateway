"""Small statistics helpers (no numpy dependency for two percentiles)."""

import math
from collections.abc import Sequence


def percentile(values: Sequence[float], q: float) -> float:
    """Linear-interpolated percentile (same convention as numpy's default)."""
    if not values:
        msg = "percentile of an empty sequence"
        raise ValueError(msg)
    if not 0 <= q <= 100:
        msg = f"q must be within [0, 100], got {q}"
        raise ValueError(msg)
    ordered = sorted(values)
    rank = (len(ordered) - 1) * q / 100
    low, high = math.floor(rank), math.ceil(rank)
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


def ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0
