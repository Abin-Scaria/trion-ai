from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, model_validator


class ReadinessCriteria(BaseModel, extra="forbid", allow_inf_nan=False):
    min_preliminary_samples: int = Field(default=100, ge=1)
    min_valid_samples: int = Field(default=10_000, ge=1)
    min_observation_hours: float = Field(default=24, gt=0)
    min_monitored_hours: float = Field(default=12, gt=0)
    min_coverage_pct: float = Field(default=80, ge=0, le=100)
    max_unusable_pct: float = Field(default=5, ge=0, le=100)
    idle_cpu_max_pct: float = Field(default=10, ge=0, le=100)
    active_cpu_min_pct: float = Field(default=30, ge=0, le=100)
    min_workload_samples: int = Field(default=30, ge=1)

    @model_validator(mode="after")
    def validate_thresholds(self) -> "ReadinessCriteria":
        if self.min_preliminary_samples > self.min_valid_samples:
            raise ValueError("Preliminary sample threshold must be at most the baseline threshold.")
        if self.idle_cpu_max_pct >= self.active_cpu_min_pct:
            raise ValueError("The idle CPU threshold must be below the active threshold.")
        return self


class Distribution(BaseModel):
    count: int
    mean: float
    median: float
    minimum: float
    maximum: float
    sample_stddev: float | None
    mad: float
    iqr: float
    p05: float
    p25: float
    p75: float
    p95: float


class DatasetSummary(BaseModel):
    window_start_utc: AwareDatetime
    window_end_utc: AwareDatetime
    recorded_samples: int
    row_limit: int
    truncated: bool
    earliest_utc: AwareDatetime | None
    latest_utc: AwareDatetime | None
    observation_seconds: float
    estimated_monitored_seconds: float
    expected_samples: int
    observed_samples: int
    coverage_pct: float | None


class FeatureQuality(BaseModel):
    key: str
    label: str
    unit: Literal["percent", "bytes", "bytes_per_second"]
    valid: int
    missing: int
    invalid: int
    excluded: int
    stats: Distribution | None


class SamplingGap(BaseModel):
    start_utc: AwareDatetime
    end_utc: AwareDatetime
    elapsed_seconds: float


class QualityReport(BaseModel):
    valid_samples: int
    incomplete_samples: int
    invalid_samples: int
    duplicate_timestamps: int
    invalid_timestamps: int
    valid_data_pct: float | None
    chronological: bool | None
    acquisition_order_reversals: int
    partial_process_samples: int
    quality_flags: dict[str, int]
    configured_interval_seconds: float
    gap_threshold_seconds: float
    intervals: Distribution | None
    gap_count: int
    largest_gaps: list[SamplingGap]
    features: list[FeatureQuality]


class ReadinessCheck(BaseModel):
    label: str
    met: bool
    detail: str


class ReadinessReport(BaseModel):
    state: Literal["insufficient_data", "collecting_data", "preliminary_analysis", "ready_for_baseline"]
    criteria: ReadinessCriteria
    checks: list[ReadinessCheck]
    inferred_idle_samples: int
    inferred_active_samples: int


class IntelligenceReport(BaseModel):
    dataset: DatasetSummary
    quality: QualityReport
    readiness: ReadinessReport
