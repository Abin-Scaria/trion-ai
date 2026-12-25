import ntpath
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import psutil

from agent.models import HostSample, ProcessSample

TOP_PROCESS_LIMIT = 10
SENSOR_ERRORS = (OSError, NotImplementedError, psutil.Error)


def utc_now() -> datetime:
    return datetime.now(UTC)


def executable_label(value: str | None) -> str | None:
    if not value:
        return None
    name = ntpath.basename(value)
    return re.sub(r"[^a-zA-Z0-9 ._()+-]", "_", name)[:80].strip(" .") or None


class WindowsCollector:
    def __init__(
        self,
        disk_volume: str,
        *,
        telemetry: Any = psutil,
        clock: Callable[[], datetime] = utc_now,
        monotonic: Callable[[], float] = time.monotonic,
        process_interval_seconds: float = 0,
        profile: Callable[[str, float], None] | None = None,
    ) -> None:
        self.disk_volume = disk_volume
        self.telemetry = telemetry
        self.clock = clock
        self.monotonic = monotonic
        self.process_interval_seconds = process_interval_seconds
        self.next_process_poll = float("-inf")
        self.profile = profile
        self.previous_network: tuple[float, int, int] | None = None
        self.previous_processes: dict[tuple[int, float], tuple[float, float]] = {}
        self.cpu_primed = False

    def measured[T](self, stage: str, read: Callable[[], T]) -> T:
        started = time.perf_counter()
        try:
            return read()
        finally:
            if self.profile is not None:
                self.profile(stage, time.perf_counter() - started)

    def collect(self) -> tuple[HostSample, list[ProcessSample] | None]:
        timestamp = self.clock().astimezone(UTC)
        flags: list[str] = []
        cpu_pct = None
        try:
            reading = self.measured("host_cpu", lambda: self.telemetry.cpu_percent(interval=None))
            if self.cpu_primed:
                cpu_pct = reading
            else:
                flags.append("cpu_warmup")
            self.cpu_primed = True
        except SENSOR_ERRORS:
            self.cpu_primed = False
            flags.append("cpu_unavailable")

        ram = None
        try:
            ram = self.measured("memory", self.telemetry.virtual_memory)
        except SENSOR_ERRORS:
            flags.append("ram_unavailable")

        disk = None
        try:
            disk = self.measured("disk", lambda: self.telemetry.disk_usage(self.disk_volume))
        except SENSOR_ERRORS:
            flags.append("disk_unavailable")

        rx, tx = self.measured("network", lambda: self.network_rates(flags))
        processes = None
        now = self.monotonic()
        if now >= self.next_process_poll:
            self.next_process_poll = now + self.process_interval_seconds
            processes = self.measured("process_enumeration", lambda: self.top_processes(flags))
        return HostSample(
            timestamp_utc=timestamp,
            cpu_pct=cpu_pct,
            ram_pct=ram.percent if ram is not None else None,
            ram_used_bytes=ram.total - ram.available if ram is not None else None,
            ram_total_bytes=ram.total if ram is not None else None,
            disk_volume=self.disk_volume,
            disk_used_bytes=disk.used if disk is not None else None,
            disk_total_bytes=disk.total if disk is not None else None,
            network_rx_bytes_per_sec=rx,
            network_tx_bytes_per_sec=tx,
            quality_flags=flags,
        ), processes

    def network_rates(self, flags: list[str]) -> tuple[float | None, float | None]:
        try:
            counters = self.telemetry.net_io_counters(nowrap=False)
        except SENSOR_ERRORS:
            counters = None
        previous = self.previous_network
        if counters is None:
            self.previous_network = None
            flags.append("network_unavailable")
            return None, None

        now = self.monotonic()
        rx, tx = counters.bytes_recv, counters.bytes_sent
        self.previous_network = now, rx, tx
        if previous is None:
            flags.append("network_warmup")
            return None, None
        before, previous_rx, previous_tx = previous
        elapsed = now - before
        if elapsed <= 0 or rx < previous_rx or tx < previous_tx:
            flags.append("network_counter_discontinuity")
            return None, None
        return (rx - previous_rx) / elapsed, (tx - previous_tx) / elapsed

    def top_processes(self, flags: list[str]) -> list[ProcessSample]:
        current: dict[tuple[int, float], tuple[float, float]] = {}
        samples: list[ProcessSample] = []
        partial = False
        try:
            self.telemetry.process_iter.cache_clear()
            for process in self.telemetry.process_iter(
                ["pid", "name", "create_time", "cpu_times", "memory_info"]
            ):
                info = process.info
                pid = info["pid"]
                if pid == 0:  # Windows accounts for idle CPU under PID 0.
                    continue
                created, times, memory = info["create_time"], info["cpu_times"], info["memory_info"]
                partial |= any(value is None for value in (created, times, memory, info["name"]))
                cpu_pct = None
                if created is not None and times is not None:
                    identity = (pid, created)
                    now = self.monotonic()
                    total = times.user + times.system
                    previous = self.previous_processes.get(identity)
                    current[identity] = now, total
                    if previous is not None and now > previous[0] and total >= previous[1]:
                        cpu_pct = 100 * (total - previous[1]) / (now - previous[0])
                if cpu_pct is not None or memory is not None:
                    samples.append(ProcessSample(
                        pid=pid,
                        executable=executable_label(info["name"]),
                        cpu_pct=cpu_pct,
                        rss_bytes=memory.rss if memory is not None else None,
                    ))
        except SENSOR_ERRORS:
            partial = True
        self.previous_processes = current
        if partial:
            flags.append("processes_partial")
        if not samples:
            flags.append("processes_unavailable")
        elif any(sample.cpu_pct is None for sample in samples):
            flags.append("process_cpu_partial")
        samples.sort(key=lambda sample: (
            -(sample.cpu_pct or 0), -(sample.rss_bytes or 0), sample.pid
        ))
        return samples[:TOP_PROCESS_LIMIT]
