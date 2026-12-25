import json
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.api import Settings, create_app
from backend.baselines import ArtifactUnavailable
from backend.forecast_data import Point, Reading, Series, aggregate, fresh_cuts, history
from backend.forecast_eval import horizon_forecast
from backend.forecast_math import clamp, crossing, errors, fit_lag, predictions, residual_radius, storage_trend
from backend.forecast_models import ResourceHistory
from backend.forecast_service import ForecastService
from backend.forecast_store import ForecastStore
from backend.forecast_worker import create_candidate
from backend.storage import SQLiteRepository
from test_intelligence import NOW, add
from test_service import sample


def stamp(seconds: int) -> datetime:
    return NOW + timedelta(seconds=seconds)


def reading(seconds: int, cpu: float | None, storage: float = 500, capacity: int = 1000, run: int = 1) -> Reading:
    values = {"disk_used_bytes": storage}
    if cpu is not None:
        values["cpu_pct"] = cpu
    return Reading(stamp(seconds), values, "C:\\", capacity, run, None, 5)


def test_aggregation_uses_closed_utc_buckets_preserves_gaps_and_invalid_latest() -> None:
    readings = [
        reading(1, 10), reading(4, None), reading(11, 30), reading(18, 50), reading(25, 70),
        reading(100, 40, run=2), reading(105, 50, run=2), reading(109, 60, run=2),
        reading(113, None, run=2),
    ]
    cpu = aggregate(readings, "cpu", 30, stamp(116))
    assert [point.stamp for point in cpu.points] == [stamp(30)]
    assert cpu.points[0].observations == 4 and cpu.points[0].value == 40
    assert cpu.gaps == 1 and cpu.missing == 2
    assert history([cpu], NOW, stamp(116), False).resources[0].observed_value is None
    closed = aggregate(readings, "cpu", 30, stamp(120))
    assert [point.stamp for point in closed.points] == [stamp(30), stamp(120)]
    assert closed.points[-1].segment != closed.points[0].segment
    disk = aggregate([reading(1, 20), reading(32, 20, 600, 1500)], "storage", 30, stamp(60))
    assert disk.points[-1].capacity == 1500 and disk.points[-1].segment != disk.points[0].segment


def storage_fixture(rate: float, current_used: float = 8e9) -> tuple[list[Point], ResourceHistory]:
    capacity = 10_000_000_000
    points = [Point(stamp(hour * 3600), current_used + rate * ((hour - 71) / 24), 0, 30, capacity)
              for hour in range(72)]
    current = ResourceHistory(resource="storage", unit="bytes", bucket_seconds=3600, capacity_bytes=capacity,
                              available_bytes=capacity - int(current_used), observed_utc=points[-1].stamp,
                              observed_value=current_used, missing_readings=0, gap_count=0, points=[])
    return points, current


def test_storage_robust_and_linear_growth_withholds_unsuitable_crossings() -> None:
    points, current = storage_fixture(200_000_000)
    short, long = storage_trend(points, 86_400, current.capacity_bytes), storage_trend(points, 604_800, current.capacity_bytes)
    assert long.robust_bytes_per_day == pytest.approx(200_000_000)
    assert short.linear_bytes_per_day == pytest.approx(200_000_000)
    assert storage_trend(points[-3:], 604_800, current.capacity_bytes).robust_bytes_per_day is None
    assert crossing(current, short, long, 90, False, False).estimated_utc is None
    estimate = crossing(current, short, long, 90, True, False)
    assert estimate.status == "estimated_for_review"
    assert estimate.estimated_utc == current.observed_utc + timedelta(days=5)
    assert crossing(current, short, long, 100, True, False).status == "unavailable"
    assert crossing(current, short, long, 75, False, False).status == "already_reached"
    assert crossing(current, short, long, 90, True, True).status == "unavailable"
    for rate, direction in ((0, "stable"), (-100_000_000, "decreasing")):
        sequence, gauge = storage_fixture(rate)
        trend = storage_trend(sequence, 604_800, gauge.capacity_bytes)
        assert trend.direction == direction and crossing(gauge, trend, trend, 90, True, False).estimated_utc is None


def test_saturation_distinguishes_single_observed_spike_from_consecutive_buckets() -> None:
    points = [Point(stamp(index * 30), 95 if index >= 2 else 30, 0, 6) for index in range(5)]
    now = stamp(121)
    gauge = ResourceHistory(resource="cpu", unit="percent", bucket_seconds=30, observed_utc=now,
                            observed_value=99, missing_readings=0, gap_count=0, points=[])
    partitions = {stage: (now, now) for stage in ("validation", "calibration", "test")}
    sustained = horizon_forecast(Series("cpu", 30, points, None, 0, 0), gauge, 60, 90,
                                 NOW, stamp(90), partitions, False, False, now, 5)
    single = horizon_forecast(Series("cpu", 30, points[:2] + [points[-1]], None, 0, 0), gauge, 60, 90,
                              NOW, stamp(90), partitions, False, False, now, 5)
    assert sustained.saturation == "sustained_observed"
    assert single.saturation == "transient_spike"
    assert not sustained.operational_ready


def test_physical_limits_and_error_and_residual_metrics() -> None:
    assert clamp(120, 100) == 100 and clamp(-1, 100) == 0 and clamp(float("inf"), 100) is None
    points = [Point(stamp(i * 60), 50 + i, 0, 1) for i in range(10)]
    series = Series("cpu", 60, points, None, 0, 0)
    assert predictions(series, 9, 60, [0, 10, 0, 0])["lagged_linear"] == 100
    metrics = errors([(0, 0, 100), (2, 0, 100), (3, 0, 100)], 2)
    assert metrics.mae == pytest.approx(5 / 3)
    assert metrics.rmse == pytest.approx((13 / 3) ** 0.5)
    assert metrics.median_absolute_error == 2 and metrics.interval_coverage_pct == pytest.approx(200 / 3)
    assert errors([]).mae is None and residual_radius([(0, 1, 100)] * 29) is None
    assert residual_radius([(0, index, 100) for index in range(30)]) == 27


def test_future_test_targets_do_not_change_training_choice_or_calibration() -> None:
    values = [20 + (i % 15) + (i % 4) / 2 for i in range(200)]
    cutoff = stamp(70 * 60)
    periods = {
        "validation": (cutoff, stamp(115 * 60)),
        "calibration": (stamp(115 * 60), stamp(160 * 60)),
        "test": (stamp(160 * 60), stamp(200 * 60)),
    }

    def forecast(points_values: list[float]):
        points = [Point(stamp(i * 60), value, 0, 12) for i, value in enumerate(points_values)]
        series = Series("cpu", 60, points, None, 0, 0)
        gauge = ResourceHistory(resource="cpu", unit="percent", bucket_seconds=60, observed_utc=stamp(199 * 60 + 1),
                                observed_value=points[-1].value, missing_readings=0, gap_count=0, points=[])
        result = horizon_forecast(series, gauge, 60, 90, NOW, cutoff, periods,
                                  True, False, stamp(199 * 60 + 1), 5)
        return fit_lag(series, 60, NOW, cutoff), result

    original, result = forecast(values)
    updated, changed = forecast(values[:160] + [99] * 40)
    assert original is not None and updated == original
    assert changed.algorithm == result.algorithm
    assert changed.evaluation[:2] == result.evaluation[:2]
    assert changed.evaluation[2] != result.evaluation[2]
    assert result.interval is not None and result.evaluation_ready and not result.operational_ready


def test_fresh_cut_preserves_owner_boundaries() -> None:
    points = [Point(stamp(index * 60), 10, 0, 1) for index in range(60)]
    a, b = fresh_cuts(points, NOW, stamp(3600), [(stamp(1200), stamp(2100))])
    assert not stamp(1200) < a < stamp(2100) and a < b
    assert fresh_cuts(points, NOW, stamp(3600), [(NOW, None)]) == (stamp(3600), stamp(3600))


def test_forecast_endpoints_versioning_and_no_automatic_activation(database_path: Path, monkeypatch) -> None:
    repository = SQLiteRepository(database_path)
    repository.initialize(NOW, NOW - timedelta(days=1))
    for index in range(160):
        add(repository, index + 1, index * 5, cpu_pct=index % 55, ram_pct=index % 40)
    now = stamp(802)

    def service(repo, clock: Callable[[], datetime], interval, criteria):
        return ForecastService(repo, clock, interval, criteria, runner=lambda request: create_candidate(request, clock).version)

    monkeypatch.setattr("backend.api.ForecastService", service)
    app = create_app(Settings(database_path=database_path, disk_volume="C:\\"), clock=lambda: now,
                     collect=lambda: (sample(now), []))
    path = "/api/v1/forecasts"
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get(path).json()["latest"] is None
        assert client.get(path + "/history").json()["resources"][0]["points"]
        assert client.post(path, json={}, headers={"Origin": "https://example.test"}).status_code == 403
        assert client.post(path, json={"utilization_horizons_minutes": [1, 1]}).status_code == 422
        candidate = client.post(path, json={})
        assert candidate.status_code == 201
        first = candidate.json()
        assert len(first["artifact_checksum"]) == 64 and not first["operational_active"]
        assert len(first["forecasts"]) == 8 and all(not f["operational_ready"] for f in first["forecasts"])
        assert client.get(path + "/" + first["version"] + "/storage").json()["exhaustion"]["estimated_utc"] is None
        assert len(client.get(path + "/" + first["version"] + "/evaluation").json()) == 8
        assert client.get(path + "/" + str(uuid4())).status_code == 404
        second = client.post(path, json={}).json()
        assert second["previous_version"] == first["version"]
        assert second["previous_holdout_cutoff_utc"] == first["examined_through_utc"]
        assert client.get(path + "/" + first["version"]).json() == first

    store = ForecastStore(database_path)
    original = store.latest()
    target = store.directory / f"{original.version}.json"
    edited = json.loads(target.read_text(encoding="utf-8"))
    edited["configuration"]["storage_threshold_pct"] = 87
    target.write_text(json.dumps(edited), encoding="utf-8")
    with pytest.raises(ArtifactUnavailable):
        store.latest()
