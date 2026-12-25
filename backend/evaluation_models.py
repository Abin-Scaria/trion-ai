from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel

from backend.drift import DriftColumn
from backend.forecast_models import Algorithm, MethodResult, Resource
from backend.ml_models import PartitionResult


class DriftAssessment(BaseModel):
    source_model: UUID | None
    training_rows: int
    recent_rows: int
    recent_from_utc: AwareDatetime
    recent_to_utc: AwareDatetime
    owner_labelled_recent: int
    columns: list[DriftColumn]
    limitations: list[str]


class AnomalyComparison(BaseModel):
    context: str
    results: PartitionResult
    statistical_batch_ms: float | None


class ForecastComparison(BaseModel):
    resource: Resource
    horizon_seconds: int
    unit: Literal["percent", "bytes"]
    frozen_algorithm: Algorithm
    calibration_count: int
    test_count: int
    empirical_radius: float | None
    methods: list[MethodResult]
    formal_ready: bool


class EvaluationReport(BaseModel):
    version: UUID
    created_utc: AwareDatetime
    fresh_start_utc: AwareDatetime
    examined_through_utc: AwareDatetime
    forecast_calibration_end_utc: AwareDatetime
    raw_fresh_rows: int
    source_truncated: bool
    baseline_version: UUID | None
    isolation_version: UUID | None
    forecast_version: UUID | None
    statistical_threshold: float | None
    forest_threshold: float | None
    drift: DriftAssessment
    anomaly: list[AnomalyComparison]
    forecasts: list[ForecastComparison]
    limitations: list[str]
    artifact_checksum: str
