"""Owner input limits and the historical evidence contract."""
import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, field_validator, model_validator

from backend.diagnostic_models import Evidence, Finding, Observation, Recommendation, Scope

Kind = Literal["diagnostic", "incident"]
Status = Literal["open", "under_review", "resolved", "unresolved"]
OutcomeStatus = Literal["pending", "improved", "unchanged", "worsened", "unknown"]
Detail = Literal["standard", "concise", "detailed"]
ShortText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=100)]
NoteText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, max_length=1000)]
SECRET = re.compile(
    r"-----BEGIN .*PRIVATE KEY-----|\b(?:sk-[A-Za-z0-9_-]{12,}|AIza[A-Za-z0-9_-]{20,}|"
    r"gh[pousr]_[A-Za-z0-9_]{12,}|eyJ[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]+)|"
    r"\b(?:password|passwd|api[ _-]?key|authorization|access[ _-]?token|client[ _-]?secret)\s*[:=]\s*\S+|"
    r"(?<!\w)[A-Za-z]:\\(?:[^\s\\]+\\)+|\\\\[^\s\\]+\\", re.I,
)


class OwnerInput(BaseModel, extra="forbid"):
    @field_validator("title", "notes", check_fields=False)
    @classmethod
    def safe_text(cls, value: str | None) -> str | None:
        if value and (SECRET.search(value) or any(ord(ch) < 32 and ch not in "\t\n" for ch in value)):
            raise ValueError("Use short diagnostic text without credentials or private paths.")
        return value


class SaveMemory(OwnerInput):
    report_id: UUID
    kind: Kind
    title: ShortText
    notes: NoteText = ""


class EditMemory(OwnerInput):
    title: ShortText
    notes: NoteText = ""
    status: Status | None = None


class SaveOutcome(OwnerInput):
    recommendation_id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9_-]{1,70}$")]
    attempted: bool = Field(strict=True)
    status: OutcomeStatus
    notes: NoteText = ""
    after_report_id: UUID | None = None

    @model_validator(mode="after")
    def require_attempt(self):
        if not self.attempted and (self.status != "pending" or self.after_report_id):
            raise ValueError("An outcome or comparison requires an owner-confirmed attempt.")
        return self


class MemorySettings(BaseModel, extra="forbid"):
    retention_days: int = Field(default=90, strict=True, ge=1, le=365)
    response_detail: Detail = "standard"

class ChangeMemorySettings(BaseModel, extra="forbid"):
    settings: MemorySettings
    confirm_expiration: bool = Field(default=False, strict=True)


class ClearMemory(BaseModel, extra="forbid"):
    confirmation: Literal["CLEAR SYSTEM MEMORY"]


class DeleteMemory(BaseModel, extra="forbid"):
    confirmation: Literal["DELETE"]


class ExportMemory(BaseModel, extra="forbid"):
    ids: list[UUID] = Field(min_length=1, max_length=10)


class MemoryFilters(BaseModel, extra="forbid"):
    q: str = Field(default="", max_length=100)
    category: Scope | None = None
    kind: Kind | None = None
    status: Status | None = None
    report_id: UUID | None = None
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None
    limit: int = Field(default=15, ge=1, le=30)
    offset: int = Field(default=0, ge=0, le=500)

    @model_validator(mode="after")
    def ordered_dates(self):
        if self.start and self.end and self.start >= self.end:
            raise ValueError("Start must be before end.")
        return self


class Inference(BaseModel):
    finding_id: str
    explanation: str
    strength: str
    evidence_ids: list[str]
    alternatives: list[str]
    missing_information: list[str]
    contradictions: list[str]


class SavedReadiness(BaseModel):
    key: str
    candidate_version: UUID | None
    formally_ready: bool
    operational_active: Literal[False]


class Snapshot(BaseModel):
    source_report_id: UUID
    captured_utc: AwareDatetime
    scope: Scope
    assessment: Literal["conditions_observed", "insufficient_evidence", "no_supported_pressure"]
    observed: list[Observation]
    findings: list[Finding]
    inferred: list[Inference]
    evidence: list[Evidence]
    recommendations: list[Recommendation]
    limitations: list[str]
    readiness: list[SavedReadiness]


class EvidenceAvailability(BaseModel):
    evidence_id: str
    state: Literal["present", "partial", "expired_or_missing", "live_source", "unavailable"]


class Outcome(BaseModel):
    recommendation_id: str
    attempted: bool
    status: OutcomeStatus
    notes: str
    recorded_utc: AwareDatetime
    updated_utc: AwareDatetime
    after: Snapshot | None = None
    after_availability: list[EvidenceAvailability] = Field(default_factory=list)
    provenance: Literal["owner_reported"] = "owner_reported"


class MemoryCard(BaseModel):
    id: UUID
    kind: Kind
    category: Scope
    title: str
    status: Status | None
    created_utc: AwareDatetime
    updated_utc: AwareDatetime
    expires_utc: AwareDatetime
    captured_utc: AwareDatetime
    relevance: list[str] = Field(default_factory=list)
    has_improved_outcome: bool = False


class MemoryRecord(MemoryCard):
    notes: str
    snapshot: Snapshot
    evidence_availability: list[EvidenceAvailability]
    outcomes: list[Outcome]


class MemorySummary(BaseModel):
    total: int
    diagnostics: int
    incidents: int
    open_incidents: int
    resolved_incidents: int
    payload_bytes: int
    record_limit: int
    settings: MemorySettings
    search_mode: Literal["fts5", "keyword"]
