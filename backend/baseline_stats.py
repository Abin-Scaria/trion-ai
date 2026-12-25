"""Training-only robust feature selection, fitting and offline deviation evaluation."""
import math
from array import array
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Literal

from backend.baseline_models import (
    BaselineProfile, Context, Deviation, EvaluationExample, EvaluationPartition, FeatureDecision, RobustFeature,
)
from backend.features import DEFAULT_WINDOWS, DatasetRow, feature_units
from backend.intelligence import distribution

WINDOWS = (60,)
CANDIDATES = (
    "cpu_pct", "ram_pct", "network_rx_bytes_per_sec", "network_tx_bytes_per_sec", "disk_pct",
    "cpu_pct_median_60s", "cpu_pct_mad_60s", "ram_pct_median_60s",
    "network_rx_bytes_per_sec_median_60s", "network_tx_bytes_per_sec_median_60s",
)
COLUMNS = frozenset(CANDIDATES)
UNITS = feature_units(DEFAULT_WINDOWS)
CONTEXTS: tuple[Context, ...] = ("idle", "browsing", "coding", "video_playback", "gaming", "multitasking", "other")
MIN_TRAIN = 100
MIN_WORKLOAD_TRAIN = 150
MIN_HELD_OUT = 100
MIN_HELD_OUT_SECONDS = 600
MAX_MISSING = 0.20
MAX_CORRELATION = 0.95
MAD_NORMAL = 0.6744897501960817
IQR_NORMAL = 1.3489795003921634


def valid(value: float | None) -> bool:
    return value is not None and math.isfinite(value) and value >= 0


def estimate(key: str, values: Sequence[float]) -> RobustFeature | None:
    stats = distribution(values)
    if stats is None:
        return None
    tolerance = max(1e-9, 1e-6 * max(stats.median, stats.p95))
    if stats.mad > tolerance:
        scale = stats.mad / MAD_NORMAL
        method = "mad"
    elif stats.iqr > tolerance:
        scale = stats.iqr / IQR_NORMAL
        method = "iqr"
    else:
        return None
    return RobustFeature(
        feature=key, unit=UNITS[key], count=stats.count, median=stats.median, mad=stats.mad, iqr=stats.iqr,
        p05=stats.p05, p25=stats.p25, p75=stats.p75, p95=stats.p95, scale=scale, scale_method=method,
    )


def correlation(rows: Sequence[DatasetRow], a: RobustFeature, b: RobustFeature) -> float | None:
    pairs = ((row.features.get(a.feature), row.features.get(b.feature)) for row in rows)
    x, y = array("d"), array("d")
    for left, right in pairs:
        if valid(left) and valid(right):
            x.append(min(a.p95, max(a.p05, left)) / max(1, a.p95))
            y.append(min(b.p95, max(b.p05, right)) / max(1, b.p95))
    count = len(x)
    if count < MIN_TRAIN:
        return None
    mean_x, mean_y = math.fsum(x) / count, math.fsum(y) / count
    var_x = math.fsum((value - mean_x) ** 2 for value in x)
    var_y = math.fsum((value - mean_y) ** 2 for value in y)
    if not var_x or not var_y:
        return None
    return max(-1, min(1, math.fsum((left - mean_x) * (right - mean_y) for left, right in zip(x, y))
                       / math.sqrt(var_x) / math.sqrt(var_y)))


def structural_reason(key: str) -> str:
    if key.endswith(("_change", "_rate")):
        return "Excluded by design: adjacent differences are sensitive to jitter, resets and brief spikes."
    if key.startswith("disk_pct_"):
        return "Excluded by design: additional rolling storage columns repeat a slow-moving level."
    if not key.endswith("_60s"):
        return "Excluded by design: one rolling horizon avoids overlapping copies of the same signal."
    return "Excluded by design: the shortlist uses levels, rolling medians and CPU MAD to avoid redundant summaries."


def fit_feature(key: str, rows: Sequence[DatasetRow], minimum: int) -> tuple[RobustFeature | None, int, str]:
    values = [value for row in rows if valid(value := row.features.get(key))]
    count = len(values)
    if count < minimum:
        return None, count, f"Fewer than {minimum} valid training observations."
    if count / len(rows) < (1 - MAX_MISSING):
        return None, count, "More than 20% of training observations are unavailable."
    fitted = estimate(key, values)
    if fitted is None:
        label = "Constant on training observations." if min(values) == max(values) else "Near-constant robust training spread."
        return None, count, label
    return fitted, count, "Selected from training observations."


def feature_selection(rows: Iterable[DatasetRow]) -> tuple[list[FeatureDecision], list[RobustFeature]]:
    train = [row for row in rows if row.split == "train"]
    chosen: list[RobustFeature] = []
    decisions = {}
    for key in CANDIDATES:
        fitted, count, reason = fit_feature(key, train, MIN_TRAIN)
        related = None
        coefficient = None
        if fitted is not None:
            for previous in chosen:
                value = correlation(train, fitted, previous)
                if value is not None and abs(value) >= MAX_CORRELATION:
                    related, coefficient = previous.feature, value
                    fitted = None
                    reason = "Redundant with a higher-priority feature on paired training observations."
                    break
        if fitted is not None:
            chosen.append(fitted)
        decisions[key] = FeatureDecision(feature=key, unit=UNITS[key], selected=fitted is not None,
                                         reason=reason, training_observations=count,
                                         correlated_with=related, correlation=coefficient)
    return [
        decisions.get(key) or FeatureDecision(feature=key, unit=unit, selected=False, reason=structural_reason(key))
        for key, unit in UNITS.items()
    ], chosen


def profile(
    rows: Sequence[DatasetRow], features: list[RobustFeature], context: Context,
) -> BaselineProfile:
    return BaselineProfile(context=context, training_rows=len(rows), train_start_utc=rows[0].timestamp_utc,
                           train_end_utc=rows[-1].timestamp_utc, features=features)


def fit_profiles(rows: Sequence[DatasetRow], general: list[RobustFeature]) -> list[BaselineProfile]:
    train = [row for row in rows if row.split == "train"]
    if not general:
        return []
    profiles = [profile(train, general, "general")]
    for context in CONTEXTS:
        labelled = [row for row in train if row.workload == context and row.workload_session_id is not None]
        if len(labelled) >= MIN_WORKLOAD_TRAIN:
            features = [fitted for feature in general
                        if (fitted := fit_feature(feature.feature, labelled, MIN_WORKLOAD_TRAIN)[0]) is not None]
            if features:
                profiles.append(profile(labelled, features, context))
    return profiles


def pick_profile(
    profiles: Sequence[BaselineProfile], workload: str, owner_labelled: bool,
) -> BaselineProfile | None:
    if owner_labelled:
        match = next((item for item in profiles if item.context == workload), None)
        if match is not None:
            return match
    return next((item for item in profiles if item.context == "general"), None)


def deviation(feature: RobustFeature, value: float | None, threshold: float, *, offline: bool) -> Deviation:
    safe = value if valid(value) else None
    score = None
    if safe is None:
        explanation = "The measured feature is unavailable or invalid."
    elif not offline:
        explanation = "Range comparison only. Operational scoring is disabled."
    else:
        signed = (safe - feature.median) / feature.scale
        if math.isfinite(signed):
            score = signed
            direction = "high" if signed > 0 else "low" if signed < 0 else "at_median"
            if abs(signed) >= threshold:
                explanation = f"Unusually {direction} relative to this training profile at the chosen threshold."
            else:
                explanation = "Within the chosen statistical threshold."
        else:
            explanation = "The deviation exceeds the score's numeric range."
    return Deviation(
        feature=feature.feature, observed=safe, median=feature.median, variability=feature.scale,
        variability_method=feature.scale_method, p05=feature.p05, p95=feature.p95, unit=feature.unit,
        score=score, direction=("high" if score > 0 else "low" if score < 0 else "at_median") if score is not None else None,
        explanation=explanation,
    )


class HeldOut:
    def __init__(self) -> None:
        self.available = 0
        self.scores = array("d")
        self.crossings = 0
        self.seconds = 0.0
        self.previous: datetime | None = None
        self.example: EvaluationExample | None = None
        self.extreme = 0.0

    def observe(self, row: DatasetRow, features: Sequence[RobustFeature], threshold: float, interval: float) -> None:
        self.available += 1
        values = [(feature, row.features.get(feature.feature)) for feature in features]
        if any(not valid(value) for _, value in values):
            return
        scaled = [abs((value - feature.median) / feature.scale) for feature, value in values]
        if any(not math.isfinite(value) for value in scaled):
            return
        extreme_index = max(range(len(scaled)), key=scaled.__getitem__)
        maximum = scaled[extreme_index]
        self.scores.append(maximum)
        self.seconds += interval if self.previous is None else min(interval, (row.timestamp_utc - self.previous).total_seconds())
        self.previous = row.timestamp_utc
        if maximum >= threshold:
            self.crossings += 1
            if maximum > self.extreme:
                self.extreme = maximum
                feature, value = values[extreme_index]
                self.example = EvaluationExample(timestamp_utc=row.timestamp_utc, workload=row.workload,
                                                 deviation=deviation(feature, value, threshold, offline=True))

    def report(self, split: Literal["validation", "test"]) -> EvaluationPartition:
        count = len(self.scores)
        sufficient = count >= MIN_HELD_OUT and self.seconds >= MIN_HELD_OUT_SECONDS
        return EvaluationPartition(
            split=split, available_rows=self.available, scored_rows=count, supported_seconds=self.seconds,
            sufficient=sufficient, threshold_crossings=self.crossings if sufficient else None,
            crossing_pct=100 * self.crossings / count if sufficient else None,
            row_max_abs_score=distribution(self.scores) if sufficient else None,
            example=self.example if sufficient else None,
        )
