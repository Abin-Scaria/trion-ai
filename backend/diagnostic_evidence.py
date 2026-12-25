"""Bounded input collection and metric validation, independent of diagnostic rules."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from urllib.parse import urlencode

from agent.collector import executable_label
from agent.models import HostSample, ProcessSample
from backend.diagnostic_models import (
    Evidence, Freshness, Metric, Observation, ProcessEvidence, ProcessReading, Unit,
)
from backend.intelligence import NETWORK_FLAGS, valid_measurement
from backend.intelligence_integration import UnifiedIntelligence
from backend.performance import CollectorPerformanceReport

MAX_ROWS = 4096
TICK = timedelta(microseconds=1)
METRICS: dict[Metric, tuple[Unit, str, frozenset[str]]] = {
    "cpu": ("percent", "cpu_pct", frozenset({"cpu_warmup", "cpu_unavailable"})),
    "memory": ("percent", "ram_pct", frozenset({"ram_unavailable"})),
    "memory_used": ("bytes", "ram_used_bytes", frozenset({"ram_unavailable"})),
    "storage_free": ("bytes", "disk_used_bytes", frozenset({"disk_unavailable"})),
    "storage_used": ("bytes", "disk_used_bytes", frozenset({"disk_unavailable"})),
    "network_rx": ("bytes_per_second", "network_rx_bytes_per_sec", frozenset(NETWORK_FLAGS)),
    "network_tx": ("bytes_per_second", "network_tx_bytes_per_sec", frozenset(NETWORK_FLAGS)),
}


def freshness(timestamp: datetime | None, now: datetime, interval: float) -> Freshness:
    if timestamp is None:
        return "unavailable"
    return "current" if 0 <= (now - timestamp).total_seconds() <= 3 * interval else "stale"


def capacity(sample: HostSample, prefix: Literal["ram", "disk"]) -> int | None:
    total: int | None = getattr(sample, prefix + "_total_bytes")
    used: int | None = getattr(sample, prefix + "_used_bytes")
    if (prefix + "_unavailable" in sample.quality_flags or total is None or used is None
            or total <= 0 or not 0 <= used <= total):
        return None
    return total


def observation(metric: Metric, sample: HostSample | None, now: datetime, interval: float) -> Observation:
    unit, field, bad_flags = METRICS[metric]
    timestamp = sample.timestamp_utc if sample else None
    flags = sorted(bad_flags.intersection(sample.quality_flags)) if sample else []
    value = getattr(sample, field) if sample else None
    if sample and not flags and value is not None:
        group = "ram" if metric == "memory_used" else "disk"
        is_capacity_metric = metric in ("memory_used", "storage_used", "storage_free")
        if not valid_measurement(field, value) or (is_capacity_metric and capacity(sample, group) is None):
            flags.append("invalid_measurement")
        elif metric == "storage_free" and sample.disk_total_bytes is not None:
            value = sample.disk_total_bytes - value
    accepted = value if not flags else None
    return Observation(metric=metric, value=accepted, unit=unit, observed_utc=timestamp,
                       freshness=freshness(timestamp, now, interval),
                       quality="valid" if accepted is not None else "unavailable", flags=flags)


def process_snapshot(
    source: tuple[HostSample, list[ProcessSample]] | None,
    now: datetime,
    process_interval: float,
) -> ProcessEvidence:
    if source is None:
        return ProcessEvidence(observation_utc=None, freshness="unavailable", quality="unavailable")
    sample, rows = source
    flags = sorted(set(flag for flag in sample.quality_flags if flag.startswith("process")))
    process_rows = []
    for row in rows[:10]:
        if row.pid <= 0:
            continue
        cpu = row.cpu_pct if valid_measurement("process_one_core", row.cpu_pct) else None
        rss = row.rss_bytes if valid_measurement("rss_bytes", row.rss_bytes) else None
        if cpu is not None or rss is not None:
            process_rows.append(ProcessReading(pid=row.pid, executable=executable_label(row.executable),
                                               cpu_pct_one_core=cpu, rss_bytes=rss))
    partial = bool(flags) or any(
        row.cpu_pct_one_core is None or row.rss_bytes is None or row.executable is None for row in process_rows
    )
    return ProcessEvidence(
        observation_utc=sample.timestamp_utc, freshness=freshness(sample.timestamp_utc, now, process_interval),
        quality="unavailable" if not process_rows else "partial" if partial else "valid",
        flags=flags, processes=process_rows,
    )


def history_reference(identifier: str, label: str, start: datetime, end: datetime, available: bool) -> Evidence:
    query = urlencode({"start": start.isoformat(), "end": (end + TICK).isoformat(), "limit": 1000})
    return Evidence(id=identifier, label=label, endpoint="/api/v1/metrics/history?" + query,
                    start_utc=start, end_utc=end, available=available)


@dataclass(frozen=True)
class DiagnosticEvidence:
    unified: UnifiedIntelligence
    history: tuple[HostSample, ...]
    history_capped: bool
    processes: ProcessEvidence
    collector: CollectorPerformanceReport
    worker_running: bool
    interval: float
    process_interval: float

    @property
    def now(self) -> datetime:
        return self.unified.as_of_utc

    @property
    def latest(self) -> HostSample | None:
        return self.unified.latest
