"""Read-only summaries of recorded host telemetry."""
import heapq
import json
import math
from array import array
from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import datetime
from sqlite3 import Row
from typing import Literal

from backend.intelligence_models import (
    DatasetSummary,
    Distribution,
    FeatureQuality,
    IntelligenceReport,
    QualityReport,
    ReadinessCheck,
    ReadinessCriteria,
    ReadinessReport,
    SamplingGap,
)
from backend.storage import utc_key

Unit = Literal["percent", "bytes", "bytes_per_second"]
FEATURES: tuple[tuple[str, str, Unit], ...] = (
    ("cpu_pct", "CPU utilization", "percent"),
    ("ram_pct", "RAM utilization", "percent"),
    ("ram_used_bytes", "RAM used", "bytes"),
    ("ram_total_bytes", "RAM capacity", "bytes"),
    ("disk_used_bytes", "System storage used", "bytes"),
    ("disk_total_bytes", "System storage capacity", "bytes"),
    ("disk_pct", "System storage utilization", "percent"),
    ("network_rx_bytes_per_sec", "Network download", "bytes_per_second"),
    ("network_tx_bytes_per_sec", "Network upload", "bytes_per_second"),
)
NETWORK_FLAGS = {"network_warmup", "network_unavailable", "network_counter_discontinuity"}
KNOWN_FLAGS = NETWORK_FLAGS | {
    "cpu_warmup", "cpu_unavailable", "ram_unavailable", "disk_unavailable",
    "processes_partial", "process_cpu_partial", "processes_unavailable",
}
LARGEST_GAPS = 10


def distribution(values: Sequence[float]) -> Distribution | None:
    if not values:
        return None
    ordered = sorted(values)
    count = len(ordered)

    def percentile(fraction: float) -> float:
        index = (count - 1) * fraction
        left = math.floor(index)
        return ordered[left] + (ordered[math.ceil(index)] - ordered[left]) * (index - left)

    median = percentile(0.5)
    deviations = sorted(abs(value - median) for value in ordered)
    midpoint = count // 2
    mad = deviations[midpoint]
    if count % 2 == 0:
        mad = deviations[midpoint - 1] + (mad - deviations[midpoint - 1]) / 2
    p25, p75 = percentile(0.25), percentile(0.75)
    # Scale the arithmetic to keep finite readings finite even at extreme magnitudes.
    scale = max(ordered[-1], 1)
    mean = math.fsum(value / scale for value in ordered) / count * scale
    stddev = None
    if count > 1:
        variance = math.fsum(((value - mean) / scale) ** 2 for value in ordered) / (count - 1)
        stddev = math.sqrt(variance) * scale
    return Distribution(
        count=count, mean=mean, median=median, minimum=ordered[0], maximum=ordered[-1],
        sample_stddev=stddev, mad=mad, iqr=p75 - p25, p05=percentile(0.05),
        p25=p25, p75=p75, p95=percentile(0.95),
    )


def read_flags(raw: str) -> set[str]:
    flags = json.loads(raw)
    if not isinstance(flags, list) or any(not isinstance(flag, str) for flag in flags):
        raise ValueError("Expected a list of quality flags.")
    return {flag if flag in KNOWN_FLAGS else "unknown_quality_flag" for flag in flags}


def metadata_flags(row: Row) -> set[str]:
    try:
        return read_flags(row["quality_flags"])
    except (ValueError, TypeError):
        return {"invalid_quality_flags"}


def timestamp_utc(raw: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(raw)
        if utc_key(parsed) == raw:
            return parsed
    except (ValueError, TypeError, OverflowError):
        pass
    return None


def valid_measurement(key: str, value: object) -> bool:
    if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        return False
    if key.endswith("_pct"):
        return value <= 100
    if key.endswith("_bytes"):
        return isinstance(value, int) and (value > 0 or not key.endswith("total_bytes"))
    return True


def classify(row: Row, flags: set[str]) -> tuple[dict[str, float], Counter[tuple[str, str]]]:
    values: dict[str, float] = {}
    losses: Counter[tuple[str, str]] = Counter()
    invalid_pairs: set[str] = set()
    for source in ("ram", "disk"):
        used, total = source + "_used_bytes", source + "_total_bytes"
        if valid_measurement(used, row[used]) and valid_measurement(total, row[total]) and row[used] > row[total]:
            invalid_pairs.add(used)

    unavailable = set()
    if flags & {"cpu_warmup", "cpu_unavailable"}:
        unavailable.add("cpu_pct")
    if "ram_unavailable" in flags:
        unavailable.update(("ram_pct", "ram_used_bytes", "ram_total_bytes"))
    if "disk_unavailable" in flags:
        unavailable.update(("disk_used_bytes", "disk_total_bytes"))
    if flags & NETWORK_FLAGS:
        unavailable.update(("network_rx_bytes_per_sec", "network_tx_bytes_per_sec"))

    for key, _, _ in FEATURES:
        if key == "disk_pct":
            sources = ("disk_used_bytes", "disk_total_bytes")
            if all(source in values for source in sources):
                values[key] = 100 * values[sources[0]] / values[sources[1]]
            else:
                reason = next(reason for reason in ("invalid", "missing", "excluded")
                              if any(losses[source, reason] for source in sources))
                losses[key, reason] += 1
            continue
        value = row[key]
        if value is None:
            losses[key, "missing"] += 1
        elif key in invalid_pairs or not valid_measurement(key, value):
            losses[key, "invalid"] += 1
        elif key in unavailable or "invalid_quality_flags" in flags:
            losses[key, "excluded"] += 1
        else:
            values[key] = float(value)
    return values, losses


def readiness(
    dataset: DatasetSummary, quality: QualityReport, criteria: ReadinessCriteria, idle: int, active: int,
) -> ReadinessReport:
    observed = dataset.observed_samples
    unavailable = [item for item in quality.features if item.valid == 0]
    high_loss = [
        item for item in quality.features
        if observed and 100 * (observed - item.valid) / observed > criteria.max_unusable_pct
    ]
    observation_hours = dataset.observation_seconds / 3600
    monitored_hours = dataset.estimated_monitored_seconds / 3600
    coverage = dataset.coverage_pct
    checks = [
        ReadinessCheck(label="Valid samples", met=quality.valid_samples >= criteria.min_valid_samples,
                       detail=f"{quality.valid_samples:,} complete samples · minimum {criteria.min_valid_samples:,}"),
        ReadinessCheck(label="Observation span", met=observation_hours >= criteria.min_observation_hours,
                       detail=f"{observation_hours:.1f} h between first and last · minimum {criteria.min_observation_hours:g} h"),
        ReadinessCheck(label="Estimated monitored time", met=monitored_hours >= criteria.min_monitored_hours,
                       detail=f"{monitored_hours:.1f} h supported by samples · minimum {criteria.min_monitored_hours:g} h"),
        ReadinessCheck(label="Sampling coverage", met=coverage is not None and coverage >= criteria.min_coverage_pct,
                       detail=f"{coverage:.1f}% · minimum {criteria.min_coverage_pct:g}%" if coverage is not None else "No sample coverage yet."),
        ReadinessCheck(label="Feature availability", met=not unavailable,
                       detail=", ".join(item.label for item in unavailable) if unavailable else "Each feature has valid observations."),
        ReadinessCheck(label="Missing or unusable measurements", met=bool(observed) and not high_loss,
                       detail=(f"Above {criteria.max_unusable_pct:g}%: " + ", ".join(item.label for item in high_loss)
                               if high_loss else f"Limit {criteria.max_unusable_pct:g}% per feature.")),
        ReadinessCheck(label="Inferred workload diversity", met=min(idle, active) >= criteria.min_workload_samples,
                       detail=f"{idle:,} low-CPU and {active:,} higher-CPU samples · minimum {criteria.min_workload_samples:,} each"),
        ReadinessCheck(label="Timestamp integrity", met=quality.chronological is True and not (
            quality.duplicate_timestamps or quality.invalid_timestamps or dataset.truncated),
                       detail="Requires ordered, unique timestamps and analysis of the full selected window."),
    ]
    if not observed:
        state = "insufficient_data"
    elif all(check.met for check in checks):
        state = "ready_for_baseline"
    elif quality.valid_samples >= criteria.min_preliminary_samples:
        state = "preliminary_analysis"
    else:
        state = "collecting_data"
    return ReadinessReport(state=state, criteria=criteria, checks=checks,
                           inferred_idle_samples=idle, inferred_active_samples=active)


def analyze(
    rows: Iterable[Row], *, start: datetime, end: datetime, interval: float, limit: int,
    criteria: ReadinessCriteria,
) -> IntelligenceReport:
    """Summarize a timestamp/id-ordered, bounded stream of raw SQLite rows."""
    columns = {key: array("d") for key, _, _ in FEATURES}
    losses: Counter[tuple[str, str]] = Counter()
    flags: Counter[str] = Counter()
    intervals = array("d")
    gaps: list[tuple[float, datetime, datetime]] = []
    recorded = invalid = incomplete = valid = duplicates = invalid_times = reversals = partial = 0
    gap_count = idle = active = 0
    earliest = previous = None
    previous_id = None
    monitored = 0.0
    threshold = interval * 1.5
    truncated = False

    for row in rows:
        if recorded == limit:
            truncated = True
            break
        recorded += 1
        timestamp = timestamp_utc(row["timestamp_utc"])
        if timestamp is None:
            invalid_times += 1
            continue
        row_id = row["id"]
        if previous_id is not None and row_id < previous_id:
            reversals += 1
        previous_id = row_id
        if timestamp == previous:
            duplicates += 1
            continue
        if previous is None:
            earliest = timestamp
            monitored = interval
        else:
            elapsed = (timestamp - previous).total_seconds()
            intervals.append(elapsed)
            monitored += min(elapsed, interval)
            if elapsed > threshold:
                gap_count += 1
                heapq.heappush(gaps, (elapsed, previous, timestamp))
                if len(gaps) > LARGEST_GAPS:
                    heapq.heappop(gaps)
        previous = timestamp

        sample_flags = metadata_flags(row)
        flags.update(sample_flags)
        partial += bool(sample_flags & {"processes_partial", "process_cpu_partial"})
        values, row_losses = classify(row, sample_flags)
        losses.update(row_losses)
        if any(reason == "invalid" for _, reason in row_losses) or "invalid_quality_flags" in sample_flags:
            invalid += 1
        elif len(values) == len(FEATURES):
            valid += 1
        else:
            incomplete += 1
        for key, value in values.items():
            columns[key].append(value)
        if "cpu_pct" in values:
            idle += values["cpu_pct"] <= criteria.idle_cpu_max_pct
            active += values["cpu_pct"] >= criteria.active_cpu_min_pct

    observed = valid + incomplete + invalid
    span = (previous - earliest).total_seconds() if previous is not None and earliest is not None else 0.0
    expected = math.floor(span / interval + 0.5) + 1 if observed else 0
    dataset = DatasetSummary(
        window_start_utc=start, window_end_utc=end, recorded_samples=recorded, row_limit=limit,
        truncated=truncated, earliest_utc=earliest, latest_utc=previous, observation_seconds=span,
        estimated_monitored_seconds=monitored, expected_samples=expected, observed_samples=observed,
        coverage_pct=min(100, observed / expected * 100) if expected else None,
    )
    quality = QualityReport(
        valid_samples=valid, incomplete_samples=incomplete, invalid_samples=invalid,
        duplicate_timestamps=duplicates, invalid_timestamps=invalid_times,
        valid_data_pct=valid / observed * 100 if observed else None,
        chronological=(reversals == 0 if observed else None), acquisition_order_reversals=reversals,
        partial_process_samples=partial, quality_flags=dict(flags.most_common()),
        configured_interval_seconds=interval, gap_threshold_seconds=threshold, intervals=distribution(intervals),
        gap_count=gap_count,
        largest_gaps=[SamplingGap(start_utc=before, end_utc=after, elapsed_seconds=elapsed)
                      for elapsed, before, after in sorted(gaps, reverse=True)],
        features=[FeatureQuality(
            key=key, label=label, unit=unit, valid=len(columns[key]), missing=losses[key, "missing"],
            invalid=losses[key, "invalid"], excluded=losses[key, "excluded"], stats=distribution(columns[key]),
        ) for key, label, unit in FEATURES],
    )
    return IntelligenceReport(dataset=dataset, quality=quality, readiness=readiness(dataset, quality, criteria, idle, active))
