"""Prepare timestamped resource series without filling outages or missing measurements."""
import math
from bisect import bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from sqlite3 import Row

from backend.features import monitoring_windows, run_at
from backend.forecast_models import ForecastHistory, ForecastRequest, HistoryPoint, Resource, ResourceHistory
from backend.intelligence import metadata_flags, timestamp_utc, valid_measurement
from backend.sessions import SessionRepository
from backend.storage import SQLiteRepository

MAX_ROWS = 250_000
RESOURCES: tuple[Resource, ...] = ("cpu", "ram", "storage")
METRIC_KEYS = {"cpu": "cpu_pct", "ram": "ram_pct", "storage": "disk_used_bytes"}
CHART_POINTS = 240


@dataclass(frozen=True)
class Reading:
    stamp: datetime
    values: dict[str, float]
    volume: str
    capacity: int | None
    run_id: int | None
    workload_id: str | None
    interval: float


@dataclass(frozen=True)
class Point:
    stamp: datetime  # Closing edge. All contributing measurements precede this timestamp.
    value: float
    segment: int
    observations: int
    capacity: int | None = None
    volume: str | None = None


@dataclass(frozen=True)
class Series:
    resource: Resource
    width: int
    points: list[Point]
    latest: Reading | None
    missing: int
    gaps: int
    segment: int = 0


def read_series(
    repository: SQLiteRepository, start: datetime, end: datetime, configuration: ForecastRequest, interval: float,
) -> tuple[list[Series], bool, list[tuple[datetime, datetime | None]]]:
    workloads, runs, context_capped = SessionRepository(repository).context_windows(start, end)
    work_starts = [item.start_utc for item in workloads]
    run_windows = monitoring_windows(runs, start, end)
    run_starts = [item.start for item in run_windows]
    readings = []
    previous = None
    truncated = context_capped
    with repository.analysis_rows(start, end, MAX_ROWS + 1) as rows:
        for index, row in enumerate(rows):
            if index == MAX_ROWS:
                truncated = True
                break
            stamp = timestamp_utc(row["timestamp_utc"])
            if stamp is None or stamp == previous:
                continue
            previous = stamp
            found = bisect_right(work_starts, stamp) - 1
            owner = workloads[found] if found >= 0 else None
            if owner and owner.end_utc is not None and stamp >= owner.end_utc:
                owner = None
            run = run_at(run_windows, run_starts, stamp)
            readings.append(read_row(row, stamp, run.id if run else None,
                                     str(owner.id) if owner else None, run.interval_seconds if run else interval))
    series = [aggregate(
        readings, resource, configuration.storage_bucket_minutes * 60 if resource == "storage"
        else configuration.utilization_bucket_seconds, end,
    ) for resource in RESOURCES]
    return series, truncated, [(item.start_utc, item.end_utc) for item in workloads]


def read_row(row: Row, stamp: datetime, run_id: int | None, workload: str | None, interval: float) -> Reading:
    flags = metadata_flags(row)
    capacity = row["disk_total_bytes"]
    capacity = capacity if valid_measurement("disk_total_bytes", capacity) else None
    values = {}
    if "invalid_quality_flags" not in flags:
        for resource, key in METRIC_KEYS.items():
            value = row[key]
            if not valid_measurement(key, value):
                continue
            if resource == "cpu" and flags & {"cpu_unavailable", "cpu_warmup"}:
                continue
            if resource == "ram" and "ram_unavailable" in flags:
                continue
            if resource == "storage" and (
                capacity is None or value > capacity or "disk_unavailable" in flags
            ):
                continue
            values[key] = float(value)
    return Reading(stamp, values, row["disk_volume"], capacity, run_id, workload, interval)


def bucket_end(stamp: datetime, seconds: int) -> datetime:
    return datetime.fromtimestamp((math.floor(stamp.timestamp() / seconds) + 1) * seconds, UTC)


def comparable(previous: Reading, new: Reading, resource: Resource, width: int) -> bool:
    elapsed = (new.stamp - previous.stamp).total_seconds()
    if resource != "storage":
        return elapsed <= max(previous.interval, new.interval) * 3 and (
            previous.run_id, previous.workload_id
        ) == (new.run_id, new.workload_id)
    jump = abs(new.values["disk_used_bytes"] - previous.values["disk_used_bytes"])
    return (
        previous.volume == new.volume and previous.capacity == new.capacity
        and elapsed <= 2 * width and jump <= max(512 * 2**20, (new.capacity or 0) * 0.01)
    )


def aggregate(readings: Iterable[Reading], resource: Resource, width: int, as_of: datetime) -> Series:
    points: dict[datetime, Point] = {}
    previous = latest = None
    edge = None
    segment = missing = gaps = 0
    values: list[float] = []
    key = METRIC_KEYS[resource]

    def flush() -> None:
        if previous is None or edge is None or edge > as_of or not values:
            return
        minimum = 1 if resource == "storage" else max(1, math.ceil(width / previous.interval / 2))
        if len(values) >= minimum:
            value = values[-1] if resource == "storage" else math.fsum(values) / len(values)
            points[edge] = Point(edge, value, segment, len(values), previous.capacity if resource == "storage" else None,
                                 previous.volume if resource == "storage" else None)

    for reading in readings:
        latest = reading
        if key not in reading.values:
            missing += 1
            continue
        next_edge = bucket_end(reading.stamp, width)
        broken = previous is not None and not comparable(previous, reading, resource, width)
        if next_edge != edge or broken:
            flush()
            values = []
            edge = next_edge
        if broken:
            segment += 1
            gaps += 1
        values.append(reading.values[key])
        previous = reading
    flush()
    return Series(resource, width, list(points.values()), latest, missing, gaps, segment)


def history(series: Sequence[Series], start: datetime, end: datetime, truncated: bool) -> ForecastHistory:
    resources = []
    for item in series:
        latest = item.latest
        resource = item.resource
        value = latest.values.get(METRIC_KEYS[resource]) if latest else None
        capacity = latest.capacity if latest and resource == "storage" and value is not None else None
        resources.append(ResourceHistory(
            resource=resource, unit="bytes" if resource == "storage" else "percent",
            bucket_seconds=item.width, observed_utc=latest.stamp if latest and value is not None else None, observed_value=value,
            capacity_bytes=capacity, available_bytes=capacity - int(value) if capacity is not None and value is not None else None,
            volume=latest.volume if latest and capacity is not None else None,
            missing_readings=item.missing, gap_count=item.gaps,
            points=[HistoryPoint(timestamp_utc=point.stamp, value=point.value, observations=point.observations,
                                 segment=point.segment) for point in item.points[-CHART_POINTS:]],
        ))
    return ForecastHistory(start_utc=start, end_utc=end, truncated=truncated, resources=resources)


def fresh_cuts(
    points: Sequence[Point], start: datetime, end: datetime, workloads: list[tuple[datetime, datetime | None]],
) -> tuple[datetime, datetime]:
    stamps = [point.stamp for point in points if start < point.stamp <= end]
    if not stamps:
        return end, end
    choices = [stamp for stamp in stamps if all(not (a < stamp < (b or end)) for a, b in workloads)]
    if len(choices) < 2:
        return end, end
    a = min(choices[:-1], key=lambda value: abs(value - stamps[int(len(stamps) * 0.4)]))
    b = min((value for value in choices if value > a),
            key=lambda value: abs(value - stamps[int(len(stamps) * 0.7)]))
    return a, b
