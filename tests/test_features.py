from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.api import Settings, create_app
from backend.features import Observation, extract, monitoring_windows, session_coverage
from backend.sessions import SessionRepository, WorkloadConflict, WorkloadStart
from backend.storage import SCHEMA, SQLiteRepository
from test_service import sample

NOW = datetime(2026, 12, 9, tzinfo=UTC)


def stamp(seconds: float) -> datetime:
    return NOW + timedelta(seconds=seconds)


def observation(seconds: int, cpu: float | None) -> Observation:
    return Observation(stamp(seconds), {} if cpu is None else {"cpu_pct": cpu})


def test_rolling_irregular_deltas_and_gap_boundaries() -> None:
    values = [observation(0, 2), observation(4, 6), observation(9, 8), observation(13, None),
              observation(18, 15), observation(30, 28), observation(33, 29), observation(200, 90)]
    rows = list(extract(values, [], [], (10, 30), 5, partition=False))
    assert rows[1].features["cpu_pct_rate"] == 1
    assert rows[2].features["cpu_pct_rate"] == 0.4
    assert rows[2].features["cpu_pct_mean_10s"] == pytest.approx(16 / 3)
    assert rows[2].features["cpu_pct_median_10s"] == 6
    assert rows[2].features["cpu_pct_stddev_10s"] == pytest.approx(3.05505)
    assert rows[2].features["cpu_pct_mad_10s"] == 2
    assert rows[2].features["cpu_pct_p95_10s"] == pytest.approx(7.8)
    assert rows[3].features["cpu_pct"] is None and rows[3].features["cpu_pct_mean_10s"] is None
    assert rows[3].features["cpu_pct_mean_30s"] == pytest.approx(16 / 3)
    assert rows[4].features["cpu_pct_change"] is None
    assert rows[5].features["cpu_pct_mean_30s"] is None
    assert rows[6].features["cpu_pct_change"] == 1


def test_chronological_splits_cannot_use_prior_split_or_future_observations() -> None:
    measurements = [observation(second, second) for second in range(0, 101, 5)]
    original = list(extract(measurements, [], [], (30,), 5))
    changed = list(extract(measurements[:-1] + [observation(100, 0)], [], [], (30,), 5))
    assert original[:-1] == changed[:-1]
    assert [row.split for row in original] == sorted(
        (row.split for row in original), key=("train", "validation", "test").index,
    )
    for split in ("validation", "test"):
        first = next(row for row in original if row.split == split)
        assert first.features["cpu_pct_change"] is None and first.features["cpu_pct_mean_30s"] is None
    assert next(row for row in original if row.timestamp_utc == stamp(30)).features["cpu_pct_mean_30s"] == 15


def test_additive_migration_keeps_original_rows_and_workload_history(database_path: Path) -> None:
    storage = SQLiteRepository(database_path)
    with storage.connect() as db:
        db.executescript(SCHEMA)
    storage.record("fixture", sample(NOW), [], stamp(-5))
    before = storage.latest()
    storage.initialize(stamp(1), stamp(-5))
    sessions = SessionRepository(storage)
    first = sessions.start_workload(WorkloadStart(category="coding", note=" fixture "), stamp(2))
    assert first.note == "fixture"
    with pytest.raises(WorkloadConflict):
        sessions.start_workload(WorkloadStart(category="idle"), stamp(3))
    with pytest.raises(WorkloadConflict):
        sessions.end_workload(first.id, stamp(1))
    assert sessions.end_workload(first.id, stamp(4)).end_utc == stamp(4)
    assert sessions.end_workload(first.id, stamp(9)).end_utc == stamp(4)
    storage.initialize(stamp(10), stamp(-5))
    assert storage.latest() == before
    assert sessions.workload_history().recent[0].id == first.id
    with storage.connect() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 7
        db.executescript(SCHEMA)
    assert storage.history(stamp(-5), stamp(5), 10) == [before]


def test_same_timestamp_transition_keeps_at_most_one_open_session(database_path: Path) -> None:
    storage = SQLiteRepository(database_path)
    storage.initialize(NOW, stamp(-5))
    sessions = SessionRepository(storage)
    entry = WorkloadStart(category="unlabelled")
    first = sessions.start_workload(entry, NOW)
    sessions.end_workload(first.id, NOW)
    second = sessions.start_workload(entry, NOW)
    with pytest.raises(WorkloadConflict):
        sessions.start_workload(entry, NOW)
    assert sessions.workload_history().active == second


def test_labelled_workload_stays_in_one_split_and_run_boundaries_reset_features(database_path: Path) -> None:
    storage = SQLiteRepository(database_path)
    storage.initialize(NOW, stamp(-5))
    sessions = SessionRepository(storage)
    owner = sessions.start_workload(WorkloadStart(category="browsing"), stamp(60))
    sessions.end_workload(owner.id, stamp(80))
    run = sessions.start_monitoring(stamp(5), 5)
    storage.record("fixture", sample(stamp(5)), [], stamp(-5), run)
    storage.record("fixture", sample(stamp(25)), None, stamp(-5), run)
    assert storage.latest().timestamp_utc == stamp(25)
    assert storage.latest_processes()[0].timestamp_utc == stamp(5)
    sessions.stop_monitoring(run, stamp(27))
    later = sessions.start_monitoring(stamp(30), 5)
    storage.record("fixture", sample(stamp(100)), None, stamp(-5), later)
    workloads, runs, truncated = sessions.context_windows(NOW, stamp(101))
    assert not truncated
    runs_in_window = monitoring_windows(runs, NOW, stamp(101))
    measured = [observation(value, value) for value in (0, 5, 10, 25, 30, 50, 60, 65, 70, 75, 80, 90, 100)]
    rows = list(extract(measured, workloads, runs_in_window, (30,), 5))
    labelled = [row for row in rows if row.workload_session_id]
    assert len(labelled) == 4 and {row.split for row in labelled} == {"train"}
    assert labelled[0].features["cpu_pct_change"] is None
    assert next(row for row in rows if row.timestamp_utc == stamp(30)).features["cpu_pct_change"] is None
    assert rows[0].workload == "unlabelled"
    coverage = session_coverage(measured, runs, runs_in_window, NOW, stamp(101), 5, later)
    assert (coverage.recorded_starts, coverage.recorded_stops, coverage.unclosed_runs) == (2, 1, 0)
    assert coverage.unexpected_gaps > 0 and coverage.unknown_observations == 1
    assert coverage.coverage_pct < 100


def test_preparation_and_owner_endpoints_validate_local_requests(database_path: Path) -> None:
    now = [NOW]
    app = create_app(Settings(database_path=database_path, disk_volume="C:\\"), clock=lambda: now[0],
                     collect=lambda: (sample(stamp(-5)), []))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        preparation = "/api/v1/intelligence/preparation"
        response = client.get(preparation, params=[("window", 10), ("window", 30)])
        assert response.status_code == 200 and response.json()["windows_seconds"] == [10, 30]
        assert client.get(preparation, params=[("window", 30), ("window", 30)]).status_code == 422
        assert client.get(preparation, params={"days": 15}).status_code == 422
        path = "/api/v1/workloads"
        assert client.post(path, json={"category": "coding"}, headers={"Origin": "https://example.test"}).status_code == 403
        assert client.post(path, json={"category": "coding", "note": "first\nsecond"}).status_code == 422
        assert client.post(path, json={"category": "invalid"}).status_code == 422
        created = client.post(path, json={"category": "gaming"}, headers={"Origin": "http://127.0.0.1:5173"})
        assert created.status_code == 201
        assert client.post(path, json={"category": "idle"}).status_code == 409
        assert client.get(path).json()["active"]["category"] == "gaming"
        now[0] = stamp(15)
        close = path + "/" + created.json()["id"] + "/end"
        assert client.post(close, json={"unrecognized": "field"}).status_code == 422
        assert client.post(close, json={}).status_code == 200
        assert client.post(close, json={}).status_code == 200
        assert client.get(path).json()["active"] is None
    _, runs, _ = SessionRepository(SQLiteRepository(database_path)).context_windows(stamp(-1), stamp(100))
    assert runs[-1].stop_utc == stamp(15)
