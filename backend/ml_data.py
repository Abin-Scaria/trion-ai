"""Reconstruct frozen baseline partitions and plan later chronological holdouts."""
import math
from bisect import bisect_left
from dataclasses import replace
from datetime import datetime
from pydantic import BaseModel

from backend.baseline_models import BaselineArtifact, BaselineProfile
from backend.baseline_stats import COLUMNS, valid
from backend.features import TICK, DatasetRow, Split, SplitSummary, extract
from backend.intelligence import distribution
from backend.intelligence_models import Distribution
from backend.preparation import Source, read_source
from backend.storage import SQLiteRepository

MAX_ROWS = 180_000


class FeatureAudit(BaseModel):
    feature: str
    unit: str
    missing_or_invalid: int
    zero_count: int
    distribution: Distribution | None
    crossings: int
    sole_crossings: int


class PartitionAudit(BaseModel):
    split: Split
    rows: int
    scoreable: int
    any_crossings: int
    multiple_crossings: int
    features: list[FeatureAudit]


class BaselineAudit(BaseModel):
    baseline_version: str
    replay_complete: bool
    threshold: float
    owner_labelled_rows: int
    training_correlations: dict[str, float]
    near_zero_scale_features: list[str]
    partitions: list[PartitionAudit]


def projected(source: Source, split: Split, columns: frozenset[str], windows: tuple[int, ...], interval: float) -> list[DatasetRow]:
    return [replace(row, split=split) for row in extract(
        source.observations, source.workloads, source.run_windows, windows, interval, columns=columns, partition=False,
    )]


def replay_partition(repository: SQLiteRepository, baseline: BaselineArtifact,
                     partition: SplitSummary) -> tuple[list[DatasetRow], bool]:
    if partition.first_utc is None or partition.last_utc is None:
        return [], partition.rows == 0
    source = read_source(repository, partition.first_utc, partition.last_utc + TICK, limit=MAX_ROWS)
    rows = projected(source, partition.split, COLUMNS, tuple(baseline.rolling_windows_seconds), baseline.sample_interval_seconds)
    return rows, len(rows) == partition.rows and not source.truncated


def audit_partition(split: Split, rows: list[DatasetRow], profile: BaselineProfile, threshold: float) -> PartitionAudit:
    columns: dict[str, list[float]] = {item.feature: [] for item in profile.features}
    hits = dict.fromkeys(columns, 0)
    sole = dict.fromkeys(columns, 0)
    scoreable = any_crossings = multiple = 0
    for row in rows:
        entries = [(feature, row.features.get(feature.feature)) for feature in profile.features]
        scores = []
        for feature, value in entries:
            if valid(value):
                columns[feature.feature].append(value)
                score = abs((value - feature.median) / feature.scale)
                if math.isfinite(score):
                    scores.append((feature.feature, score))
        if len(scores) != len(entries):
            continue
        scoreable += 1
        crossed = [name for name, score in scores if score >= threshold]
        any_crossings += bool(crossed)
        multiple += len(crossed) > 1
        for name in crossed:
            hits[name] += 1
        if len(crossed) == 1:
            sole[crossed[0]] += 1
    return PartitionAudit(
        split=split, rows=len(rows), scoreable=scoreable, any_crossings=any_crossings, multiple_crossings=multiple,
        features=[FeatureAudit(
            feature=item.feature, unit=item.unit, missing_or_invalid=len(rows) - len(columns[item.feature]),
            zero_count=columns[item.feature].count(0), distribution=distribution(columns[item.feature]),
            crossings=hits[item.feature], sole_crossings=sole[item.feature],
        ) for item in profile.features],
    )


def audit_baseline(repository: SQLiteRepository, baseline: BaselineArtifact,
                   profile: BaselineProfile) -> tuple[BaselineAudit, list[DatasetRow]]:
    audit = []
    train = []
    complete = True
    labelled = 0
    for partition in baseline.splits:
        rows, exact = replay_partition(repository, baseline, partition)
        complete &= exact
        if partition.split == "train":
            train = rows
        labelled += sum(row.workload_session_id is not None and row.workload != "unlabelled" for row in rows)
        audit.append(audit_partition(partition.split, rows, profile, baseline.configuration.threshold))
    for report in baseline.evaluations:
        if report.context == "general":
            for old in (report.validation, report.test):
                fresh = next(item for item in audit if item.split == old.split)
                complete &= old.scored_rows == fresh.scoreable and (
                    old.threshold_crossings is None or old.threshold_crossings == fresh.any_crossings
                )
    return BaselineAudit(
        baseline_version=str(baseline.version), replay_complete=complete, threshold=baseline.configuration.threshold,
        owner_labelled_rows=labelled,
        training_correlations={f"{item.feature} / {item.correlated_with}": item.correlation
                               for item in baseline.decisions if item.correlation is not None},
        near_zero_scale_features=[item.feature for item in profile.features
                                 if item.mad <= max(1e-9, 1e-6 * max(item.median, item.p95))],
        partitions=audit,
    ), train


def fresh_cut(source: Source, interval: float) -> datetime | None:
    stamps = [item.stamp for item in source.observations]
    blocked = bytearray(len(stamps))
    session_edges = set()
    for session in source.workloads:
        start = bisect_left(stamps, session.start_utc)
        end = bisect_left(stamps, session.end_utc or source.end)
        session_edges.update((start, end))
        if end > start + 1:
            blocked[start + 1:end] = b"\x01" * (end - start - 1)
    choices = [index for index in range(1, len(stamps)) if not blocked[index]]
    if not choices:
        return None
    center = len(stamps) // 2
    near_boundary = [index for index in choices if abs(index - center) <= max(1, len(stamps) * 0.03)
                     and (index in session_edges or (stamps[index] - stamps[index - 1]).total_seconds() > interval * 1.5)]
    return stamps[min(near_boundary or choices, key=lambda index: (abs(index - center), index))]


def split_fresh(source: Source, cut: datetime | None, columns: frozenset[str],
                windows: tuple[int, ...], interval: float) -> dict[str, list[DatasetRow]]:
    if cut is None:
        return {"validation": projected(source, "validation", columns, windows, interval), "test": []}
    index = bisect_left([item.stamp for item in source.observations], cut)
    return {
        "validation": projected(replace(source, observations=source.observations[:index]), "validation", columns, windows, interval),
        "test": projected(replace(source, observations=source.observations[index:]), "test", columns, windows, interval),
    }


def context_rows(rows: list[DatasetRow], context: str) -> list[DatasetRow]:
    return rows if context == "general" else [
        row for row in rows if row.workload_session_id is not None and row.workload == context
    ]


def supported(rows: list[DatasetRow], interval: float) -> float:
    if not rows:
        return 0.0
    return interval + sum(min(interval, (b.timestamp_utc - a.timestamp_utc).total_seconds()) for a, b in zip(rows, rows[1:]))
