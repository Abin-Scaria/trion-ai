"""Generate an explicit forecast candidate outside the monitoring process."""
import json
import sys
from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import uuid4

from agent.collector import utc_now
from backend.baselines import ArtifactStore, ArtifactUnavailable
from backend.features import TICK
from backend.forecast_data import MAX_ROWS, fresh_cuts, history, read_series
from backend.forecast_eval import horizon_forecast, storage_outlook
from backend.forecast_models import ForecastCandidate, ForecastStage, WorkerRequest
from backend.forecast_store import ForecastStore
from backend.intelligence import analyze
from backend.ml_models import TrainingUnavailable
from backend.ml_store import ModelStore
from backend.ml_worker import baseline_cutoff
from backend.storage import SQLiteRepository


def create_candidate(request: WorkerRequest, clock: Callable[[], datetime] = utc_now) -> ForecastCandidate:
    end = clock()
    configuration = request.configuration
    start = end - timedelta(days=configuration.history_days)
    repository = SQLiteRepository(request.database)
    store = ForecastStore(repository.path)
    previous = store.latest()
    baseline_store = ArtifactStore(repository.path.parent / (repository.path.stem + "-baselines"))
    baseline = baseline_store.latest()
    isolation = ModelStore(repository.path).latest()
    examined = [start]
    if baseline:
        examined.append(baseline_cutoff(baseline_store, baseline))
    if isolation:
        examined.append(isolation.examined_through_utc)
    if previous:
        examined.append(previous.examined_through_utc)
    if max(examined) > end:
        raise TrainingUnavailable("The system clock precedes the saved evaluation cutoff.")
    series, capped, workloads = read_series(repository, start, end, configuration, request.interval)

    cutoff = max(examined)
    if baseline is None and isolation is None and previous is None and series[0].points:
        points = series[0].points
        cutoff = points[int((len(points) - 1) * 0.55)].stamp
    fresh_start = min(end, cutoff + TICK)
    for left, right in workloads:
        if left <= cutoff < (right or end):
            fresh_start = min(end, max(fresh_start, right or end))
    if capped:
        fresh_start = end
    validation_end, calibration_end = fresh_cuts(series[0].points, fresh_start, end, workloads)
    periods: dict[ForecastStage, tuple[datetime, datetime]] = {
        "validation": (fresh_start, validation_end), "calibration": (validation_end, calibration_end),
        "test": (calibration_end, end),
    }
    observed = history(series, start, end, capped)
    with repository.analysis_rows(start, end, MAX_ROWS + 1) as rows:
        report = analyze(rows, start=start, end=end, interval=request.interval, limit=MAX_ROWS, criteria=request.criteria)
    overall_ready = report.readiness.state == "ready_for_baseline"
    forecasts = []
    for item, current in zip(series, observed.resources):
        if item.resource == "storage":
            horizons = (21_600, 86_400)
            threshold = current.capacity_bytes * configuration.storage_threshold_pct / 100 if current.capacity_bytes else None
        else:
            horizons = tuple(value * 60 for value in sorted(configuration.utilization_horizons_minutes))
            threshold = configuration.cpu_threshold_pct if item.resource == "cpu" else configuration.ram_threshold_pct
        for horizon in horizons:
            forecasts.append(horizon_forecast(
                item, current, horizon, threshold, start, cutoff, periods, overall_ready, capped, end, request.interval,
            ))
    storage = storage_outlook(series[-1], observed.resources[-1], forecasts, configuration.storage_threshold_pct,
                              end, request.interval)
    candidate = ForecastCandidate(
        version=uuid4(), previous_version=previous.version if previous else None, created_at_utc=clock(),
        examined_through_utc=end, previous_holdout_cutoff_utc=cutoff, configuration=configuration,
        artifact_checksum="", dataset=report.dataset, readiness=report.readiness, history=observed,
        forecasts=forecasts, storage=storage,
        limitations=[
            "This local candidate does not activate predictions or predictive alerts.",
            "Forecast errors describe the retained workload and collection periods.",
            "Residual intervals use an empirical calibration order statistic. Overlapping origins limit calibration claims.",
            "Storage estimates are conditional on comparable volume capacity and continued measured growth.",
        ],
    )
    return store.write(candidate)


def main() -> None:
    request = WorkerRequest.model_validate_json(sys.stdin.read(16_384))
    try:
        candidate = create_candidate(request)
    except TrainingUnavailable as error:
        print(json.dumps({"blocked": str(error)}))
    except ArtifactUnavailable:
        print(json.dumps({"storage_error": True}))
    else:
        print(json.dumps({"version": str(candidate.version)}))


if __name__ == "__main__":
    main()
