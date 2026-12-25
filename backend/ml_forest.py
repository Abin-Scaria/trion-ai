"""Training-only transforms and offline scoring for TRION's Isolation Forest."""
import math
import time
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray
from sklearn.ensemble import IsolationForest

from backend.baseline_models import BaselineProfile
from backend.baseline_stats import MIN_HELD_OUT, MIN_HELD_OUT_SECONDS, deviation, valid
from backend.features import FEATURE_SCHEMA, DatasetRow
from backend.intelligence import distribution
from backend.ml_data import supported
from backend.ml_models import FeatureInput, PartitionResult, TrainingRequest, ValidationComparison

Matrix = NDArray[np.float32]
Scores = NDArray[np.float64]
MAX_FLOAT32 = float(np.finfo(np.float32).max)
MIN_TRAIN_ROWS = 100
MIN_CONTEXT_ROWS = 300
MIN_CONTEXT_SECONDS = 1200


class SchemaMismatch(ValueError):
    """Projected telemetry does not match the candidate feature schema."""


@dataclass
class ModelBundle:
    schema: str
    features: tuple[FeatureInput, ...]
    forests: dict[str, IsolationForest]


def prepare_matrix(
    rows: list[DatasetRow], schema: str, features: tuple[FeatureInput, ...],
) -> tuple[list[DatasetRow], Matrix]:
    keys = tuple(item.feature for item in features)
    if schema != FEATURE_SCHEMA or not keys or len(set(keys)) != len(keys):
        raise SchemaMismatch("Unsupported feature schema or feature ordering.")
    expected = set(keys)
    prepared_rows = []
    values = []
    for row in rows:
        if not expected.issubset(row.features):
            raise SchemaMismatch("A declared feature is absent from the row schema.")
        vector = [row.features[key] for key in keys]
        if any(not valid(value) or value > MAX_FLOAT32
               or (spec.unit == "%" and value > 100) for spec, value in zip(features, vector)):
            continue
        prepared_rows.append(row)
        values.append([math.log1p(value) if spec.transformation == "log1p" else value
                       for spec, value in zip(features, vector)])
    return prepared_rows, np.asarray(values, dtype=np.float32).reshape(len(values), len(keys))


def fit_forest(train: Matrix, request: TrainingRequest) -> IsolationForest:
    if len(train) < MIN_TRAIN_ROWS or train.shape[1] < 2 or not np.isfinite(train).all():
        raise ValueError("Isolation Forest requires 100 complete training rows and two finite features.")
    return IsolationForest(
        n_estimators=request.estimators, max_samples=min(request.max_samples, len(train)),
        contamination=request.contamination, random_state=request.seed, n_jobs=1,
    ).fit(train)


def model_scores(model: IsolationForest, data: Matrix) -> Scores:
    # Negation reverses sklearn's lower-is-unusual convention.
    return -model.score_samples(data)


def workload_eligible(rows: list[DatasetRow], closed_sessions: set[str], interval: float) -> bool:
    labelled = [row for row in rows if row.workload_session_id in closed_sessions]
    return len(labelled) >= MIN_CONTEXT_ROWS and supported(labelled, interval) >= MIN_CONTEXT_SECONDS and len({
        row.workload_session_id for row in labelled
    }) >= 2


def jointly_scoreable(
    rows: list[DatasetRow], features: tuple[FeatureInput, ...], statistical: BaselineProfile,
) -> tuple[list[DatasetRow], Matrix, list[float]]:
    paired, matrix = prepare_matrix(rows, FEATURE_SCHEMA, features)
    indices = []
    scores = []
    for index, row in enumerate(paired):
        values = [row.features.get(item.feature) for item in statistical.features]
        if not all(valid(value) for value in values):
            continue
        score = max(abs((value - item.median) / item.scale) for item, value in zip(statistical.features, values))
        if math.isfinite(score):
            indices.append(index)
            scores.append(score)
    return [paired[index] for index in indices], matrix[indices], scores


def compare_partition(
    split: Literal["validation", "test"], rows: list[DatasetRow], features: tuple[FeatureInput, ...],
    model: IsolationForest, statistical: BaselineProfile, historical: BaselineProfile,
    threshold: float, interval: float, *, permit_scores: bool,
) -> PartitionResult:
    paired, matrix, statistical_scores = jointly_scoreable(rows, features, statistical)
    count = len(paired)
    duration = supported(paired, interval)
    sufficient = count >= MIN_HELD_OUT and duration >= MIN_HELD_OUT_SECONDS
    result = PartitionResult(
        split=split, rows=len(rows), jointly_scoreable=count, incomplete_rows=len(rows) - count,
        supported_seconds=duration, sufficient=sufficient, statistical_profile=statistical.context,
        first_utc=rows[0].timestamp_utc if rows else None, last_utc=rows[-1].timestamp_utc if rows else None,
    )
    if not sufficient or not permit_scores:
        return result
    started = time.perf_counter()
    scores = model_scores(model, matrix)
    elapsed = time.perf_counter() - started
    forest = scores > -float(model.offset_)
    robust = np.asarray(statistical_scores) >= threshold
    extreme = int(np.argmax(scores))
    observed = paired[extreme]
    associated = [deviation(item, observed.features.get(item.feature), threshold, offline=True)
                  for item in historical.features]
    associated.sort(key=lambda item: abs(item.score or 0), reverse=True)
    return result.model_copy(update={
        "forest_scores": distribution(scores.tolist()), "statistical_scores": distribution(statistical_scores),
        "forest_crossings": int(forest.sum()), "statistical_crossings": int(robust.sum()),
        "both": int((forest & robust).sum()), "forest_only": int((forest & ~robust).sum()),
        "statistical_only": int((~forest & robust).sum()), "neither": int((~forest & ~robust).sum()),
        "inference_batch_ms": elapsed * 1_000, "inference_per_row_us": elapsed * 1_000_000 / count,
        "strongest_utc": observed.timestamp_utc, "strongest_workload": observed.workload,
        "strongest_score": float(scores[extreme]), "associated_deviations": associated[:3],
        "feature_distributions": {spec.feature: distribution([row.features[spec.feature] for row in paired])
                                  for spec in features},
    })


def average_ranks(values: Scores) -> Scores:
    order = np.argsort(values, kind="stable")
    ranks = np.empty(len(values), dtype=np.float64)
    start = 0
    while start < len(values):
        end = start + 1
        while end < len(values) and values[order[start]] == values[order[end]]:
            end += 1
        ranks[order[start:end]] = (start + end - 1) / 2
        start = end
    return ranks


def validate_preprocessing(
    train: list[DatasetRow], validation: list[DatasetRow], features: tuple[FeatureInput, ...],
    fitted: IsolationForest, request: TrainingRequest, statistical: BaselineProfile, interval: float,
) -> ValidationComparison | None:
    paired, transformed, _ = jointly_scoreable(validation, features, statistical)
    if len(paired) < MIN_HELD_OUT or supported(paired, interval) < MIN_HELD_OUT_SECONDS:
        return None
    identity = tuple(item.model_copy(update={"transformation": "identity"}) for item in features)
    _, identity_train = prepare_matrix(train, FEATURE_SCHEMA, identity)
    _, identity_validation = prepare_matrix(paired, FEATURE_SCHEMA, identity)
    alternate = fit_forest(identity_train, request)
    raw_scores = model_scores(alternate, identity_validation)
    log_scores = model_scores(fitted, transformed)
    raw_ranks, log_ranks = average_ranks(raw_scores), average_ranks(log_scores)
    rho = float(np.corrcoef(raw_ranks, log_ranks)[0, 1]) if np.ptp(raw_ranks) and np.ptp(log_ranks) else None
    return ValidationComparison(
        rows=len(paired), identity_scores=distribution(raw_scores.tolist()), log1p_scores=distribution(log_scores.tolist()),
        spearman=rho, identity_crossings=int((raw_scores > -alternate.offset_).sum()),
        log1p_crossings=int((log_scores > -fitted.offset_).sum()),
    )
