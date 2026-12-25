import time
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from threading import Lock

import psutil
from pydantic import AwareDatetime, BaseModel

from backend.intelligence import distribution
from backend.intelligence_models import Distribution

PERFORMANCE_WINDOW_SAMPLES = 60


def process_rss() -> int:
    return psutil.Process().memory_info().rss


class CollectorPerformanceReport(BaseModel):
    successful_samples: int
    window_limit: int
    start_utc: AwareDatetime | None
    end_utc: AwareDatetime | None
    observed_seconds: float | None
    collector_wall_ms: Distribution | None
    backend_cpu_pct_one_core: float | None
    backend_rss_bytes: int | None
    intervals_seconds: Distribution | None
    logical_cpus: int | None
    backend_cpu_pct_host: float | None
    stage_wall_ms: dict[str, Distribution]


@dataclass(frozen=True)
class Observation:
    timestamp_utc: datetime
    elapsed_clock: float
    sample_started: float
    process_cpu_seconds: float
    collector_wall_ms: float
    rss_bytes: int | None


class CollectorPerformance:
    def __init__(
        self, *, elapsed_clock: Callable[[], float] = time.monotonic,
        cpu_clock: Callable[[], float] = time.process_time,
        rss: Callable[[], int] = process_rss,
    ) -> None:
        self._elapsed_clock = elapsed_clock
        self._cpu_clock = cpu_clock
        self._rss = rss
        self._lock = Lock()
        self._observations: deque[Observation] = deque(maxlen=PERFORMANCE_WINDOW_SAMPLES)
        self._stages: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=PERFORMANCE_WINDOW_SAMPLES))
        self._logical_cpus = psutil.cpu_count()

    def record_stage(self, name: str, duration_seconds: float) -> None:
        with self._lock:
            self._stages[name].append(duration_seconds * 1000)

    def record(self, timestamp: datetime, collector_seconds: float, sample_started: float | None = None) -> None:
        elapsed = self._elapsed_clock()
        cpu_seconds = self._cpu_clock()
        try:
            rss_bytes = self._rss()
        except (OSError, psutil.Error):
            rss_bytes = None
        with self._lock:
            self._observations.append(Observation(
                timestamp, elapsed, elapsed if sample_started is None else sample_started,
                cpu_seconds, collector_seconds * 1000, rss_bytes,
            ))

    def report(self) -> CollectorPerformanceReport:
        with self._lock:
            data = tuple(self._observations)
            stages = {name: tuple(values) for name, values in self._stages.items()}
        first, last = (data[0], data[-1]) if data else (None, None)
        elapsed = last.elapsed_clock - first.elapsed_clock if first and last and len(data) > 1 else None
        cpu_pct = 100 * (last.process_cpu_seconds - first.process_cpu_seconds) / elapsed if first and last and elapsed else None
        return CollectorPerformanceReport(
            successful_samples=len(data), window_limit=PERFORMANCE_WINDOW_SAMPLES,
            start_utc=first.timestamp_utc if first else None, end_utc=last.timestamp_utc if last else None,
            observed_seconds=elapsed, collector_wall_ms=distribution([item.collector_wall_ms for item in data]),
            backend_cpu_pct_one_core=cpu_pct, backend_rss_bytes=last.rss_bytes if last else None,
            intervals_seconds=distribution([b.sample_started - a.sample_started for a, b in zip(data, data[1:])]),
            logical_cpus=self._logical_cpus,
            backend_cpu_pct_host=cpu_pct / self._logical_cpus if cpu_pct is not None and self._logical_cpus else None,
            stage_wall_ms={name: stats for name, values in stages.items() if (stats := distribution(values))},
        )
