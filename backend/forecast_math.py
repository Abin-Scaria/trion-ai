"""Interpretable point forecasts and residual summaries."""
import math
from collections.abc import Sequence
from datetime import datetime, timedelta
from statistics import median

from backend.forecast_data import Point, Series
from backend.forecast_models import Algorithm, CrossingEstimate, ErrorMetrics, PredictionInterval, ResourceHistory, StorageTrend

DAY = 86_400
MIN_LAG_TRAIN = 30
MIN_CALIBRATION = 30
EMPIRICAL_LEVEL = 0.90
UTIL_METHODS: tuple[Algorithm, ...] = ("persistence", "rolling_mean", "exponential_smoothing", "lagged_linear")
DISK_METHODS: tuple[Algorithm, ...] = ("persistence", "linear_trend", "robust_trend")


def tail(points: Sequence[Point], index: int, length: int) -> list[Point]:
    segment = points[index].segment
    result = []
    for position in range(index, max(-1, index - length), -1):
        if points[position].segment != segment:
            break
        result.append(points[position])
    return list(reversed(result))


def clamp(value: float, upper: float) -> float | None:
    return min(upper, max(0, value)) if math.isfinite(value) and upper > 0 else None


def linear(points: Sequence[Point], robust: bool) -> tuple[float, float] | None:
    if len(points) < 3:
        return None
    origin = points[-1]
    x = [(point.stamp - origin.stamp).total_seconds() / DAY for point in points]
    y = [point.value - origin.value for point in points]
    if not x[0] < 0:
        return None
    if robust:
        slopes = [(y[j] - y[i]) / (x[j] - x[i])
                  for i in range(len(x)) for j in range(i + 1, len(x)) if x[j] > x[i]]
        slope = median(slopes)
        return origin.value + median([value - slope * day for value, day in zip(y, x)]), slope
    mean_x, mean_y = math.fsum(x) / len(x), math.fsum(y) / len(y)
    ss = math.fsum((day - mean_x) ** 2 for day in x)
    slope = math.fsum((day - mean_x) * (value - mean_y) for day, value in zip(x, y)) / ss
    return origin.value + mean_y - slope * mean_x, slope


def lag_vector(points: Sequence[Point]) -> list[float] | None:
    if len(points) < 3:
        return None
    return [1, points[-1].value, points[-2].value,
            math.fsum(point.value for point in points[-3:]) / 3]


def pairs(series: Series, horizon: int, start: datetime, end: datetime):
    """Yield exact UTC horizon targets from the same segment and partition."""
    delta = timedelta(seconds=horizon)
    width = timedelta(seconds=series.width)
    by_time = {point.stamp: point for point in series.points}
    for index, origin in enumerate(series.points):
        if origin.stamp - width < start:
            continue
        if origin.stamp + delta >= end:
            break
        target = by_time.get(origin.stamp + delta)
        if target is not None and target.segment == origin.segment:
            yield index, target


def fit_lag(series: Series, horizon: int, start: datetime, end: datetime) -> list[float] | None:
    # Import only in the explicitly requested worker. Model reads and collection stay lightweight.
    import numpy as np

    designs = []
    targets = []
    for index, target in pairs(series, horizon, start, end):
        design = lag_vector(tail(series.points, index, 3))
        if design is not None:
            designs.append(design)
            targets.append(target.value)
    if len(designs) < MIN_LAG_TRAIN:
        return None
    coefficients, _, rank, _ = np.linalg.lstsq(np.asarray(designs), np.asarray(targets), rcond=None)
    return coefficients.tolist() if rank == 4 and np.isfinite(coefficients).all() else None


def predictions(series: Series, index: int, horizon: int, coefficients: list[float] | None) -> dict[Algorithm, float]:
    origin = series.points[index]
    upper = (origin.capacity or 0) if series.resource == "storage" else 100
    estimates: dict[Algorithm, float] = {"persistence": origin.value}
    if series.resource == "storage":
        recent = tail(series.points, index, 48)
        for method, robust in (("linear_trend", False), ("robust_trend", True)):
            fitted = linear(recent, robust)
            if fitted is not None:
                intercept, daily_slope = fitted
                value = clamp(intercept + daily_slope * horizon / DAY, upper)
                if value is not None:
                    estimates[method] = value
        return estimates
    recent = tail(series.points, index, 12)
    if len(recent) >= 3:
        estimates["rolling_mean"] = math.fsum(point.value for point in recent[-5:]) / min(len(recent), 5)
        smoothed = recent[0].value
        for prior, point in zip(recent, recent[1:]):
            alpha = 1 - math.exp(-math.log(2) * (point.stamp - prior.stamp).total_seconds() / 120)
            smoothed += alpha * (point.value - smoothed)
        estimates["exponential_smoothing"] = smoothed
        vector = lag_vector(recent)
        if coefficients is not None and vector is not None:
            value = clamp(math.fsum(coef * item for coef, item in zip(coefficients, vector)), upper)
            if value is not None:
                estimates["lagged_linear"] = value
    return estimates


def errors(samples: Sequence[tuple[float, float, float]], radius: float | None = None) -> ErrorMetrics:
    if not samples:
        return ErrorMetrics(forecasts=0, mae=None, rmse=None, median_absolute_error=None)
    absolute = [abs(estimate - actual) for estimate, actual, _ in samples]
    count = len(samples)
    coverage = None
    if radius is not None:
        covered = sum(max(0, estimate - radius) <= actual <= min(upper, estimate + radius)
                      for estimate, actual, upper in samples)
        coverage = covered / count * 100
    return ErrorMetrics(forecasts=count, mae=math.fsum(absolute) / count,
                        rmse=math.sqrt(math.fsum(error ** 2 for error in absolute) / count),
                        median_absolute_error=median(absolute), interval_coverage_pct=coverage)


def residual_radius(samples: Sequence[tuple[float, float, float]]) -> float | None:
    if len(samples) < MIN_CALIBRATION:
        return None
    ordered = sorted(abs(estimate - actual) for estimate, actual, _ in samples)
    rank = math.ceil((len(ordered) + 1) * EMPIRICAL_LEVEL)
    return ordered[rank - 1] if rank <= len(ordered) else None


def interval_for(value: float, radius: float | None, capacity: float, count: int) -> PredictionInterval | None:
    if radius is None:
        return None
    return PredictionInterval(lower=max(0, value - radius), upper=min(capacity, value + radius),
                              calibration_forecasts=count)


def storage_trend(points: Sequence[Point], window: int, capacity: int | None) -> StorageTrend:
    recent = [point for point in points if points[-1].stamp - point.stamp <= timedelta(seconds=window)] if points else []
    span = (recent[-1].stamp - recent[0].stamp).total_seconds() if len(recent) >= 2 else 0.0
    adequate = len(recent) >= 12 and span >= 2 * DAY if window > DAY else len(recent) >= 3 and span >= 7200
    plain, robust = (linear(recent, False), linear(recent, True)) if adequate else (None, None)
    direction = "unavailable"
    if robust is not None and capacity:
        minimum = max(2**20, capacity * 0.0001)
        direction = "increasing" if robust[1] > minimum else "decreasing" if robust[1] < -minimum else "stable"
    return StorageTrend(window_seconds=window, observed_span_seconds=span, buckets=len(recent), direction=direction,
                        linear_bytes_per_day=plain[1] if plain else None, robust_bytes_per_day=robust[1] if robust else None)


def crossing(
    current: ResourceHistory, short: StorageTrend, long: StorageTrend, threshold: float, reviewed: bool,
    stale: bool,
) -> CrossingEstimate:
    def unavailable(reason: str) -> CrossingEstimate:
        return CrossingEstimate(threshold_pct=threshold, status="unavailable", reason=reason)

    if current.observed_utc is None or current.observed_value is None or not current.capacity_bytes or stale:
        return unavailable("A recent, physically valid storage measurement is required.")
    remaining = current.capacity_bytes * threshold / 100 - current.observed_value
    if remaining <= 0:
        return CrossingEstimate(threshold_pct=threshold, status="already_reached",
                                reason="The latest observed usage has reached this threshold.")
    if short.direction in ("stable", "decreasing") or long.direction in ("stable", "decreasing"):
        return unavailable("Measured storage growth is stable or decreasing.")
    if not reviewed:
        return unavailable("The 24-hour storage trend has not beaten persistence on a sufficient fresh test.")
    rates = (short.robust_bytes_per_day, long.robust_bytes_per_day, long.linear_bytes_per_day)
    if (long.buckets < 12 or long.observed_span_seconds < 48 * 3600 or short.observed_span_seconds < 6 * 3600
            or any(rate is None or rate < max(2**20, current.capacity_bytes * 0.0001) for rate in rates)):
        return unavailable("Consistent positive growth over a sufficiently long, comparable storage regime is required.")
    earliest, latest = remaining / max(rates), remaining / min(rates)
    if max(rates) / min(rates) > 2 or latest > min(30, 3 * long.observed_span_seconds / DAY):
        return unavailable("Growth rates disagree or the crossing lies beyond the supported extrapolation window.")
    origin = current.observed_utc
    return CrossingEstimate(
        threshold_pct=threshold, status="estimated_for_review",
        estimated_utc=origin + timedelta(days=remaining / long.robust_bytes_per_day),
        scenario_early_utc=origin + timedelta(days=earliest), scenario_late_utc=origin + timedelta(days=latest),
        reason="Scenario range from the supported short and long storage slopes.",
    )
