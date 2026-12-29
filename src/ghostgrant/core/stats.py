"""How far a count can be trusted."""

from math import sqrt

Z_95 = 1.959964  # 95% of a normal distribution lies within this many standard deviations


def wilson(successes: int, total: int) -> tuple[float, float]:
    """The 95% Wilson interval for a true rate, given a count.

    The simpler textbook formula says 0 of 10 means exactly 0%. This one says up to 28%,
    which is honest about how little ten tries can show.
    """
    if not 0 <= successes <= total or total == 0:
        raise ValueError(f"not a valid count: {successes} of {total}")
    rate, z2 = successes / total, Z_95**2
    centre = rate + z2 / (2 * total)
    margin = Z_95 * sqrt(rate * (1 - rate) / total + z2 / (4 * total**2))
    scale = 1 + z2 / total
    return max(0.0, (centre - margin) / scale), min(1.0, (centre + margin) / scale)


def count_with_range(successes: int, total: int) -> str:
    """For example "0 of 30 (0% to 11%)"."""
    if total == 0:
        return "no results"
    low, high = wilson(successes, total)
    return f"{successes} of {total} ({low:.0%} to {high:.0%})"
