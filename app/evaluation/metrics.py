"""Pure metric calculations. No database, no LLM: given lists of results, compute numbers.

Every metric returns None (not 0.0, not a fabricated number) when there is nothing eligible
to measure it on, so a report can say "not measured" instead of a misleading zero.
"""

from dataclasses import dataclass


def rate(numerator: int, denominator: int) -> float | None:
    """numerator / denominator, or None if denominator is 0."""
    return None if denominator == 0 else numerator / denominator


def accuracy(pairs: list[tuple[str | None, str | None]]) -> float | None:
    """pairs of (expected, actual). Only pairs with a non-None expected value count."""
    eligible = [(e, a) for e, a in pairs if e is not None]
    return rate(sum(1 for e, a in eligible if e == a), len(eligible))


def recall_at_k(results: list[tuple[tuple[str, ...], tuple[str, ...]]]) -> float | None:
    """results: (expected_documents, retrieved_documents) per case. A case counts as a hit if
    ANY expected document appears anywhere in what was retrieved (already at most top_k).
    Cases with no expected documents (nothing to find) are excluded, the same way accuracy()
    excludes cases with no expected label."""
    eligible = [(exp, got) for exp, got in results if exp]
    hits = sum(1 for exp, got in eligible if set(exp) & set(got))
    return rate(hits, len(eligible))


@dataclass(frozen=True)
class LatencyStats:
    count: int
    average_ms: float | None
    median_ms: float | None
    p95_ms: float | None


def latency_stats(values_ms: list[float]) -> LatencyStats:
    if not values_ms:
        return LatencyStats(0, None, None, None)
    ordered = sorted(values_ms)
    n = len(ordered)
    median = ordered[n // 2] if n % 2 else (ordered[n // 2 - 1] + ordered[n // 2]) / 2
    p95_index = min(n - 1, round(0.95 * (n - 1)))
    return LatencyStats(n, sum(ordered) / n, median, ordered[p95_index])
