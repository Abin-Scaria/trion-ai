"""Explicit Day 8 comparison of frozen local candidates on fresh telemetry."""
import argparse
import math
import os
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

from agent.collector import utc_now
from backend.baseline_stats import COLUMNS, pick_profile, profile
from backend.baselines import ArtifactStore
from backend.drift import drift_for
from backend.evaluation_models import AnomalyComparison, DriftAssessment, EvaluationReport, ForecastComparison
from backend.evaluation_store import EvaluationStore
from backend.features import FEATURE_SCHEMA, TICK
from backend.forecast_data import fresh_cuts, read_series
from backend.forecast_eval import walk
from backend.forecast_math import DISK_METHODS, UTIL_METHODS, errors, residual_radius
from backend.forecast_models import ForecastCandidate, MethodResult
from backend.forecast_store import ForecastStore
from backend.intelligence import analyze
from backend.intelligence_models import ReadinessCriteria
from backend.intelligence_service import MAX_REPORT_ROWS
from backend.ml_data import context_rows, projected, replay_partition
from backend.ml_forest import compare_partition, jointly_scoreable, prepare_matrix
from backend.ml_store import ModelStore
from backend.ml_worker import baseline_cutoff, omit_straddling_sessions
from backend.preparation import read_source
from backend.storage import SQLiteRepository

FRESH_DAYS = 2
RECENT_HOURS = 1
MIN_FORECAST_REVIEW = 30


def frozen_forecast_comparison(
    repository: SQLiteRepository, archived: ForecastCandidate, start: datetime, end: datetime,
    interval: float, ready: bool,
) -> tuple[list[ForecastComparison], datetime, bool]:
    source_start = start - timedelta(days=2)
    series, capped, workloads = read_series(repository, source_start, end, archived.configuration, interval)
    for owner_start, owner_end in workloads:
        if owner_start < start < (owner_end or end):
            start = min(end, owner_end or end)
    if capped:
        start = end
    utilization = max(series[:2], key=lambda item: sum(start < point.stamp <= end for point in item.points))
    calibration_end, _ = fresh_cuts(utilization.points, start, end, workloads)
    by_resource = {item.resource: item for item in series}
    results = []
    for frozen in archived.forecasts:
        source = by_resource[frozen.resource]
        values = frozen.parameters.get("lagged_linear_coefficients")
        coefficients = values if isinstance(values, list) and len(values) == 4 else None
        methods = DISK_METHODS if frozen.resource == "storage" else tuple(
            method for method in UTIL_METHODS if method != "lagged_linear" or coefficients is not None
        )
        calibration = walk(source, frozen.horizon_seconds, (start, calibration_end), methods, coefficients)
        test = walk(source, frozen.horizon_seconds, (calibration_end, end), methods, coefficients)
        radius = residual_radius(calibration.get(frozen.algorithm, []))
        calibration_count, test_count = len(calibration["persistence"]), len(test["persistence"])
        results.append(ForecastComparison(
            resource=frozen.resource, horizon_seconds=frozen.horizon_seconds, unit=frozen.unit,
            frozen_algorithm=frozen.algorithm, calibration_count=calibration_count, test_count=test_count,
            empirical_radius=radius,
            methods=[MethodResult(algorithm=method, metrics=errors(
                test[method], radius if method == frozen.algorithm and test_count >= MIN_FORECAST_REVIEW else None,
            )) for method in methods],
            formal_ready=ready and not capped and radius is not None and min(calibration_count, test_count) >= MIN_FORECAST_REVIEW,
        ))
    return results, calibration_end, capped


def run_evaluation(
    repository: SQLiteRepository, interval: float, criteria: ReadinessCriteria, clock: Callable[[], datetime] = utc_now,
) -> EvaluationReport:
    now = clock()
    baseline_store = ArtifactStore(repository.path.parent / (repository.path.stem + "-baselines"))
    current_baseline = baseline_store.latest()
    model_store = ModelStore(repository.path)
    model = model_store.latest()
    forecast = ForecastStore(repository.path).latest()
    store = EvaluationStore(repository.path)
    previous = store.latest()
    cutoffs = [now - timedelta(days=FRESH_DAYS)]
    if current_baseline:
        cutoffs.append(baseline_cutoff(baseline_store, current_baseline))
    if model:
        cutoffs.append(model.examined_through_utc)
    if forecast:
        cutoffs.append(forecast.examined_through_utc)
    if previous:
        cutoffs.append(previous.examined_through_utc)
    cutoff = max(cutoffs)
    if cutoff > now:
        raise ValueError("The current time is before an already examined cutoff.")
    start = min(now, cutoff + TICK)
    fresh = omit_straddling_sessions(read_source(repository, start, now), cutoff)
    start = fresh.start
    recent_start = max(start, now - timedelta(hours=RECENT_HOURS))
    pinned = baseline_store.read(model.baseline_version) if model else current_baseline
    limits = [
        "Only observations strictly later than the maximal archived evaluation cutoff enter this report.",
        "The fresh comparison uses the saved models, thresholds and forecasting coefficients.",
        "Owner labels describe workload context. Ground-truth anomaly labels and detection accuracy are unavailable.",
        "The evaluation never activates anomaly scoring or predictive alerts.",
    ]
    drift_limits = [
        "Distances compare 60-second block medians using at least three valid readings per block and eight blocks per cohort.",
        "Block medians reduce serial dependence. Review bands are descriptive and carry no significance tests.",
        "Variation may reflect workload changes, collection conditions or another unobserved cause.",
    ]
    train = []
    rows = []
    recent = []
    profile_results = []
    if pinned and pinned.feature_schema == FEATURE_SCHEMA:
        windows = tuple(pinned.rolling_windows_seconds)
        rows = projected(fresh, "test", COLUMNS, windows, interval)
        recent = [row for row in rows if row.timestamp_utc >= recent_start]
        training_partition = next(item for item in pinned.splits if item.split == "train")
        train, reproduced = replay_partition(repository, pinned, training_partition)
        if not reproduced:
            train = []
            limits.append("Saved training history could only be partially replayed.")
    else:
        limits.append("The referenced statistical artifact is unavailable or uses another feature schema.")

    if model and pinned and train:
        bundle = model_store.load_trusted(model.version)
        train, _ = prepare_matrix(train, bundle.schema, bundle.features)
        general = next(item for item in model.profiles if item.context == "general")
        if len(train) != general.training_rows:
            train = []
            limits.append("Complete training rows do not match the model manifest.")
        elif not fresh.truncated:
            for scoped_model in model.profiles:
                statistical = pick_profile(pinned.profiles, scoped_model.context, scoped_model.context != "general")
                if statistical is None:
                    continue
                population = context_rows(rows, scoped_model.context)
                training = context_rows(train, scoped_model.context)
                if not training:
                    continue
                history = profile(training, scoped_model.historical, scoped_model.context)
                result = compare_partition(
                    "test", population, bundle.features, bundle.forests[scoped_model.context], statistical,
                    history, pinned.configuration.threshold, interval, permit_scores=True,
                )
                latency = None
                if result.statistical_scores is not None:
                    paired, _, _ = jointly_scoreable(population, bundle.features, statistical)
                    started = time.perf_counter()
                    scores = [max(abs((row.features[item.feature] - item.median) / item.scale)
                                  for item in statistical.features) for row in paired]
                    latency = (time.perf_counter() - started) * 1_000
                    if len(scores) != result.jointly_scoreable or not all(math.isfinite(value) for value in scores):
                        raise ValueError("Paired statistical scoring did not reconcile.")
                profile_results.append(AnomalyComparison(context=scoped_model.context, results=result, statistical_batch_ms=latency))

    if not profile_results:
        limits.append("A compatible model pair and complete fresh source are required for paired anomaly evaluation.")
    if not any(item.workload_session_id is not None for item in recent):
        drift_limits.append("Recent observations have no owner workload labels.")
    if fresh.truncated:
        drift_limits.append("A source cap prevents publishing drift distances.")
    drift = DriftAssessment(
        source_model=model.version if model else None, training_rows=len(train), recent_rows=len(recent),
        recent_from_utc=recent_start, recent_to_utc=now,
        owner_labelled_recent=sum(row.workload_session_id is not None for row in recent),
        columns=[drift_for(key, train, recent, interval) for key in sorted(COLUMNS)] if train and not fresh.truncated else [],
        limitations=drift_limits,
    )
    period_start = now - timedelta(days=14)
    with repository.analysis_rows(period_start, now, MAX_REPORT_ROWS + 1) as raw:
        report = analyze(raw, start=period_start, end=now, interval=interval, limit=MAX_REPORT_ROWS, criteria=criteria)
    ready = report.readiness.state == "ready_for_baseline"
    forecast_results, calibration_end, truncated = (
        frozen_forecast_comparison(repository, forecast, start, now, interval, ready)
        if forecast is not None else ([], now, False)
    )
    if not forecast_results:
        limits.append("A saved forecasting candidate is required before measuring errors.")
    result = EvaluationReport(
        version=uuid4(), created_utc=now, fresh_start_utc=start, examined_through_utc=now,
        forecast_calibration_end_utc=calibration_end, raw_fresh_rows=len(fresh.observations),
        source_truncated=fresh.truncated or truncated,
        baseline_version=pinned.version if pinned else None, isolation_version=model.version if model else None,
        forecast_version=forecast.version if forecast else None,
        statistical_threshold=pinned.configuration.threshold if pinned else None,
        forest_threshold=next((item.score_threshold for item in model.profiles if item.context == "general"), None) if model else None,
        drift=drift, anomaly=profile_results, forecasts=forecast_results, limitations=limits, artifact_checksum="",
    )
    return store.write(result)


def main() -> None:
    from backend.api import DEFAULT_DATABASE

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    parser.add_argument("--sample-interval", type=float, default=5)
    args = parser.parse_args()
    if not 1 <= args.sample_interval <= 3600:
        parser.error("Choose the existing collector interval in seconds.")
    criteria = ReadinessCriteria.model_validate_json(os.environ.get("TRION_READINESS_CRITERIA", "{}"))
    result = run_evaluation(SQLiteRepository(args.database.resolve()), args.sample_interval, criteria)
    print(f"Saved evaluation {result.version} from {result.raw_fresh_rows:,} fresh observations.")


if __name__ == "__main__":
    main()
