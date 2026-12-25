import logging
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event

import msvcrt

from agent.models import HostSample, ProcessSample
from backend.performance import CollectorPerformance
from backend.storage import SQLiteRepository

LOGGER = logging.getLogger(__name__)


@contextmanager
def collector_lock(database_path: Path) -> Iterator[None]:
    lock_path = database_path.with_name(database_path.name + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    # Windows releases the byte-range lock when the process exits.
    with lock_path.open("a+b") as handle:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            raise RuntimeError("Cannot acquire the collector lock for this database") from error
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def sample_until_stopped(
    stop: Event,
    collect: Callable[[], tuple[HostSample, list[ProcessSample] | None]],
    repository: SQLiteRepository,
    device_id: str,
    clock: Callable[[], datetime],
    interval_seconds: float,
    retention: timedelta,
    performance: CollectorPerformance | None = None,
    run_id: int | None = None,
) -> None:
    while not stop.is_set():
        started = time.monotonic()
        collector_start = time.perf_counter()
        try:
            sample, processes = collect()
            collector_seconds = time.perf_counter() - collector_start
            write_start = time.perf_counter()
            repository.record(device_id, sample, processes, clock() - retention, run_id)
            if performance is not None:
                performance.record_stage("sqlite_write", time.perf_counter() - write_start)
                performance.record(sample.timestamp_utc, collector_seconds, collector_start)
        except (sqlite3.Error, OSError):
            LOGGER.warning("Telemetry sampling or storage failed. The next interval will retry.")
        remaining = interval_seconds - (time.monotonic() - started)
        # Skip a missed interval rather than building a backlog.
        stop.wait(remaining if remaining > 0 else interval_seconds)
