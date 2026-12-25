from datetime import timedelta
from pathlib import Path
from threading import Event
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.api import Settings, create_app
from backend.baseline_stats import HeldOut, deviation, estimate, feature_selection, fit_profiles, pick_profile
from backend.features import DatasetRow, Observation, Split, extract
from backend.storage import SQLiteRepository
from test_intelligence import NOW, add
from test_service import sample


def make_row(index: int, split: Split, *, owner: bool = False, outlier: bool = False) -> DatasetRow:
    value = float(index % 100)
    return DatasetRow(
        NOW + timedelta(seconds=index * 5), split, "coding", "owner-session" if owner else None, None,
        {"cpu_pct": 1000.0 if outlier else value,
         "ram_pct": value, "disk_pct": 30 + index * 1e-10, "network_rx_bytes_per_sec": None,
         "network_tx_bytes_per_sec": 1.0, "cpu_pct_mad_60s": float(index % 13)},
    )


def test_median_mad_modified_z_fallback_and_invalid_values() -> None:
    fitted = estimate("cpu_pct", [1, 2, 3, 4, 5])
    assert fitted and (fitted.median, fitted.mad, fitted.iqr, fitted.count) == (3, 1, 2, 5)
    high = deviation(fitted, 11, 3.5, offline=True)
    low = deviation(fitted, 0, 2, offline=True)
    assert high.score == pytest.approx(5.395918) and high.direction == "high"
    assert low.score == pytest.approx(-2.023469, abs=1e-5) and low.direction == "low"
    assert "Unusually low" in low.explanation
    for invalid in (None, -1.0, float("nan"), float("inf")):
        decision = deviation(fitted, invalid, 3.5, offline=True)
        assert decision.observed is None and decision.score is None
    assert deviation(fitted, 40, 3.5, offline=False).score is None
    fallback = estimate("cpu_pct", [0] * 6 + [1] * 4)
    assert fallback and fallback.mad == 0 and fallback.scale_method == "iqr"
    assert deviation(fallback, 2, 3.5, offline=True).score == pytest.approx(2.697959)
    assert estimate("cpu_pct", [0] * 10) is None
    assert estimate("disk_pct", [50 + index * 1e-9 for index in range(10)]) is None


def test_train_only_selection_and_owner_profiles() -> None:
    train = [make_row(index, "train", owner=True) for index in range(160)]
    train += [make_row(index, "train") for index in range(160, 180)]
    holdout = [make_row(index, "validation", owner=True) for index in range(180, 220)]
    changed = [make_row(index, "validation", owner=True, outlier=True) for index in range(180, 220)]
    decisions, selected = feature_selection(train + holdout)
    assert (decisions, selected) == feature_selection(train + changed)
    assert len(decisions) == 105
    by_feature = {item.feature: item for item in decisions}
    assert by_feature["ram_pct"].correlated_with == "cpu_pct"
    assert by_feature["network_rx_bytes_per_sec"].training_observations == 0
    assert by_feature["disk_pct"].reason.startswith("Near-constant")
    assert by_feature["network_tx_bytes_per_sec"].reason.startswith("Constant")
    assert [item.feature for item in selected] == ["cpu_pct", "cpu_pct_mad_60s"]
    profiles = fit_profiles(train + holdout, selected)
    assert [(item.context, item.training_rows) for item in profiles] == [("general", 180), ("coding", 160)]
    assert pick_profile(profiles, "coding", True).context == "coding"
    assert pick_profile(profiles, "coding", False).context == "general"
    assert pick_profile(profiles, "gaming", True).context == "general"
    assert not feature_selection(train[:99])[1]


def test_gap_aware_observed_count_split_and_rolling_reset() -> None:
    offsets = list(range(0, 900, 5)) + list(range(10_000, 10_300, 5))
    observations = [Observation(NOW + timedelta(seconds=offset), {"cpu_pct": 12.0}) for offset in offsets]
    old_start = observations[0].stamp
    old_span = observations[-1].stamp - old_start
    assert not any(old_start + old_span * 0.70 <= item.stamp < old_start + old_span * 0.85 for item in observations)
    rows = list(extract(observations, [], [], (60,), 5, columns=frozenset({"cpu_pct_median_60s"})))
    groups = [[row for row in rows if row.split == split] for split in ("train", "validation", "test")]
    assert all(groups)
    assert groups[0][-1].timestamp_utc < groups[1][0].timestamp_utc < groups[2][0].timestamp_utc
    assert all(group[0].features["cpu_pct_median_60s"] is None for group in groups)
    assert next(row for row in rows if row.timestamp_utc == NOW + timedelta(seconds=10_000)).features["cpu_pct_median_60s"] is None


def test_held_out_scores_and_insufficient_partitions() -> None:
    feature = estimate("cpu_pct", [1, 2, 3, 4, 5])
    assert feature
    summary = HeldOut()
    for index in range(110):
        summary.observe(make_row(index, "validation"), [feature], 3.5, 5)
    assert not summary.report("validation").sufficient
    assert summary.report("validation").threshold_crossings is None
    for index in range(110, 130):
        summary.observe(make_row(index, "validation"), [feature], 3.5, 5)
    result = summary.report("validation")
    assert result.sufficient and result.scored_rows == 130
    assert 0 < result.threshold_crossings < result.scored_rows
    assert result.example and result.example.deviation.score >= 3.5
    assert result.row_max_abs_score and result.row_max_abs_score.count == 130


def test_local_baseline_api_build_versions_and_blocks_operational_scores(database_path: Path) -> None:
    storage = SQLiteRepository(database_path)
    storage.initialize(NOW, NOW - timedelta(days=1))
    for index in range(180):
        add(storage, index + 1, index * 5 - 900, cpu_pct=index % 45, ram_pct=index % 45)
    release = Event()

    def collect():
        assert release.wait(10)
        return sample(NOW), []

    path = "/api/v1/intelligence/baselines"
    app = create_app(Settings(database_path=database_path, disk_volume="C:\\"), collect=collect, clock=lambda: NOW)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        try:
            assert client.get(path).json()["candidate"] is None
            assert client.get(path + "/deviations").json()["comparisons"] == []
            assert client.post(path, json={}, headers={"Origin": "https://example.test"}).status_code == 403
            assert client.post(path, json={"days": 1}).status_code == 422
            assert client.post(path, json={"threshold": 0}).status_code == 422
            first = client.post(path, json={})
            assert first.status_code == 201
            candidate = first.json()
            assert not candidate["operational_active"] and not candidate["evaluation_ready"]
            assert candidate["readiness"]["state"] == "preliminary_analysis"
            assert candidate["evaluations"][0]["validation"]["threshold_crossings"] is None
            assert candidate["profiles"][0]["features"]
            live = client.get(path + "/deviations").json()
            assert live["profile"] == "general" and live["comparisons"]
            assert all(entry["score"] is None and entry["direction"] is None for entry in live["comparisons"])
            next_candidate = client.post(path, json={"threshold": 4}).json()
            assert next_candidate["previous_version"] == candidate["version"]
            assert next_candidate["version"] != candidate["version"]
            assert client.get(path + "/" + candidate["version"]).json() == candidate
            assert client.get(path + "/" + str(uuid4())).status_code == 404
        finally:
            release.set()
    assert storage.history(NOW - timedelta(hours=1), NOW, 200)[0].cpu_pct == 0
