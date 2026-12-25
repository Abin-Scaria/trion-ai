"""Causal, timestamp-based features shared by reports and offline dataset export."""
from bisect import bisect_left, bisect_right
from collections import deque
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import ceil, isfinite
from sqlite3 import Row
from typing import Literal

from pydantic import AwareDatetime, BaseModel

from backend.intelligence import classify, distribution, metadata_flags, timestamp_utc
from backend.sessions import MonitoringRun, WorkloadSession

FEATURE_SCHEMA = "trion-host-v1"
DEFAULT_WINDOWS = (30, 60, 300)
MIN_ROLLING_OBSERVATIONS = 3
METRICS = {
    "cpu_pct": "%",
    "ram_pct": "%",
    "disk_pct": "%",
    "network_rx_bytes_per_sec": "B/s",
    "network_tx_bytes_per_sec": "B/s",
}
ROLLING = ("mean", "median", "stddev", "mad", "p05", "p95")
Split = Literal["train", "validation", "test"]
SPLITS: tuple[Split, ...] = ("train", "validation", "test")
TICK = timedelta(microseconds=1)


@dataclass(frozen=True)
class Observation:
    stamp: datetime
    values: dict[str, float]


@dataclass(frozen=True)
class DatasetRow:
    timestamp_utc: datetime
    split: Split
    workload: str
    workload_session_id: str | None
    collector_run_id: int | None
    features: dict[str, float | None]


class Coverage(BaseModel):
    known_runs: int
    recorded_starts: int
    recorded_stops: int
    unclosed_runs: int
    expected_samples: int
    observed_samples: int
    coverage_pct: float | None
    unknown_observations: int
    unexpected_gaps: int
    between_closed_runs_gaps: int
    unknown_gaps: int


class FeatureAvailability(BaseModel):
    name: str
    unit: str
    available_rows: int
    training_rows: int


class SplitSummary(BaseModel):
    split: Split
    rows: int
    complete_rows: int
    first_utc: AwareDatetime | None
    last_utc: AwareDatetime | None


class PreparationSummary(BaseModel):
    schema_version: str
    state: Literal["insufficient_data", "preliminary", "prepared"]
    start_utc: AwareDatetime
    end_utc: AwareDatetime
    windows_seconds: list[int]
    valid_timestamps: int
    duplicate_rows: int
    invalid_timestamps: int
    owner_labelled_rows: int
    sample_limit: int
    truncated: bool
    coverage: Coverage
    features: list[FeatureAvailability]
    splits: list[SplitSummary]


def validate_windows(windows: Sequence[int]) -> tuple[int, ...]:
    if not windows or len(windows) > 3 or len(set(windows)) != len(windows) or any(w < 5 or w > 300 for w in windows):
        raise ValueError("Choose up to three distinct trailing windows between 5 and 300 seconds.")
    return tuple(sorted(windows))


def feature_units(windows: Sequence[int]) -> dict[str, str]:
    units = {}
    for metric, unit in METRICS.items():
        change_unit = "pp" if unit == "%" else unit
        rate_unit = "pp/s" if unit == "%" else "B/s²"
        units.update({metric: unit, f"{metric}_change": change_unit, f"{metric}_rate": rate_unit})
        for seconds in windows:
            units.update({f"{metric}_{stat}_{seconds}s": unit for stat in ROLLING})
    return units


def validated_observations(rows: Iterable[Row], limit: int) -> tuple[list[Observation], int, int, bool]:
    observations = []
    duplicates = invalid = 0
    for index, row in enumerate(rows):
        if index == limit:
            return observations, duplicates, invalid, True
        stamp = timestamp_utc(row["timestamp_utc"])
        if stamp is None:
            invalid += 1
            continue
        if observations and stamp == observations[-1].stamp:
            duplicates += 1
            continue
        measured, _ = classify(row, metadata_flags(row))
        observations.append(Observation(stamp, {key: value for key, value in measured.items() if key in METRICS}))
    return observations, duplicates, invalid, False


def split_boundaries(
    observations: Sequence[Observation], workloads: Sequence[WorkloadSession], interval: float = 5,
) -> tuple[datetime, datetime] | None:
    if not observations:
        return None
    stamps = [row.stamp for row in observations]
    after = stamps[-1] + TICK
    blocked = bytearray(len(stamps))
    preferred = set()
    for session in workloads:
        start = bisect_left(stamps, session.start_utc)
        end = bisect_left(stamps, session.end_utc or after)
        preferred.update((start, end))
        if end > start + 1:
            blocked[start + 1:end] = b"\x01" * (end - start - 1)
    candidates = [index for index in range(1, len(stamps)) if not blocked[index]]
    if not candidates:
        return after, after
    if len(candidates) == 1:
        return stamps[candidates[0]], after
    preferred.update(
        index for index in candidates if (stamps[index] - stamps[index - 1]).total_seconds() > 1.5 * interval
    )

    def choose(options: Sequence[int], target: int) -> int:
        nearby = [index for index in options if index in preferred and abs(index - target) <= len(stamps) * 0.03]
        return min(nearby or options, key=lambda index: (abs(index - target), index))

    first = choose(candidates[:-1], round(0.70 * len(stamps)))
    second = choose(candidates[bisect_right(candidates, first):], round(0.85 * len(stamps)))
    return stamps[first], stamps[second]


@dataclass(frozen=True)
class RunWindow:
    run: MonitoringRun
    start: datetime
    end: datetime


def monitoring_windows(runs: Sequence[MonitoringRun], start: datetime, end: datetime) -> list[RunWindow]:
    windows = []
    for index, run in enumerate(runs):
        next_start = runs[index + 1].start_utc if index + 1 < len(runs) else end
        evidence_end = run.stop_utc or ((run.last_sample_utc or run.start_utc) + TICK)
        left, right = max(start, run.start_utc), min(end, evidence_end, next_start)
        if left < right:
            windows.append(RunWindow(run, left, right))
    return windows


def run_at(windows: Sequence[RunWindow], starts: Sequence[datetime], stamp: datetime) -> MonitoringRun | None:
    index = bisect_right(starts, stamp) - 1
    return windows[index].run if index >= 0 and stamp < windows[index].end else None


def session_coverage(
    observations: Sequence[Observation], runs: Sequence[MonitoringRun], windows: Sequence[RunWindow],
    start: datetime, end: datetime, interval: float, active_run_id: int | None,
) -> Coverage:
    stamps = [row.stamp for row in observations]
    starts = [item.start for item in windows]
    expected = observed = unexpected = between = unknown = 0
    for window in windows:
        left, right = bisect_left(stamps, window.start), bisect_left(stamps, window.end)
        expected += ceil((window.end - window.start).total_seconds() / window.run.interval_seconds)
        observed += right - left

    previous = None
    previous_run = None
    for stamp in stamps:
        run = run_at(windows, starts, stamp)
        if previous is not None:
            seconds = (stamp - previous).total_seconds()
            threshold = (run.interval_seconds if run is not None and run == previous_run else interval) * 1.5
            if seconds > threshold:
                if run is not None and run == previous_run:
                    unexpected += 1
                elif run is not None and previous_run is not None and previous_run.stop_utc is not None:
                    between += 1
                else:
                    unknown += 1
        previous, previous_run = stamp, run

    return Coverage(
        known_runs=len(windows),
        recorded_starts=sum(start <= item.start_utc < end for item in runs),
        recorded_stops=sum(item.stop_utc is not None and start <= item.stop_utc < end for item in runs),
        unclosed_runs=sum(item.stop_utc is None and item.id != active_run_id for item in runs),
        expected_samples=expected, observed_samples=observed,
        coverage_pct=min(100, 100 * observed / expected) if expected else None,
        unknown_observations=len(observations) - observed, unexpected_gaps=unexpected,
        between_closed_runs_gaps=between, unknown_gaps=unknown,
    )


def extract(
    observations: Sequence[Observation], workloads: Sequence[WorkloadSession], runs: Sequence[RunWindow],
    windows: Sequence[int], interval: float, *, columns: frozenset[str] | None = None, partition: bool = True,
) -> Iterator[DatasetRow]:
    cuts = split_boundaries(observations, workloads, interval) if partition else ()
    if cuts is None:
        return
    work_starts = [item.start_utc for item in workloads]
    run_starts = [item.start for item in runs]
    trails: dict[int, deque[Observation]] = {seconds: deque() for seconds in windows}
    rolling = {}
    for seconds in windows:
        per_metric = {}
        for metric in METRICS:
            keys = [(stat, f"{metric}_{stat}_{seconds}s") for stat in ROLLING]
            selected = [(stat, key) for stat, key in keys if columns is None or key in columns]
            if selected:
                per_metric[metric] = selected
        rolling[seconds] = per_metric
    previous = None
    previous_context = None
    for current in observations:
        stamp = current.stamp
        split = SPLITS[bisect_right(cuts, stamp)] if len(observations) > 1 else "train"
        found = bisect_right(work_starts, stamp) - 1
        work = workloads[found] if found >= 0 else None
        if work is not None and work.end_utc is not None and stamp >= work.end_utc:
            work = None
        run = run_at(runs, run_starts, stamp)
        context = split, work.id if work else None, run.id if run else None
        elapsed = (stamp - previous.stamp).total_seconds() if previous else 0
        if context != previous_context or elapsed > (run.interval_seconds if run else interval) * 1.5:
            for trail in trails.values():
                trail.clear()
            previous = None
        values = {}
        for metric in METRICS:
            current_value = current.values.get(metric)
            prior_value = previous.values.get(metric) if previous else None
            change = current_value - prior_value if current_value is not None and prior_value is not None else None
            rate = change / elapsed if change is not None and elapsed > 0 else None
            fields = {metric: current_value, metric + "_change": change,
                      metric + "_rate": rate if rate is not None and isfinite(rate) else None}
            values.update((key, value) for key, value in fields.items() if columns is None or key in columns)
        for seconds, trail in trails.items():
            oldest = stamp - timedelta(seconds=seconds)
            while trail and trail[0].stamp < oldest:
                trail.popleft()
            trail.append(current)
            for metric, fields in rolling[seconds].items():
                series = [item.values[metric] for item in trail if metric in item.values]
                stats = distribution(series) if len(series) >= MIN_ROLLING_OBSERVATIONS else None
                for stat, key in fields:
                    values[key] = getattr(stats, "sample_stddev" if stat == "stddev" else stat) if stats else None
        yield DatasetRow(stamp, split, work.category if work else "unlabelled",
                         str(work.id) if work else None, run.id if run else None, values)
        previous, previous_context = current, context
