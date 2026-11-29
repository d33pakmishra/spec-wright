"""Small-N statistics (PLAN §0A.3): Wilson intervals, bootstrap CIs, paired tests. Pure Python."""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence


def wilson_interval(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    """95% Wilson score interval for k successes in n trials. (0, 1) when n == 0."""
    if n < 0 or not 0 <= k <= n:
        raise ValueError(f"need 0 <= k <= n, got k={k} n={n}")
    if n == 0:
        return 0.0, 1.0
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def _mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs)


def bootstrap_ci(
    values: Sequence[float],
    stat: Callable[[Sequence[float]], float] = _mean,
    *,
    n_boot: int = 2000,
    alpha: float = 0.05,
    seed: int = 0,
) -> tuple[float, float]:
    """Percentile bootstrap CI. Deterministic for a given seed."""
    if not values:
        raise ValueError("bootstrap needs at least one value")
    rng = random.Random(seed)  # noqa: S311 - statistics, not security
    n = len(values)
    stats = sorted(stat([values[rng.randrange(n)] for _ in range(n)]) for _ in range(n_boot))
    lo = stats[int((alpha / 2) * n_boot)]
    hi = stats[min(n_boot - 1, int((1 - alpha / 2) * n_boot))]
    return lo, hi


def mcnemar_exact(only_a: int, only_b: int) -> float:
    """Exact two-sided McNemar p-value from the discordant counts of two paired binary systems:
    ``only_a`` items A got right and B wrong, ``only_b`` the reverse."""
    n = only_a + only_b
    if n == 0:
        return 1.0
    k = min(only_a, only_b)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2**n
    return float(min(1.0, 2 * tail))


def paired_bootstrap_diff(
    a: Sequence[float], b: Sequence[float], *, n_boot: int = 2000, seed: int = 0
) -> tuple[float, tuple[float, float]]:
    """Mean paired difference (a - b) with a percentile 95% CI over items."""
    if len(a) != len(b) or not a:
        raise ValueError("paired samples must be non-empty and equally long")
    diffs = [x - y for x, y in zip(a, b, strict=True)]
    return _mean(diffs), bootstrap_ci(diffs, n_boot=n_boot, seed=seed)


def overlap(ci_a: tuple[float, float], ci_b: tuple[float, float]) -> bool:
    """True when two intervals overlap: report 'no significant difference' (§0A.3)."""
    return ci_a[0] <= ci_b[1] and ci_b[0] <= ci_a[1]
