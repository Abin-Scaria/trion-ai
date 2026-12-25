"""Owner feedback labels and bounded comparison records."""
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, model_validator

from backend.diagnostic_models import Scope
from backend.memory_models import OwnerInput, NoteText

Rating = Literal["helpful", "partially_helpful", "not_helpful", "problem_resolved", "problem_persists",
                 "not_attempted", "outcome_uncertain", "incorrect_explanation"]
Target = Literal["response", "recommendation"]
ReportedOutcome = Literal["pending", "resolved", "persists", "uncertain"]
RecommendationKey = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_-]{1,70}$")]
RATINGS = ("helpful", "partially_helpful", "not_helpful", "problem_resolved", "problem_persists",
           "not_attempted", "outcome_uncertain", "incorrect_explanation")


class FeedbackInput(OwnerInput):
    rating: Rating
    attempted: bool | None = Field(default=None, strict=True)
    outcome: ReportedOutcome = "pending"
    notes: NoteText = ""
    after_report_id: UUID | None = None


class CreateFeedback(FeedbackInput):
    report_id: UUID
    target: Target
    memory_id: UUID | None = None
    recommendation_id: RecommendationKey | None = None

    @model_validator(mode="after")
    def target_shape(self):
        if self.target == "recommendation" and (not self.memory_id or not self.recommendation_id):
            raise ValueError("Save the report and select one of its recommendations.")
        if self.target == "response" and self.recommendation_id:
            raise ValueError("Response feedback does not identify a recommendation.")
        return self


class FollowUp(BaseModel, extra="forbid"):
    memory_id: UUID
    recommendation_id: RecommendationKey


class FeedbackFilters(BaseModel, extra="forbid"):
    scope: Scope | None = None
    target: Target | None = None
    memory_id: UUID | None = None
    report_id: UUID | None = None
    limit: int = Field(default=20, ge=1, le=50)
    offset: int = Field(default=0, ge=0, le=1500)


class ExportFeedback(BaseModel, extra="forbid"):
    offset: int = Field(default=0, strict=True, ge=0, le=1500)
    limit: int = Field(default=50, strict=True, ge=1, le=50)


class WindowEvidence(BaseModel):
    from_utc: AwareDatetime
    to_utc: AwareDatetime
    samples: int
    expected: int | None = None
    workload: str | None = None
    continuous: bool


class ResourceChange(BaseModel):
    metric: str
    unit: str
    before: float | None
    after: float | None
    delta: float | None
    comparable: bool
    material_change: float | None = None
    direction: Literal["lower", "higher", "within_variation", "unavailable"]
    note: str | None = None


class Evaluation(BaseModel):
    before_report_id: UUID
    after_report_id: UUID
    before_window: WindowEvidence | None = None
    after_window: WindowEvidence | None = None
    changes: list[ResourceChange] = Field(default_factory=list)
    state: Literal["insufficient_evidence", "no_clear_change", "observed_improvement", "observed_deterioration"]
    limitations: list[str]


class FeedbackCard(BaseModel):
    id: UUID
    report_id: UUID
    memory_id: UUID | None
    recommendation_id: str | None
    recommendation_action: str | None = None
    scope: Scope
    target: Target
    rating: Rating
    attempted: bool | None
    outcome: ReportedOutcome
    evidence_utc: AwareDatetime
    created_utc: AwareDatetime
    updated_utc: AwareDatetime
    evaluation_state: str | None = None


class FeedbackRecord(FeedbackCard):
    notes: str
    evaluation: Evaluation | None = None
    label_provenance: Literal["owner_reported"] = "owner_reported"


class OutcomeCounts(BaseModel):
    scope: Scope
    recommendation_id: str
    attempted: int = 0
    helpful: int = 0
    partially_helpful: int = 0
    unhelpful: int = 0
    uncertain: int = 0
    not_attempted: int = 0
    owner_resolved: int = 0
    owner_persists: int = 0
    measured_improvements: int = 0
    comparable: int = 0
    last_feedback_utc: AwareDatetime


class DatasetReadiness(BaseModel):
    version: str = "trion-feedback-v1"
    rows: int
    response_rows: int
    attempted_rows: int
    missing_usefulness_labels: int
    labelled_attempts: int
    comparable_labelled_reports: int
    chronological_holdout_reports: int
    state: Literal["insufficient_feedback", "review_candidate"]
    limitations: list[str]


class Ranking(BaseModel):
    report_id: UUID
    recommendation_ids: list[str]
    adjusted: bool
    eligible_history_counts: dict[str, int]
    reason: str
