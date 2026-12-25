from typing import Annotated, Literal
from pathlib import Path
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field

from backend.baseline_models import Deviation, FeatureDecision, RobustFeature
from backend.features import Coverage
from backend.intelligence_models import DatasetSummary, Distribution, ReadinessCriteria, ReadinessReport
from backend.ml_data import BaselineAudit


class TrainingRequest(BaseModel, extra="forbid", allow_inf_nan=False):
    seed: int = Field(default=42, ge=0, le=2**32 - 1, strict=True)
    estimators: int = Field(default=100, ge=25, le=256, strict=True)
    max_samples: int = Field(default=256, ge=64, le=1024, strict=True)
    contamination: Literal["auto"] | Annotated[float, Field(ge=0.001, le=0.25, strict=True)] = "auto"


class TrainingUnavailable(Exception):
    """A candidate cannot be built from the available historical source."""


class WorkerRequest(BaseModel):
    database: Path
    interval: float
    criteria: ReadinessCriteria
    run_id: int
    configuration: TrainingRequest


class FeatureInput(BaseModel):
    feature: str
    unit: str
    transformation: Literal["identity", "log1p"]


class ModelProfile(BaseModel):
    context: str
    training_rows: int
    first_utc: AwareDatetime
    last_utc: AwareDatetime
    effective_max_samples: int
    score_threshold: float
    historical: list[RobustFeature]
    training_sessions: int


class PartitionResult(BaseModel):
    split: Literal["validation", "test"]
    rows: int
    jointly_scoreable: int
    incomplete_rows: int
    supported_seconds: float
    first_utc: AwareDatetime | None
    last_utc: AwareDatetime | None
    sufficient: bool
    forest_scores: Distribution | None = None
    statistical_scores: Distribution | None = None
    forest_crossings: int | None = None
    statistical_crossings: int | None = None
    forest_only: int | None = None
    statistical_only: int | None = None
    both: int | None = None
    neither: int | None = None
    inference_batch_ms: float | None = None
    inference_per_row_us: float | None = None
    statistical_profile: str
    strongest_utc: AwareDatetime | None = None
    strongest_workload: str | None = None
    strongest_score: float | None = None
    associated_deviations: list[Deviation] = Field(default_factory=list)
    feature_distributions: dict[str, Distribution] = Field(default_factory=dict)


class ValidationComparison(BaseModel):
    rows: int
    identity_scores: Distribution
    log1p_scores: Distribution
    spearman: float | None
    identity_crossings: int
    log1p_crossings: int


class ModelComparison(BaseModel):
    context: str
    validation: PartitionResult
    test: PartitionResult


class ModelCandidate(BaseModel):
    version: UUID
    algorithm: Literal["IsolationForest"] = "IsolationForest"
    schema_version: Literal["trion-isolation-v1"] = "trion-isolation-v1"
    source_schema: str
    baseline_version: UUID
    created_at_utc: AwareDatetime
    configuration: TrainingRequest
    libraries: dict[str, str]
    artifact_checksum: str
    features: list[FeatureInput]
    rolling_windows_seconds: list[int]
    missing_policy: Literal["complete_case"] = "complete_case"
    score_direction: Literal["higher_is_more_unusual"] = "higher_is_more_unusual"
    selection: list[FeatureDecision]
    profiles: list[ModelProfile]
    dataset: DatasetSummary
    readiness: ReadinessReport
    session_coverage: Coverage
    previous_holdout_cutoff_utc: AwareDatetime
    examined_through_utc: AwareDatetime
    evaluation_status: Literal["pending_fresh_data", "preliminary_fresh_evaluation", "ready_for_evaluation_review"]
    evaluation_ready: bool
    operational_active: Literal[False] = False
    comparisons: list[ModelComparison]
    validation_preprocessing: ValidationComparison | None
    baseline_audit: BaselineAudit
    limitations: list[str]
    blockers: list[str]


class InventoryItem(BaseModel):
    version: UUID
    created_at_utc: AwareDatetime
    evaluation_status: str


class ModelInventory(BaseModel):
    pipeline_ready: Literal[True] = True
    training_available: bool
    operational_active: Literal[False] = False
    candidates: list[InventoryItem]
    latest: ModelCandidate | None
    training_in_progress: bool


class ModelEvidence(BaseModel):
    version: UUID
    observation_utc: AwareDatetime | None
    workload: str | None
    owner_labelled: bool
    profile: str | None
    row_complete: bool
    operational_score: None = None
    comparisons: list[Deviation]
    explanation: str
