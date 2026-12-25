"""Explicit loopback benchmark of the existing collector and normal dashboard traffic."""
import argparse
import json
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
from uuid import uuid4

import psutil
from pydantic import AwareDatetime, BaseModel

from backend.intelligence import distribution
from backend.intelligence_models import Distribution
from backend.performance import CollectorPerformanceReport


class PerformanceRun(BaseModel):
    started_utc: AwareDatetime
    ended_utc: AwareDatetime
    elapsed_seconds: float
    dashboard_rounds: int
    request_failures: int
    logical_cpus: int | None
    backend_cpu_pct_one_core: float
    backend_cpu_pct_host: float | None
    rss_bytes: Distribution
    latency_ms: dict[str, Distribution]
    collector: CollectorPerformanceReport
    conditions: list[str]


def profile_path(database: Path) -> Path:
    return database.parent / (database.stem + "-evaluation") / "performance.json"


def request(port: int, path: str) -> tuple[float, bytes]:
    start = time.perf_counter()
    with urlopen(f"http://127.0.0.1:{port}" + path, timeout=4) as response:
        payload = response.read(2_000_001)
        if response.status != 200 or len(payload) > 2_000_000:
            raise OSError("Unexpected loopback API response.")
    return (time.perf_counter() - start) * 1_000, payload


def measure(pid: int, port: int, seconds: int) -> PerformanceRun:
    process = psutil.Process(pid)
    if not any(item.status == psutil.CONN_LISTEN and tuple(item.laddr) == ("127.0.0.1", port)
               for item in process.net_connections(kind="tcp")):
        raise ValueError("The specified process is not listening on the TRION loopback port.")
    if json.loads(request(port, "/health")[1])["status"] != "ok":
        raise ValueError("The TRION collector is unavailable.")
    identity = process.create_time()
    start = time.monotonic()
    started = datetime.now(UTC)
    initial = process.cpu_times()
    elapsed = 0.0
    tally: dict[str, list[float]] = defaultdict(list)
    rounds = failures = 0
    memory: list[float] = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        while elapsed < seconds:
            tick = time.monotonic()
            end = datetime.now(UTC)
            query = urlencode({"start": (end - timedelta(minutes=15)).isoformat(), "end": end.isoformat(), "limit": 1000})
            paths = {"health": "/health", "latest": "/api/v1/metrics/latest",
                     "history": "/api/v1/metrics/history?" + query, "processes": "/api/v1/processes/top"}
            if rounds % 6 == 0:
                paths["quality_report"] = "/api/v1/intelligence/report?days=14"
            calls = {name: pool.submit(request, port, path) for name, path in paths.items()}
            for name, call in calls.items():
                try:
                    tally[name].append(call.result()[0])
                except OSError:
                    failures += 1
            memory.append(float(process.memory_info().rss))
            rounds += 1
            time.sleep(max(0, min(5 - (time.monotonic() - tick), seconds - (time.monotonic() - start))))
            elapsed = time.monotonic() - start
    final = process.cpu_times()
    if psutil.Process(pid).create_time() != identity:
        raise ValueError("The backend identity changed during measurement.")
    cpu = 100 * (final.user + final.system - initial.user - initial.system) / elapsed
    cpus = psutil.cpu_count()
    ended = datetime.now(UTC)
    rolling = CollectorPerformanceReport.model_validate_json(request(port, "/api/v1/intelligence/collector")[1])
    return PerformanceRun(
        started_utc=started, ended_utc=ended, elapsed_seconds=elapsed, dashboard_rounds=rounds,
        request_failures=failures, logical_cpus=cpus, backend_cpu_pct_one_core=cpu,
        backend_cpu_pct_host=cpu / cpus if cpus else None, rss_bytes=distribution(memory),
        latency_ms={name: stats for name, values in tally.items() if (stats := distribution(values))},
        collector=rolling,
        conditions=[
            "Concurrent health, latest, 15-minute history and top-process reads every five seconds.",
            "A 14-day quality report every sixth round. Other desktop and dashboard activity was uncontrolled.",
            "Collector and stage distributions are the backend's bounded rolling report at the end of the run.",
        ],
    )


def main() -> None:
    from backend.api import DEFAULT_DATABASE

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", required=True, type=int)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--seconds", type=int, default=300)
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    args = parser.parse_args()
    if not 60 <= args.seconds <= 900 or not 1 <= args.port <= 65535:
        parser.error("Choose a run of 60–900 seconds and a valid loopback port.")
    result = measure(args.pid, args.port, args.seconds)
    destination = profile_path(args.database.resolve())
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".profile-{uuid4().hex}.tmp")
    temporary.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    temporary.replace(destination)
    print(f"Saved {result.elapsed_seconds:.1f} s profile, {result.dashboard_rounds} rounds, {result.request_failures} failures.")


if __name__ == "__main__":
    main()
