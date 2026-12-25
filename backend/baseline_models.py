from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field

from backend.features import Coverage, SplitSummary
from backend.intelligence_models import DatasetSummary, Distribution, ReadinessReport

Context = Literal["general", "idle", "browsing", "coding", "video_playback", "gaming", "multitasking", "other"]


class BaselineRequest(BaseModel, extra="forbid", allow_inf_nan=False):
    days: int = Field(default=2, ge=2, le=14, strict=True)
    threshold: float = Field(default=3.5, ge=2, le=10)


class FeatureDecision(BaseModel):
    feature: str
    unit: str
    selected: bool
    reason: str
    training_observations: int | None = None
    correlated_with: str | None = None
    correlation: float | None = None


class RobustFeature(BaseModel):
    feature: str
    unit: str
    count: int
    median: float
    mad: float
    iqr: float
    p05: float
    p25: float
    p75: float
    p95: float
    scale: float
    scale_method: Literal["mad", "iqr"]


class BaselineProfile(BaseModel):
    context: Context
    training_rows: int
    train_start_utc: AwareDatetime
    train_end_utc: AwareDatetime
    features: list[RobustFeature]


class Deviation(BaseModel):
    feature: str
    observed: float | None
    median: float
    variability: float
    variability_method: Literal["mad", "iqr"]
    p05: float
    p95: float
    unit: str
    score: float | None
    direction: Literal["high", "low", "at_median"] | None
    explanation: str


class EvaluationExample(BaseModel):
    timestamp_utc: AwareDatetime
    workload: str
    deviation: Deviation


class EvaluationPartition(BaseModel):
    split: Literal["validation", "test"]
    available_rows: int
    scored_rows: int
    supported_seconds: float
    sufficient: bool
    threshold_crossings: int | None
    crossing_pct: float | None
    row_max_abs_score: Distribution | None
    example: EvaluationExample | None


class ProfileEvaluation(BaseModel):
    context: Context
    validation: EvaluationPartition
    test: EvaluationPartition


class BaselineArtifact(BaseModel):
    schema_version: Literal["trion-robust-v1"]
    feature_schema: str
    version: UUID
    previous_version: UUID | None
    created_at_utc: AwareDatetime
    configuration: BaselineRequest
    sample_interval_seconds: float
    rolling_windows_seconds: list[int]
    split_strategy: Literal["observed-count-v1"]
    dataset: DatasetSummary
    readiness: ReadinessReport
    session_coverage: Coverage
    source_truncated: bool
    splits: list[SplitSummary]
    decisions: list[FeatureDecision]
    profiles: list[BaselineProfile]
    evaluations: list[ProfileEvaluation]
    evaluation_ready: bool
    operational_active: Literal[False] = False
    blockers: list[str]


class BaselineSummary(BaseModel):
    pipeline_ready: Literal[True] = True
    candidate: BaselineArtifact | None
    operational_active: Literal[False] = False


class BaselineComparison(BaseModel):
    version: UUID | None
    observation_utc: AwareDatetime | None
    workload: str | None
    owner_labelled: bool
    profile: Context | None
    profile_source: Literal["workload", "general", "unavailable"]
    readiness_state: str | None
    operational_active: Literal[False] = False
    scoring: Literal["operational_scoring_unavailable"] = "operational_scoring_unavailable"
    explanation: str
    comparisons: list[Deviation]
