"""Bounded request, evidence, and activity contracts for the assistant."""
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, SecretStr, StringConstraints
from typing import Annotated
from backend.memory_models import Detail
from backend.system_memory import HistoricalMatch
from backend.feedback_models import Evaluation, FeedbackCard, Rating

State = Literal["standby", "processing", "calling_tool", "analyzing", "completed", "error", "provider_unavailable", "cancelled"]
ToolName = Literal["get_current_status", "get_resource_history", "get_resource_intensive_processes",
                   "get_model_readiness", "generate_report", "get_recommendations", "retrieve_system_memory", "retrieve_feedback"]


class AssistantSettings(BaseModel, extra="forbid"):
    enabled: bool = False
    model: str = Field(default="gemini-3.5-flash-lite", pattern=r"^gemini-[a-z0-9][a-z0-9.-]{1,70}$")
    api_key: SecretStr | None = Field(default=None, exclude=True, repr=False)


class UserMessage(BaseModel, extra="forbid"):
    request_id: UUID
    message: Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=600)]
    allow_gemini: bool = Field(default=False, strict=True)


class ControlRequest(BaseModel, extra="forbid"):
    request_id: UUID


class Activity(BaseModel):
    state: State
    at_utc: AwareDatetime
    detail: str
    tool: ToolName | None = None
    outcome: Literal["running", "completed", "failed"] | None = None
    duration_ms: float | None = None


class AssistantEvidence(BaseModel):
    id: str
    label: str
    endpoint: str
    captured_utc: AwareDatetime | None = None
    available: bool = True


class Claim(BaseModel):
    text: str
    evidence_ids: list[str] = Field(default_factory=list)
    recommendation_id: str | None = None


class Reply(BaseModel):
    provider: Literal["local", "gemini"]
    summary: str
    # Typed, current readings for local Live phrasing. Keep the public assistant schema unchanged.
    live_readings: dict[str, str] = Field(default_factory=dict, exclude=True)
    observations: list[Claim] = Field(default_factory=list)
    contributors: list[Claim] = Field(default_factory=list)
    recommendations: list[Claim] = Field(default_factory=list)
    missing: list[Claim] = Field(default_factory=list)
    model_limits: list[Claim] = Field(default_factory=list)
    evidence: list[AssistantEvidence] = Field(default_factory=list)
    historical: list[HistoricalMatch] = Field(default_factory=list)
    save_report_id: UUID | None = None
    save_scope: str | None = None
    detail: Detail = "standard"
    feedback_history: list[FeedbackCard] = Field(default_factory=list)
    feedback_proposal: Rating | None = None
    feedback_evaluation: Evaluation | None = None
    feedback_evaluation_id: UUID | None = None
    recommendations_adapted: bool = False


class Turn(BaseModel):
    request_id: UUID
    user_message: str
    requested_utc: AwareDatetime
    events: list[Activity]
    reply: Reply | None = None
    error: str | None = None


class Conversation(BaseModel):
    session_id: UUID
    active_request: UUID | None = None
    turns: list[Turn] = Field(default_factory=list)


class ProviderStatus(BaseModel):
    gemini: Literal["disabled", "missing_credentials", "missing_dependencies", "configured", "unavailable"]
    model: str | None = None
    local_available: Literal[True] = True
    research_available: Literal[False] = False
    disclosure: str
