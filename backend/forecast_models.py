from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from backend.intelligence_models import DatasetSummary, ReadinessCriteria, ReadinessReport

Resource = Literal["cpu", "ram", "storage"]
Algorithm = Literal["persistence", "rolling_mean", "exponential_smoothing", "lagged_linear", "linear_trend", "robust_trend"]
ForecastStage = Literal["validation", "calibration", "test"]


class ForecastRequest(BaseModel, extra="forbid", allow_inf_nan=False):
    history_days: int = Field(default=7, ge=2, le=14, strict=True)
    utilization_bucket_seconds: Literal[10, 15, 30, 60] = 30
    storage_bucket_minutes: Literal[15, 30, 60] = 60
    utilization_horizons_minutes: list[Literal[1, 5, 15]] = Field(default_factory=lambda: [1, 5, 15], min_length=1, max_length=3)
    storage_threshold_pct: float = Field(default=90, ge=50, le=99.9)
    cpu_threshold_pct: float = Field(default=90, ge=50, le=100)
    ram_threshold_pct: float = Field(default=90, ge=50, le=100)

    @model_validator(mode="after")
    def unique_horizons(self) -> "ForecastRequest":
        if len(set(self.utilization_horizons_minutes)) != len(self.utilization_horizons_minutes):
            raise ValueError("Choose distinct CPU and RAM horizons.")
        return self


class WorkerRequest(BaseModel):
    database: Path
    interval: float
    criteria: ReadinessCriteria
    configuration: ForecastRequest


class HistoryPoint(BaseModel):
    timestamp_utc: AwareDatetime
    value: float
    observations: int
    segment: int


class ResourceHistory(BaseModel):
    resource: Resource
    unit: Literal["percent", "bytes"]
    bucket_seconds: int
    observed_utc: AwareDatetime | None
    observed_value: float | None
    capacity_bytes: int | None = None
    available_bytes: int | None = None
    volume: str | None = None
    missing_readings: int
    gap_count: int
    points: list[HistoryPoint]


class ForecastHistory(BaseModel):
    start_utc: AwareDatetime
    end_utc: AwareDatetime
    truncated: bool
    resources: list[ResourceHistory]


class ErrorMetrics(BaseModel):
    forecasts: int
    mae: float | None
    rmse: float | None
    median_absolute_error: float | None
    interval_coverage_pct: float | None = None


class MethodResult(BaseModel):
    algorithm: Algorithm
    metrics: ErrorMetrics


class PartitionEvaluation(BaseModel):
    stage: ForecastStage
    start_utc: AwareDatetime
    end_utc: AwareDatetime
    forecasts: int
    methods: list[MethodResult]


class PredictionInterval(BaseModel):
    lower: float
    upper: float
    calibration_forecasts: int
    method: Literal["empirical_validation_residuals"] = "empirical_validation_residuals"


class HorizonForecast(BaseModel):
    resource: Resource
    horizon_seconds: int
    unit: Literal["percent", "bytes"]
    algorithm: Algorithm
    selection_reason: str
    training_first_utc: AwareDatetime | None
    training_last_utc: AwareDatetime | None
    training_buckets: int
    parameters: dict[str, float | list[float]]
    origin_utc: AwareDatetime | None
    target_utc: AwareDatetime | None
    observed_value: float | None
    forecast_value: float | None
    interval: PredictionInterval | None
    configured_threshold: float | None
    saturation: Literal["unavailable", "transient_spike", "sustained_observed", "observed_threshold",
                        "preliminary_crossing", "below_threshold"]
    supporting_trend: str
    status: Literal["unavailable", "preliminary", "validated_for_review"]
    evaluation_ready: bool
    operational_ready: Literal[False] = False
    evaluation: list[PartitionEvaluation]
    limitations: list[str]


class StorageTrend(BaseModel):
    window_seconds: int
    observed_span_seconds: float
    buckets: int
    linear_bytes_per_day: float | None
    robust_bytes_per_day: float | None
    direction: Literal["unavailable", "stable", "increasing", "decreasing"]


class CrossingEstimate(BaseModel):
    threshold_pct: float
    status: Literal["unavailable", "already_reached", "estimated_for_review"]
    estimated_utc: AwareDatetime | None = None
    scenario_early_utc: AwareDatetime | None = None
    scenario_late_utc: AwareDatetime | None = None
    reason: str


class StorageOutlook(BaseModel):
    observation_utc: AwareDatetime | None
    used_bytes: float | None
    available_bytes: int | None
    capacity_bytes: int | None
    volume: str | None
    short_trend: StorageTrend
    long_trend: StorageTrend
    threshold: CrossingEstimate
    exhaustion: CrossingEstimate


class ForecastCandidate(BaseModel):
    version: UUID
    previous_version: UUID | None
    schema_version: Literal["trion-forecast-v1"] = "trion-forecast-v1"
    created_at_utc: AwareDatetime
    examined_through_utc: AwareDatetime
    previous_holdout_cutoff_utc: AwareDatetime
    configuration: ForecastRequest
    artifact_checksum: str
    dataset: DatasetSummary
    readiness: ReadinessReport
    history: ForecastHistory
    forecasts: list[HorizonForecast]
    storage: StorageOutlook
    operational_active: Literal[False] = False
    limitations: list[str]


class ForecastInventory(BaseModel):
    pipeline_ready: Literal[True] = True
    build_in_progress: bool
    latest: ForecastCandidate | None
    operational_active: Literal[False] = False
