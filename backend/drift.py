"""Descriptive distribution differences on time blocks, with no independence assumptions."""
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from math import isfinite
from statistics import median

from pydantic import BaseModel

from backend.baseline_stats import UNITS, valid
from backend.features import DatasetRow
from backend.intelligence import distribution

BLOCK_SECONDS = 60
MIN_BLOCKS = 8
MIN_READINGS_PER_BLOCK = 3
LEVEL_FLOORS = {"cpu_pct": 1, "ram_pct": 1, "disk_pct": 0.1}


class DriftColumn(BaseModel):
    feature: str
    unit: str
    training_valid: int
    recent_valid: int
    training_blocks: int
    recent_blocks: int
    training_median: float | None
    recent_median: float | None
    median_shift: float | None
    training_iqr: float | None
    recent_iqr: float | None
    wasserstein: float | None
    normalized_distance: float | None
    ks_distance: float | None
    status: str


@dataclass
class BlockValues:
    raw_valid: int
    medians: list[float]


def block_values(rows: Sequence[DatasetRow], key: str, sample_interval_seconds: float) -> BlockValues:
    blocks: dict[tuple[int, int], list[float]] = defaultdict(list)
    previous = None
    context = None
    segment = 0
    count = 0
    for row in rows:
        value = row.features.get(key)
        if not valid(value) or (UNITS[key] == "%" and value > 100):
            continue
        active = row.collector_run_id, row.workload_session_id
        if active != context or (previous is not None and (row.timestamp_utc - previous).total_seconds() > 3 * sample_interval_seconds):
            segment += 1
        previous, context = row.timestamp_utc, active
        minute = int(row.timestamp_utc.timestamp() // BLOCK_SECONDS)
        blocks[segment, minute].append(value)
        count += 1
    return BlockValues(count, [median(values) for values in blocks.values() if len(values) >= MIN_READINGS_PER_BLOCK])


def empirical_distances(a: Sequence[float], b: Sequence[float]) -> tuple[float, float]:
    """Integrate the absolute empirical CDF difference and find its maximum."""
    if not a or not b or any(not isfinite(value) for values in (a, b) for value in values):
        raise ValueError("Both cohorts require finite measurements.")
    left, right = sorted(a), sorted(b)
    i = j = 0
    area = maximum = gap = 0.0
    previous = min(left[0], right[0])
    while i < len(left) or j < len(right):
        if j == len(right) or (i < len(left) and left[i] < right[j]):
            point = left[i]
        else:
            point = right[j]
        area += (point - previous) * gap
        while i < len(left) and left[i] == point:
            i += 1
        while j < len(right) and right[j] == point:
            j += 1
        gap = abs(i / len(left) - j / len(right))
        maximum = max(maximum, gap)
        previous = point
    return area, maximum


def drift_for(key: str, training: Sequence[DatasetRow], recent: Sequence[DatasetRow], interval: float) -> DriftColumn:
    left, right = block_values(training, key, interval), block_values(recent, key, interval)
    trained, current = distribution(left.medians), distribution(right.medians)
    enough = min(len(left.medians), len(right.medians)) >= MIN_BLOCKS
    w1, ks, relative = None, None, None
    status = "insufficient_blocks"
    if enough and trained is not None and current is not None:
        w1, ks = empirical_distances(left.medians, right.medians)
        floor = LEVEL_FLOORS.get(key, 1024 if UNITS[key] == "B/s" else 1)
        relative = w1 / max(floor, trained.iqr)
        status = "distribution_shift" if relative >= 1 and ks >= 0.30 else "below_review_threshold"
    return DriftColumn(
        feature=key, unit=UNITS[key], training_valid=left.raw_valid, recent_valid=right.raw_valid,
        training_blocks=len(left.medians), recent_blocks=len(right.medians),
        training_median=trained.median if trained else None, recent_median=current.median if current else None,
        median_shift=current.median - trained.median if trained and current else None,
        training_iqr=trained.iqr if trained else None, recent_iqr=current.iqr if current else None,
        wasserstein=w1, normalized_distance=relative, ks_distance=ks, status=status,
    )
