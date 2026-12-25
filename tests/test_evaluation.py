from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.api import Settings, create_app
from backend.drift import block_values, drift_for, empirical_distances
from backend.evaluate import frozen_forecast_comparison, run_evaluation
from backend.evaluation_store import EvaluationStore
from backend.features import DatasetRow
from backend.forecast_data import Point, Series
from backend.forecast_models import ForecastRequest
from backend.intelligence_models import ReadinessCriteria
from backend.storage import SQLiteRepository
from test_intelligence import NOW, add
from test_service import sample


def observation(seconds: int, value: float | None, session: str | None = None) -> DatasetRow:
    return DatasetRow(NOW + timedelta(seconds=seconds), "test", "unlabelled", session, 1, {"cpu_pct": value})


def test_empirical_distances_with_ties_and_independent_of_order() -> None:
    assert empirical_distances([1, 0], [2, 1]) == (1, 0.5)
    assert empirical_distances([0, 0], [0]) == (0, 0)
    assert empirical_distances([1, 1], [3, 3]) == (2, 1)
    with pytest.raises(ValueError):
        empirical_distances([float("nan")], [1])


def test_drift_blocks_respect_gaps_context_missingness_and_hard_limits() -> None:
    readings = [
        observation(1, 0), observation(5, 6), observation(10, 12), observation(12, None),
        observation(14, 140), observation(16, float("inf")), observation(18, -1),
        observation(21, 90, "owner"), observation(45, 89, "owner"), observation(55, 87, "owner"),
    ]
    blocks = block_values(readings, "cpu_pct", 5)
    assert blocks.raw_valid == 6
    assert blocks.medians == [6]
    result = drift_for("cpu_pct", readings, readings, 5)
    assert result.status == "insufficient_blocks" and result.wasserstein is None
    training = [observation(minute * 60 + second, 10) for minute in range(8) for second in (0, 5, 10)]
    recent = [observation(minute * 60 + second, 25) for minute in range(8) for second in (0, 5, 10)]
    moved = drift_for("cpu_pct", training, recent, 5)
    assert moved.training_blocks == moved.recent_blocks == 8
    assert moved.status == "distribution_shift" and moved.median_shift == 15
    assert moved.training_iqr == moved.recent_iqr == 0 and moved.ks_distance == 1


def test_frozen_forecast_scores_only_fresh_pairs_and_withholds_empty_horizons(monkeypatch) -> None:
    points = [Point(NOW + timedelta(minutes=i), float(i % 20), 1, 6) for i in range(111)]
    cpu = Series("cpu", 60, points, None, 0, 0)
    ram = Series("ram", 60, points, None, 0, 0)
    saved = SimpleNamespace(
        configuration=ForecastRequest(),
        forecasts=[
            SimpleNamespace(resource="cpu", horizon_seconds=60, unit="percent", algorithm="persistence", parameters={}),
            SimpleNamespace(resource="ram", horizon_seconds=900, unit="percent", algorithm="persistence", parameters={}),
        ],
    )
    monkeypatch.setattr("backend.evaluate.read_series", lambda *args: ([cpu, ram], False, []))
    start, end = NOW + timedelta(minutes=45), NOW + timedelta(minutes=105)
    results, cut, capped = frozen_forecast_comparison(None, saved, start, end, 5, False)
    assert start < cut < end and not capped
    assert 0 < results[0].test_count < 40
    assert results[0].methods[0].metrics.mae is not None and not results[0].formal_ready
    assert results[0].empirical_radius is None
    assert results[1].test_count > 0
    no_fresh, _, _ = frozen_forecast_comparison(None, saved, end, end, 5, False)
    assert all(item.test_count == 0 and item.methods[0].metrics.mae is None for item in no_fresh)


def test_evaluation_ledger_uses_only_new_observations_and_preserves_versions(database_path: Path) -> None:
    repo = SQLiteRepository(database_path)
    repo.initialize(NOW, NOW - timedelta(days=1))
    for idx in range(8):
        add(repo, idx + 1, idx * 5)
    first = run_evaluation(repo, 5, ReadinessCriteria(), lambda: NOW + timedelta(seconds=65))
    assert first.raw_fresh_rows == 8 and not first.anomaly and not first.forecasts
    store = EvaluationStore(repo.path)
    artifact = store.directory / f"{first.version}.json"
    before = artifact.read_bytes()
    add(repo, 9, 75)
    second = run_evaluation(repo, 5, ReadinessCriteria(), lambda: NOW + timedelta(seconds=80))
    assert second.fresh_start_utc > first.examined_through_utc
    assert second.raw_fresh_rows == 1 and store.latest() == second
    assert artifact.read_bytes() == before


def test_unified_api_is_read_only_and_gates_model_readiness(database_path: Path) -> None:
    repo = SQLiteRepository(database_path)
    repo.initialize(NOW, NOW - timedelta(days=1))
    add(repo, 1, -10)
    report = run_evaluation(repo, 5, ReadinessCriteria(), lambda: NOW)
    app = create_app(
        Settings(database_path=database_path, disk_volume="C:\\"), clock=lambda: NOW,
        collect=lambda: (sample(NOW), []),
    )
    root = "/api/v1/intelligence"
    with TestClient(app, base_url="http://127.0.0.1") as client:
        unified = client.get(root + "/unified").json()
        assert unified["telemetry_state"] == "current" and unified["latest"]
        assert unified["dataset"]["recorded_samples"] == 1
        assert unified["monitoring"]["active"]["interval_seconds"] == 5
        assert unified["sources"]["comparison"]["version"] == str(report.version)
        ready = client.get(root + "/readiness").json()["models"]
        assert {item["key"] for item in ready} == {"statistical", "isolation", "cpu", "ram", "storage"}
        assert all(item["pipeline_available"] and not item["operational_active"] and not item["formally_ready"] for item in ready)
        assert client.get(root + "/drift").json()["columns"] == []
        assert client.get(root + "/comparison").json()["fresh_rows"] == 1
        assert client.get(root + "/forecast-evaluation").json()["comparisons"] == []
        assert client.get(root + "/performance").json()["run"] is None
        assert client.post(root + "/comparison", json={}).status_code == 405
