from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from threading import Event
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient

from agent.models import HostSample, ProcessSample
from backend.api import Settings, create_app
from backend.sampling import collector_lock, sample_until_stopped
from backend.storage import SQLiteRepository

NOW = datetime(2026, 12, 7, 12, tzinfo=UTC)


def sample(timestamp: datetime) -> HostSample:
    return HostSample(
        timestamp_utc=timestamp, cpu_pct=3, ram_pct=40, ram_used_bytes=40, ram_total_bytes=100,
        disk_volume="C:\\", disk_used_bytes=50, disk_total_bytes=100,
        network_rx_bytes_per_sec=None, network_tx_bytes_per_sec=None,
        quality_flags=["network_warmup"],
    )


def test_storage_retention_and_restart(database_path: Path) -> None:
    repository = SQLiteRepository(database_path)
    cutoff = NOW - timedelta(days=14)
    device = repository.initialize(NOW, cutoff)
    old = sample(cutoff - timedelta(microseconds=1))
    boundary = sample(cutoff.astimezone(timezone(timedelta(hours=5, minutes=30))))
    repository.record(device, old, [], old.timestamp_utc)
    repository.record(device, boundary, [], old.timestamp_utc)

    restarted = SQLiteRepository(database_path)
    assert restarted.initialize(NOW, cutoff) == device
    assert restarted.history(old.timestamp_utc, NOW, 10) == [boundary]
    assert restarted.history(old.timestamp_utc, cutoff, 10) == []

    process = ProcessSample(pid=9, executable="test.exe", cpu_pct=None, rss_bytes=20)
    restarted.record(device, sample(NOW), [process], NOW - timedelta(days=1))
    assert restarted.history(old.timestamp_utc, NOW + timedelta(seconds=1), 10) == [sample(NOW)]
    assert restarted.latest_processes() == (sample(NOW), [process])
    with restarted.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM latest_processes").fetchone()[0] == 1


def test_worker_recovers_and_uses_configured_retention(database_path: Path) -> None:
    repository = SQLiteRepository(database_path)
    device = repository.initialize(NOW, NOW - timedelta(days=14))
    repository.record(device, sample(NOW - timedelta(days=2)), [], NOW - timedelta(days=14))
    stop = Event()
    calls = 0

    def collect() -> tuple[HostSample, list[ProcessSample]]:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError("Test sensor error")
        stop.set()
        return sample(NOW), []

    sample_until_stopped(stop, collect, repository, device, lambda: NOW, 0.01, timedelta(days=1))
    assert calls == 2
    assert repository.history(NOW - timedelta(days=14), NOW + timedelta(seconds=1), 10) == [sample(NOW)]


def test_single_database_collector_lock(database_path: Path) -> None:
    with collector_lock(database_path):
        with pytest.raises(RuntimeError, match="collector lock"):
            with collector_lock(database_path):
                pytest.fail("The second collector acquired the lock")
    with collector_lock(database_path):
        assert database_path.parent.is_dir()


def test_api_lifecycle_empty_fresh_stale_and_bounded_history(database_path: Path) -> None:
    can_collect = Event()
    now = [NOW]
    count = 0
    process = ProcessSample(pid=7, executable="test.exe", cpu_pct=3.0, rss_bytes=40)

    def collect() -> tuple[HostSample, list[ProcessSample]]:
        nonlocal count
        assert can_collect.wait(10)
        timestamp = NOW + timedelta(seconds=count)
        count += 1
        return sample(timestamp), [process]

    settings = Settings(database_path=database_path, disk_volume="C:\\", sample_interval_seconds=1)
    app = create_app(settings, collect=collect, clock=lambda: now[0])
    start = NOW.isoformat()
    end = (NOW + timedelta(hours=1)).isoformat()
    history = "/api/v1/metrics/history"
    latest = "/api/v1/metrics/latest"
    top = "/api/v1/processes/top"
    with TestClient(app, base_url="http://127.0.0.1") as client:
        try:
            health = client.get("/health").json()
            assert health["status"] == "collecting"
            assert health["sample_interval_seconds"] == 1
            for path in (latest, top):
                response = client.get(path)
                assert response.status_code == 503
                assert response.json()["detail"]["code"] == "no_samples"
        finally:
            can_collect.set()

        deadline = monotonic() + 5
        while monotonic() < deadline:
            response = client.get(history, params={"start": start, "end": end, "limit": 1})
            response.raise_for_status()
            if response.json()["truncated"]:
                break
            sleep(0.025)
        assert response.json()["truncated"]
        assert len(response.json()["samples"]) == 1
        now[0] = NOW + timedelta(seconds=1)
        assert client.get("/health").json()["status"] == "ok"
        assert client.get(latest).json()["stale"] is False
        assert client.get(top, params={"limit": 1}).json()["processes"] == [process.model_dump()]
        now[0] = NOW + timedelta(minutes=10)
        assert client.get(latest).json()["stale"] is True
        assert client.get("/health").json()["status"] == "stale"

        for params in (
            {"start": start, "end": start},
            {"start": start, "end": (NOW + timedelta(days=15)).isoformat()},
            {"start": "2026-12-07T12:00:00", "end": end},
            {"start": "0001-01-01T00:00:00+01:00", "end": end},
            {"start": start, "end": end, "limit": 1001},
        ):
            assert client.get(history, params=params).status_code == 422
        assert client.get(top, params={"limit": 11}).status_code == 422
        assert client.get("/health", headers={"Host": "example.test"}).status_code == 400
        assert client.get("/health", headers={"Origin": "https://example.test"}).headers.get(
            "access-control-allow-origin"
        ) is None
    assert app.state.worker.done()
