"""Public schemas for the local diagnostic API and future agent tools."""
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field

from backend.intelligence_integration import EvidenceReference, ModelReadiness

Category = Literal["cpu", "memory", "storage", "network", "processes", "telemetry", "collector"]
Scope = Literal["general", Category]
Metric = Literal["cpu", "memory", "memory_used", "storage_free", "storage_used", "network_rx", "network_tx"]
Unit = Literal["percent", "bytes", "bytes_per_second", "seconds", "milliseconds", "percent_one_core"]
Freshness = Literal["current", "stale", "unavailable"]
Quality = Literal["valid", "partial", "insufficient", "unavailable"]

CATEGORIES: dict[Scope, str] = {
    "general": "General resource assessment",
    "cpu": "CPU pressure and recent spikes",
    "memory": "Memory pressure and growth",
    "storage": "Available storage and growth",
    "network": "Host network activity",
    "processes": "Resource-intensive processes",
    "telemetry": "Telemetry freshness and quality",
    "collector": "Collector health and timing",
}


class DiagnosticSettings(BaseModel, extra="forbid", allow_inf_nan=False):
    cpu_high_pct: float = Field(default=85, gt=0, le=100)
    cpu_sustained_seconds: int = Field(default=120, ge=30, le=600)
    cpu_pressure_fraction: float = Field(default=.8, ge=.5, le=1)
    memory_high_pct: float = Field(default=90, gt=0, le=100)
    memory_growth_bytes: int = Field(default=512 * 2**20, gt=0)
    memory_trend_seconds: int = Field(default=900, ge=300, le=1800)
    storage_free_pct: float = Field(default=10, gt=0, le=100)
    storage_growth_bytes: int = Field(default=512 * 2**20, gt=0)
    storage_trend_seconds: int = Field(default=3600, ge=900, le=3600)
    network_recent_seconds: int = Field(default=120, ge=30, le=300)
    network_baseline_seconds: int = Field(default=600, ge=300, le=1800)
    network_min_bytes_per_second: float = Field(default=1024**2, gt=0, le=1e15)
    network_p95_factor: float = Field(default=3, gt=1, le=20)
    process_cpu_pct_one_core: float = Field(default=50, gt=0)
    process_memory_fraction: float = Field(default=.1, gt=0, le=1)
    minimum_coverage: float = Field(default=.8, ge=.5, le=1)


class ReportRequest(BaseModel, extra="forbid", frozen=True):
    scope: Scope = "general"


class HistoryRequest(BaseModel, extra="forbid", frozen=True, strict=True):
    metric: Metric
    seconds: int = Field(default=120, ge=30, le=3600)
    limit: int = Field(default=120, ge=1, le=240)


class ProcessesRequest(BaseModel, extra="forbid", frozen=True, strict=True):
    limit: int = Field(default=5, ge=1, le=10)


class Observation(BaseModel):
    metric: str
    value: float | None
    unit: Unit
    observed_utc: AwareDatetime | None
    freshness: Freshness
    quality: Quality
    flags: list[str] = Field(default_factory=list)


class Point(BaseModel):
    observed_utc: AwareDatetime
    value: float | None


class Evidence(BaseModel):
    id: str
    label: str
    endpoint: str
    start_utc: AwareDatetime | None = None
    end_utc: AwareDatetime | None = None
    available: bool = True


class HistoryContext(BaseModel):
    start_utc: AwareDatetime
    end_utc: AwareDatetime
    valid_samples: int
    expected_samples: int
    median: float | None = None
    maximum: float | None = None
    detail: str


class HistoryEvidence(BaseModel):
    metric: Metric
    unit: Unit
    source: Evidence
    freshness: Freshness
    truncated: bool
    points: list[Point]


class ProcessReading(BaseModel):
    pid: int
    executable: str | None
    cpu_pct_one_core: float | None
    rss_bytes: int | None


class ProcessEvidence(BaseModel):
    observation_utc: AwareDatetime | None
    freshness: Freshness
    quality: Quality
    flags: list[str] = Field(default_factory=list)
    processes: list[ProcessReading] = Field(default_factory=list)
    limitation: str = "Latest CPU-ranked snapshot only. RAM candidates are limited to these rows; per-process network rates and historical snapshots are unavailable."


class Threshold(BaseModel):
    operator: Literal["at_least", "at_most", "greater_than"]
    value: float
    unit: Unit
    description: str


class Finding(BaseModel):
    id: str
    category: Category
    status: Literal["observed", "insufficient_evidence"]
    title: str
    observation: Observation
    threshold: Threshold | None = None
    history: HistoryContext | None = None
    evidence_ids: list[str]
    limitations: list[str]


class Contributor(BaseModel):
    finding_id: str
    explanation: str
    evidence_ids: list[str]
    strength: Literal["limited", "supported", "insufficient_evidence"]
    contradictions: list[str] = Field(default_factory=list)
    alternatives: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    processes: list[ProcessReading] = Field(default_factory=list)


class Recommendation(BaseModel):
    finding_id: str
    action: str
    reason: str
    expected_benefit: str
    limitation: str
    manual_action_required: Literal[True] = True


class DiagnosticReport(BaseModel):
    id: UUID
    created_utc: AwareDatetime
    scope: Scope
    assessment: Literal["conditions_observed", "insufficient_evidence", "no_supported_pressure"]
    observations: list[Observation]
    available_ram_bytes: int | None = Field(default=None, exclude=True)
    findings: list[Finding]
    evidence: list[Evidence]
    contributors: list[Contributor]
    recommendations: list[Recommendation]
    processes: ProcessEvidence
    model_readiness: ModelReadiness
    research_sources: dict[str, EvidenceReference]
    missing_evidence: list[str]
    limitations: list[str]


class RecommendationReport(BaseModel):
    report_id: UUID
    created_utc: AwareDatetime
    assessment: Literal["conditions_observed", "insufficient_evidence", "no_supported_pressure"]
    recommendations: list[Recommendation]
