import time
from collections import Counter, OrderedDict
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from threading import Lock

from backend.features import (
    FEATURE_SCHEMA, SPLITS, TICK, DatasetRow, FeatureAvailability, Observation, PreparationSummary,
    RunWindow, SplitSummary, extract, feature_units, monitoring_windows, session_coverage, validated_observations,
)
from backend.intelligence_service import AnalysisBusy, CACHE_SECONDS
from backend.sessions import MonitoringRun, SessionRepository, WorkloadSession
from backend.storage import SQLiteRepository

MAX_FEATURE_ROWS = 12_000
CACHE_ENTRIES = 8


@dataclass(frozen=True)
class Source:
    start: datetime
    end: datetime
    observations: list[Observation]
    workloads: list[WorkloadSession]
    runs: list[MonitoringRun]
    run_windows: list[RunWindow]
    duplicates: int
    invalid: int
    truncated: bool


def read_source(repository: SQLiteRepository, start: datetime, end: datetime, limit: int = MAX_FEATURE_ROWS) -> Source:
    with repository.analysis_rows(start, end, limit + 1) as rows:
        observations, duplicates, invalid, truncated = validated_observations(rows, limit)
    if truncated and observations:
        end = min(end, observations[-1].stamp + TICK)
    workloads, runs, context_capped = SessionRepository(repository).context_windows(start, end)
    return Source(start, end, observations, workloads, runs, monitoring_windows(runs, start, end),
                  duplicates, invalid, truncated or context_capped)


def dataset_rows(source: Source, windows: Sequence[int], interval: float) -> Iterator[DatasetRow]:
    return extract(source.observations, source.workloads, source.run_windows, windows, interval)


def summarize(source: Source, windows: Sequence[int], interval: float, run_id: int | None) -> PreparationSummary:
    available: Counter[str] = Counter()
    training: Counter[str] = Counter()
    splits = {name: SplitSummary(split=name, rows=0, complete_rows=0, first_utc=None, last_utc=None) for name in SPLITS}
    labelled = 0
    for row in dataset_rows(source, windows, interval):
        split = splits[row.split]
        split.rows += 1
        split.first_utc = split.first_utc or row.timestamp_utc
        split.last_utc = row.timestamp_utc
        valid = [key for key, value in row.features.items() if value is not None]
        available.update(valid)
        if row.split == "train":
            training.update(valid)
        split.complete_rows += len(valid) == len(row.features)
        labelled += row.workload_session_id is not None
    if not source.observations:
        state = "insufficient_data"
    elif not source.truncated and all(split.complete_rows > 0 for split in splits.values()):
        state = "prepared"
    else:
        state = "preliminary"
    return PreparationSummary(
        schema_version=FEATURE_SCHEMA, state=state, start_utc=source.start, end_utc=source.end,
        windows_seconds=list(windows), valid_timestamps=len(source.observations), duplicate_rows=source.duplicates,
        invalid_timestamps=source.invalid, owner_labelled_rows=labelled, sample_limit=MAX_FEATURE_ROWS,
        truncated=source.truncated,
        coverage=session_coverage(source.observations, source.runs, source.run_windows,
                                  source.start, source.end, interval, run_id),
        features=[FeatureAvailability(name=key, unit=unit, available_rows=available[key], training_rows=training[key])
                  for key, unit in feature_units(windows).items()],
        splits=list(splits.values()),
    )


class PreparationService:
    def __init__(self, repository: SQLiteRepository, clock: Callable[[], datetime], interval: float) -> None:
        self.repository = repository
        self.clock = clock
        self.interval = interval
        self.lock = Lock()
        self.cache: OrderedDict[tuple[int, tuple[int, ...]], tuple[float, PreparationSummary]] = OrderedDict()

    def report(self, days: int, windows: tuple[int, ...], run_id: int) -> PreparationSummary:
        if not self.lock.acquire(blocking=False):
            raise AnalysisBusy
        try:
            key = days, windows
            if key in self.cache:
                stamp, report = self.cache[key]
                if time.monotonic() - stamp < CACHE_SECONDS:
                    self.cache.move_to_end(key)
                    return report
            end = self.clock()
            source = read_source(self.repository, end - timedelta(days=days), end)
            result = summarize(source, windows, self.interval, run_id)
            self.cache[key] = time.monotonic(), result
            self.cache.move_to_end(key)
            if len(self.cache) > CACHE_ENTRIES:
                self.cache.popitem(last=False)
            return result
        finally:
            self.lock.release()
