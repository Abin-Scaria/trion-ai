from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import joblib
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.api import Settings, create_app
from backend.baseline_models import BaselineRequest
from backend.baseline_stats import estimate, profile
from backend.baselines import ArtifactUnavailable, BaselineService
from backend.features import FEATURE_SCHEMA, DatasetRow, Observation
from backend.intelligence_models import ReadinessCriteria
from backend.ml_data import fresh_cut, split_fresh
from backend.ml_forest import SchemaMismatch, compare_partition, fit_forest, model_scores, prepare_matrix, workload_eligible
from backend.ml_models import FeatureInput, TrainingRequest, WorkerRequest
from backend.ml_store import ModelStore
from backend.ml_worker import create_candidate
from backend.preparation import Source
from backend.sessions import WorkloadSession
from backend.storage import SQLiteRepository
from test_intelligence import NOW, add
from test_service import sample

FEATURES = (
    FeatureInput(feature="cpu_pct", unit="%", transformation="identity"),
    FeatureInput(feature="network_rx_bytes_per_sec", unit="B/s", transformation="log1p"),
)


def row(index: int, *, context: str = "unlabelled", session: str | None = None) -> DatasetRow:
    return DatasetRow(NOW + timedelta(seconds=index * 5), "train", context, session, None,
                      {"cpu_pct": float(index % 50), "network_rx_bytes_per_sec": float(index % 30 * 100)})


def test_train_only_reproducibility_schema_and_missing_values() -> None:
    train = [row(index) for index in range(150)]
    _, training = prepare_matrix(train, FEATURE_SCHEMA, FEATURES)
    _, held = prepare_matrix([row(192), row(193)], FEATURE_SCHEMA, FEATURES)
    config = TrainingRequest(estimators=25, seed=7)
    a, b = fit_forest(training, config), fit_forest(training, config)
    assert a.random_state == 7 and a.n_jobs == 1 and a.max_samples_ == 150
    assert np.array_equal(model_scores(a, held), model_scores(b, held))
    assert np.allclose(model_scores(a, held), -a.score_samples(held))
    assert np.allclose(training[1], [1, np.log1p(100)])
    with pytest.raises(SchemaMismatch):
        prepare_matrix(train, "old-schema", FEATURES)
    with pytest.raises(SchemaMismatch):
        prepare_matrix([DatasetRow(NOW, "train", "unlabelled", None, None, {"cpu_pct": 1})], FEATURE_SCHEMA, FEATURES)
    for invalid in (None, float("nan"), -1, float("inf")):
        test_row = DatasetRow(NOW, "test", "unlabelled", None, None,
                              {"cpu_pct": 1, "network_rx_bytes_per_sec": invalid})
        paired, values = prepare_matrix([test_row], FEATURE_SCHEMA, FEATURES)
        assert not paired and values.shape == (0, 2)
    assert np.array_equal(training, prepare_matrix(train, FEATURE_SCHEMA, FEATURES)[1])


def test_joint_comparison_counts_on_the_same_complete_observations() -> None:
    train = [row(index) for index in range(160)]
    _, matrix = prepare_matrix(train, FEATURE_SCHEMA, FEATURES)
    fitted = fit_forest(matrix, TrainingRequest(estimators=25))
    statistics = [estimate(feature.feature, [r.features[feature.feature] for r in train]) for feature in FEATURES]
    assert all(statistics)
    historical = profile(train, statistics, "general")
    held = [row(index) for index in range(160, 295)]
    held.append(DatasetRow(NOW + timedelta(seconds=295 * 5), "test", "unlabelled", None, None,
                           {"cpu_pct": 1, "network_rx_bytes_per_sec": None}))
    result = compare_partition("test", held, FEATURES, fitted, historical, historical, 3.5, 5, permit_scores=True)
    assert result.jointly_scoreable == 135 and result.incomplete_rows == 1
    assert result.forest_only + result.statistical_only + result.both + result.neither == 135
    assert result.forest_crossings == result.forest_only + result.both
    assert result.statistical_crossings == result.statistical_only + result.both
    assert result.forest_scores.count == 135 and result.inference_batch_ms > 0
    assert result.associated_deviations
    withheld = compare_partition("test", held, FEATURES, fitted, historical, historical, 3.5, 5, permit_scores=False)
    assert withheld.forest_crossings is None and withheld.forest_scores is None


def test_fresh_split_resets_windows_and_preserves_owner_sessions() -> None:
    observations = [Observation(row(index).timestamp_utc, row(index).features) for index in range(40)]
    workload = WorkloadSession(id=uuid4(), category="gaming", note=None, start_utc=row(17).timestamp_utc,
                               end_utc=row(24).timestamp_utc)
    source = Source(NOW, row(40).timestamp_utc, observations, [workload], [], [], 0, 0, False)
    cut = fresh_cut(source, 5)
    assert cut <= workload.start_utc or cut >= workload.end_utc
    groups = split_fresh(source, cut, frozenset({"cpu_pct_median_60s"}), (60,), 5)
    validation, test = groups["validation"], groups["test"]
    assert validation[-1].timestamp_utc < test[0].timestamp_utc
    assert test[0].features["cpu_pct_median_60s"] is None
    assert {item.split for item in validation + test if item.workload_session_id} in ({"validation"}, {"test"})
    owner = [row(index, context="gaming", session="a" if index < 150 else "b") for index in range(305)]
    assert workload_eligible(owner, {"a", "b"}, 5)
    assert not workload_eligible(owner, {"a"}, 5)


def test_real_serialization_trust_and_no_reuse_of_examined_holdouts(database_path: Path, monkeypatch) -> None:
    repo = SQLiteRepository(database_path)
    repo.initialize(NOW, NOW - timedelta(days=1))
    for index in range(530):
        add(repo, index + 1, index * 5, cpu_pct=index % 43,
            network_rx_bytes_per_sec=(index % 17) ** 2 * 100, network_tx_bytes_per_sec=index % 31 * 50)
    frozen = NOW + timedelta(seconds=225 * 5)
    baseline = BaselineService(repo, lambda: frozen, 5, ReadinessCriteria()).build(BaselineRequest(), 0)
    baseline_path = repo.path.parent / "telemetry-baselines" / f"{baseline.version}.json"
    original = baseline_path.read_bytes()
    request = WorkerRequest(database=repo.path, interval=5, criteria=ReadinessCriteria(), run_id=0,
                            configuration=TrainingRequest(estimators=25))
    end = NOW + timedelta(seconds=530 * 5)
    built = create_candidate(request, clock=lambda: end)
    assert built.baseline_audit.replay_complete and built.evaluation_status == "preliminary_fresh_evaluation"
    assert not built.operational_active and not built.evaluation_ready
    assert built.comparisons[0].validation.first_utc > baseline.dataset.window_end_utc
    assert built.comparisons[0].test.first_utc > built.comparisons[0].validation.last_utc
    assert built.validation_preprocessing and built.validation_preprocessing.rows >= 100
    store = ModelStore(repo.path)
    bundle = store.load_trusted(built.version)
    assert bundle.forests["general"].random_state == 42
    again = create_candidate(request, clock=lambda: end + timedelta(seconds=2))
    assert again.version != built.version and store.read(built.version) == built
    assert again.previous_holdout_cutoff_utc == built.examined_through_utc
    assert again.comparisons[0].test.forest_scores is None
    assert baseline_path.read_bytes() == original

    path = store.directory / f"{built.version}.joblib"
    path.write_bytes(path.read_bytes() + b"untrusted")
    monkeypatch.setattr(joblib, "load", lambda *args: pytest.fail("Untrusted data reached Joblib"))
    with pytest.raises(ArtifactUnavailable):
        store.load_trusted(built.version)
    with pytest.raises(ArtifactUnavailable):
        store.load_trusted(uuid4())
    manifest = store.directory / f"{again.version}.json"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace("IsolationForest", "Tampered"), encoding="utf-8")
    with pytest.raises(ArtifactUnavailable):
        store.load_trusted(again.version)


def test_model_api_empty_invalid_and_unavailable_without_baseline(database_path: Path) -> None:
    path = "/api/v1/intelligence/models"
    app = create_app(Settings(database_path=database_path, disk_volume="C:\\"), collect=lambda: (sample(NOW), []))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        result = client.get(path).json()
        assert result["pipeline_ready"] and not result["training_available"] and result["latest"] is None
        assert not result["operational_active"]
        assert client.post(path, json={}, headers={"Origin": "https://example.test"}).status_code == 403
        assert client.post(path, json={"estimators": 2}).status_code == 422
        assert client.post(path, json={"contamination": 0.9}).status_code == 422
        assert client.get(path + "/" + str(uuid4()) + "/evidence").status_code == 404
        blocked = client.post(path, json={})
        assert blocked.status_code == 409 and blocked.json()["detail"]["code"] == "training_unavailable"
