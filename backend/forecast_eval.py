"""Frozen model choice, walk-forward partitions and per-horizon review gates."""
from datetime import datetime, timedelta

from backend.forecast_data import Series
from backend.forecast_math import (
    DISK_METHODS, UTIL_METHODS, crossing, errors, fit_lag, interval_for, pairs, predictions, residual_radius, storage_trend, tail,
)
from backend.forecast_models import (
    Algorithm, ForecastStage, HorizonForecast, MethodResult, PartitionEvaluation, ResourceHistory, StorageOutlook,
)

MIN_SELECTION = 12
MIN_REVIEW = 30
MIN_RELATIVE_GAIN = 0.05
Sample = tuple[float, float, float]


def walk(
    series: Series, horizon: int, period: tuple[datetime, datetime],
    methods: tuple[Algorithm, ...], coefficients: list[float] | None,
) -> dict[Algorithm, list[Sample]]:
    result: dict[Algorithm, list[Sample]] = {method: [] for method in methods}
    for index, actual in pairs(series, horizon, *period):
        estimates = predictions(series, index, horizon, coefficients)
        if all(method in estimates for method in methods):
            upper = (actual.capacity or 0) if series.resource == "storage" else 100
            for method in methods:
                result[method].append((estimates[method], actual.value, upper))
    return result


def select(models: dict[Algorithm, list[Sample]]) -> tuple[Algorithm, str]:
    reference = errors(models["persistence"])
    if reference.forecasts < MIN_SELECTION or reference.mae is None:
        return "persistence", "Persistence retained because paired validation support is insufficient."
    best = min(models, key=lambda key: errors(models[key]).mae)
    best_mae = errors(models[best]).mae
    if best != "persistence" and reference.mae > 0 and best_mae <= reference.mae * (1 - MIN_RELATIVE_GAIN):
        return best, "Lowest paired validation MAE with at least 5% improvement over persistence."
    return "persistence", "Validation provided no qualifying improvement over persistence."


def is_fresh(observation: ResourceHistory, now: datetime, interval: float) -> bool:
    return observation.observed_utc is not None and 0 <= (
        now - observation.observed_utc
    ).total_seconds() <= max(3 * interval, 60)


def horizon_forecast(
    series: Series, observation: ResourceHistory, horizon: int, threshold: float | None,
    train_start: datetime, cutoff: datetime, periods: dict[ForecastStage, tuple[datetime, datetime]],
    overall_ready: bool, truncated: bool, now: datetime, interval: float,
) -> HorizonForecast:
    coefficients = fit_lag(series, horizon, train_start, cutoff) if series.resource != "storage" else None
    methods = DISK_METHODS if series.resource == "storage" else tuple(
        method for method in UTIL_METHODS if method != "lagged_linear" or coefficients is not None
    )
    validation = walk(series, horizon, periods["validation"], methods, coefficients)
    algorithm, reason = select(validation)
    calibration = walk(series, horizon, periods["calibration"], methods, coefficients)
    radius = residual_radius(calibration[algorithm])
    test = walk(series, horizon, periods["test"], methods, coefficients)
    scores = {"validation": validation, "calibration": calibration, "test": test}
    evaluation = [
        PartitionEvaluation(stage=stage, start_utc=period[0], end_utc=period[1],
                            forecasts=len(scores[stage]["persistence"]),
                            methods=[MethodResult(algorithm=method, metrics=errors(
                                scores[stage][method],
                                radius if stage == "test" and method == algorithm and len(test[method]) >= MIN_REVIEW else None,
                            )) for method in methods])
        for stage, period in periods.items()
    ]
    ready = overall_ready and not truncated and radius is not None and all(
        row.forecasts >= MIN_REVIEW for row in evaluation
    )
    training = [point for point in series.points if train_start <= point.stamp < cutoff]
    train_first, train_last = (training[0].stamp, training[-1].stamp) if training else (None, None)
    limitations = []
    origin = series.points[-1] if series.points else None
    point = bounds = target = None
    current_origin = origin is not None and origin.segment == series.segment and (
        now - origin.stamp
    ).total_seconds() <= 2 * series.width
    if not truncated and is_fresh(observation, now, interval) and current_origin:
        estimates = predictions(series, len(series.points) - 1, horizon, coefficients)
        if algorithm not in estimates:
            selected_name = algorithm.replace("_", " ")
            algorithm = "persistence"
            reason = f"Validation selected {selected_name}. The latest segment lacks its required history, so the point forecast uses persistence."
            limitations.append("The fallback does not inherit the selected model's evaluation or interval.")
            ready = False
        else:
            capacity = observation.capacity_bytes if series.resource == "storage" else 100
            if capacity is not None:
                bounds = interval_for(estimates[algorithm], radius, capacity, len(calibration[algorithm]))
        point = estimates[algorithm]
        target = origin.stamp + timedelta(seconds=horizon)
        if target <= now:
            point = bounds = target = None
            limitations.append("The latest closed bucket is too old for this forecast horizon.")
    else:
        limitations.append("A recent measurement and completed bucket in the current segment are required.")
    if not overall_ready:
        limitations.append("Overall history and coverage requirements remain unmet.")
    if radius is None:
        limitations.append("Fewer than 30 independent-of-selection calibration residuals are available.")
    if any(row.forecasts < MIN_REVIEW for row in evaluation):
        limitations.append("One or more fresh partitions have fewer than 30 paired forecasts.")
    if truncated:
        limitations.append("The source query reached its history or session limit.")

    recent = tail(series.points, len(series.points) - 1, 5) if current_origin and not truncated else []
    observed = observation.observed_value
    saturation = "unavailable"
    supporting = "Insufficient comparable recent observations."
    if is_fresh(observation, now, interval) and observed is not None and threshold is not None:
        if len(recent) >= 2:
            change = recent[-1].value - recent[0].value
            span = (recent[-1].stamp - recent[0].stamp).total_seconds()
            supporting = (f"{change:+.0f} B" if series.resource == "storage" else f"{change:+.2f} percentage points")
            supporting += f" between observed buckets across {span:g} seconds."
        consecutive = []
        for item in reversed(recent):
            if item.value < threshold or (consecutive and consecutive[-1].stamp - item.stamp != timedelta(seconds=series.width)):
                break
            consecutive.append(item)
        if observed >= threshold and len(consecutive) >= 2 and (
            consecutive[0].stamp - consecutive[-1].stamp
        ).total_seconds() >= 60:
            saturation = "sustained_observed"
        elif observed >= threshold:
            saturation = "transient_spike" if series.resource != "storage" else "observed_threshold"
        elif point is not None and point >= threshold:
            saturation = "preliminary_crossing"
        else:
            saturation = "below_threshold"

    return HorizonForecast(
        resource=series.resource, horizon_seconds=horizon, unit=observation.unit, algorithm=algorithm,
        selection_reason=reason, training_first_utc=train_first, training_last_utc=train_last,
        training_buckets=len(training), parameters={"bucket_seconds": series.width, "smoothing_half_life_seconds": 120,
                                                     **({"lagged_linear_coefficients": coefficients} if coefficients else {})},
        origin_utc=origin.stamp if target is not None and origin else None, target_utc=target,
        observed_value=observed, forecast_value=point, interval=bounds, configured_threshold=threshold,
        saturation=saturation, supporting_trend=supporting,
        status="unavailable" if point is None else "validated_for_review" if ready else "preliminary",
        evaluation_ready=ready, evaluation=evaluation, limitations=limitations,
    )


def storage_outlook(
    series: Series, current: ResourceHistory, forecasts: list[HorizonForecast], threshold: float,
    now: datetime, interval: float,
) -> StorageOutlook:
    recent = tail(series.points, len(series.points) - 1, 672) if series.points and series.points[-1].segment == series.segment else []
    short = storage_trend(recent, 86_400, current.capacity_bytes)
    long = storage_trend(recent, 7 * 86_400, current.capacity_bytes)
    day = next((item for item in forecasts if item.resource == "storage" and item.horizon_seconds == 86_400), None)
    reviewed = False
    if day is not None and day.status == "validated_for_review" and day.algorithm != "persistence":
        methods = next(item.methods for item in day.evaluation if item.stage == "test")
        baseline = next(item.metrics.mae for item in methods if item.algorithm == "persistence")
        candidate = next(item.metrics.mae for item in methods if item.algorithm == day.algorithm)
        reviewed = baseline is not None and candidate is not None and candidate < baseline
    stale = not is_fresh(current, now, interval)
    return StorageOutlook(
        observation_utc=current.observed_utc, used_bytes=current.observed_value, available_bytes=current.available_bytes,
        capacity_bytes=current.capacity_bytes, volume=current.volume, short_trend=short, long_trend=long,
        threshold=crossing(current, short, long, threshold, reviewed, stale),
        exhaustion=crossing(current, short, long, 100, reviewed, stale),
    )
