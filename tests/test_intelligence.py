from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event

import pytest
from fastapi.testclient import TestClient

from backend.api import Settings, create_app
from backend.intelligence import analyze, distribution
from backend.intelligence_models import IntelligenceReport, ReadinessCriteria
from backend.performance import CollectorPerformance
from backend.storage import SQLiteRepository, utc_key
from test_service import sample

NOW = datetime(2026, 12, 7, 12, tzinfo=UTC)
BASE_ROW = {
    "cpu_pct": 12.0, "ram_pct": 50.0, "ram_used_bytes": 8, "ram_total_bytes": 16,
    "disk_used_bytes": 50, "disk_total_bytes": 200, "network_rx_bytes_per_sec": 1024.0,
    "network_tx_bytes_per_sec": 0.0, "quality_flags": "[]",
}


def add(repository: SQLiteRepository, identifier: int, seconds: int, **changes: object) -> None:
    row = BASE_ROW | {
        "id": identifier, "timestamp_utc": utc_key(NOW + timedelta(seconds=seconds)),
    } | changes
    with repository.connect() as connection:
        connection.execute(
            """
            INSERT INTO samples (
                id, timestamp_utc, device_id, disk_volume, cpu_pct, ram_pct, ram_used_bytes,
                ram_total_bytes, disk_used_bytes, disk_total_bytes, network_rx_bytes_per_sec,
                network_tx_bytes_per_sec, quality_flags
            ) VALUES (
                :id, :timestamp_utc, 'fixture', 'C', :cpu_pct, :ram_pct, :ram_used_bytes,
                :ram_total_bytes, :disk_used_bytes, :disk_total_bytes, :network_rx_bytes_per_sec,
                :network_tx_bytes_per_sec, :quality_flags
            )
            """, row,
        )


@pytest.fixture
def repository(database_path: Path) -> SQLiteRepository:
    repo = SQLiteRepository(database_path)
    repo.initialize(NOW, NOW - timedelta(days=1))
    return repo


def report(
    repository: SQLiteRepository, criteria: ReadinessCriteria | None = None, limit: int = 100,
) -> IntelligenceReport:
    start, end = NOW - timedelta(seconds=1), NOW + timedelta(hours=1)
    with repository.analysis_rows(start, end, limit + 1) as rows:
        return analyze(rows, start=start, end=end, interval=5, limit=limit, criteria=criteria or ReadinessCriteria())


def test_empty_and_single_sample_have_explicit_unavailable_statistics(repository: SQLiteRepository) -> None:
    empty = report(repository)
    assert empty.dataset.earliest_utc is None
    assert empty.dataset.coverage_pct is None
    assert empty.quality.chronological is None
    assert empty.readiness.state == "insufficient_data"
    assert all(feature.stats is None for feature in empty.quality.features)
    add(repository, 1, 0)
    single = report(repository)
    assert single.dataset.estimated_monitored_seconds == 5
    assert single.dataset.coverage_pct == 100
    assert single.readiness.state == "collecting_data"
    assert single.quality.intervals is None
    assert single.quality.features[0].stats.sample_stddev is None


def test_quality_flags_ranges_and_nulls(repository: SQLiteRepository) -> None:
    add(repository, 1, 0, cpu_pct=None, network_rx_bytes_per_sec=None, network_tx_bytes_per_sec=23,
        quality_flags='["cpu_warmup","network_warmup","process_cpu_partial","processes_partial"]')
    add(repository, 2, 5, cpu_pct=105, ram_pct="bad", ram_used_bytes=17, disk_total_bytes=0,
        network_rx_bytes_per_sec=-1, network_tx_bytes_per_sec=float("inf"))
    add(repository, 3, 10, quality_flags='{"malformed":true}')
    add(repository, 4, 15)
    q = report(repository).quality
    features = {feature.key: feature for feature in q.features}
    assert (q.valid_samples, q.incomplete_samples, q.invalid_samples, q.valid_data_pct) == (1, 1, 2, 25)
    assert q.partial_process_samples == 1
    assert q.quality_flags["cpu_warmup"] == 1 and q.quality_flags["invalid_quality_flags"] == 1
    assert (features["cpu_pct"].missing, features["cpu_pct"].invalid, features["cpu_pct"].excluded) == (1, 1, 1)
    assert features["ram_pct"].invalid == features["ram_used_bytes"].invalid == features["disk_pct"].invalid == 1
    assert features["network_rx_bytes_per_sec"].missing == features["network_rx_bytes_per_sec"].invalid == 1
    tx = features["network_tx_bytes_per_sec"]
    assert (tx.missing, tx.invalid, tx.excluded, tx.stats.mean) == (0, 1, 2, 0)


def test_duplicates_order_interruptions_and_cap(repository: SQLiteRepository) -> None:
    add(repository, 3, 0, cpu_pct=2)
    add(repository, 4, 0, cpu_pct=99)
    add(repository, 2, 5)
    add(repository, 5, 55)
    add(repository, 6, 70, timestamp_utc="2026-12-07T12:01:10 BAD")
    result = report(repository)
    d, q = result.dataset, result.quality
    assert (d.recorded_samples, d.observed_samples, d.expected_samples) == (5, 3, 12)
    assert (d.observation_seconds, d.estimated_monitored_seconds, d.coverage_pct) == (55, 15, 25)
    assert q.duplicate_timestamps == q.invalid_timestamps == q.acquisition_order_reversals == 1
    assert q.chronological is False
    assert q.gap_count == 1 and q.largest_gaps[0].elapsed_seconds == 50
    assert q.intervals.median == 27.5
    assert q.features[0].stats.maximum == 12
    bounded = report(repository, limit=2)
    assert bounded.dataset.recorded_samples == 2 and bounded.dataset.truncated


def test_valid_distribution_linear_quantiles_and_sample_deviation() -> None:
    d = distribution([41, 3, 7, 12, 18])
    assert d.count == 5
    assert (d.minimum, d.p05, d.p25, d.median, d.p75, d.p95, d.maximum) == pytest.approx(
        (3, 3.8, 7, 12, 18, 36.4, 41),
    )
    assert (d.mean, d.mad, d.iqr) == pytest.approx((16.2, 6, 11))
    assert d.sample_stddev == pytest.approx(14.956603891258203)


def test_configurable_readiness_uses_quality_coverage_and_diversity(repository: SQLiteRepository) -> None:
    criteria = ReadinessCriteria(
        min_preliminary_samples=1, min_valid_samples=3, min_observation_hours=0.002,
        min_monitored_hours=0.002, min_coverage_pct=95, max_unusable_pct=5, min_workload_samples=1,
    )
    add(repository, 1, 0, cpu_pct=5)
    add(repository, 2, 5, cpu_pct=10)
    add(repository, 3, 10, cpu_pct=15)
    preliminary = report(repository, criteria)
    assert preliminary.readiness.state == "preliminary_analysis"
    assert not next(c for c in preliminary.readiness.checks if c.label == "Inferred workload diversity").met
    add(repository, 4, 15, cpu_pct=30)
    ready = report(repository, criteria)
    assert ready.readiness.state == "ready_for_baseline"
    assert (ready.readiness.inferred_idle_samples, ready.readiness.inferred_active_samples) == (2, 1)
    add(repository, 5, 45, network_rx_bytes_per_sec=None)
    interrupted = report(repository, criteria)
    assert interrupted.readiness.state == "preliminary_analysis"
    pending = {c.label for c in interrupted.readiness.checks if not c.met}
    assert {"Sampling coverage", "Missing or unusable measurements"} <= pending
    assert not next(c for c in report(repository, criteria, limit=4).readiness.checks if c.label == "Timestamp integrity").met


def test_performance_distinguishes_window_cpu_and_rss_snapshot() -> None:
    elapsed, cpu = iter([10, 15]), iter([3, 3.25])
    measurement = CollectorPerformance(elapsed_clock=lambda: next(elapsed), cpu_clock=lambda: next(cpu), rss=lambda: 512)
    assert measurement.report().collector_wall_ms is None
    measurement.record(NOW, 0.1)
    assert measurement.report().backend_cpu_pct_one_core is None
    measurement.record(NOW + timedelta(seconds=5), 0.2)
    result = measurement.report()
    assert result.observed_seconds == result.intervals_seconds.median == 5
    assert result.backend_cpu_pct_one_core == 5
    assert result.collector_wall_ms.median == 150
    assert result.backend_rss_bytes == 512


def test_api_returns_bounded_report_and_runtime_measurements(repository: SQLiteRepository) -> None:
    add(repository, 1, -5, cpu_pct=27)
    release = Event()
    finished = Event()

    def collect():
        assert release.wait(10)
        finished.set()
        return sample(NOW), []

    settings = Settings(database_path=repository.path, disk_volume="C:\\")
    with TestClient(create_app(settings, collect=collect, clock=lambda: NOW), base_url="http://127.0.0.1") as client:
        try:
            path = "/api/v1/intelligence/report"
            response = client.get(path, params={"days": 1})
            assert response.status_code == 200
            assert response.json()["dataset"]["recorded_samples"] == 1
            assert response.json()["quality"]["features"][0]["stats"]["median"] == 27
            assert client.get(path, params={"days": 0}).json()["detail"]["code"] == "invalid_request"
            assert client.get(path, params={"days": 15}).status_code == 422
            assert client.get("/api/v1/intelligence/collector").json()["successful_samples"] == 0
        finally:
            release.set()
        assert finished.wait(2)
    assert report(repository).dataset.recorded_samples == 1
