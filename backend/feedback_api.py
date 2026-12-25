"""Owner-authorized feedback API with no write tools registered for the assistant."""
from collections.abc import Callable
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from backend.feedback import FeedbackService
from backend.feedback_models import (
    CreateFeedback, DatasetReadiness, Evaluation, ExportFeedback, FeedbackCard, FeedbackFilters, FeedbackInput,
    FeedbackRecord, FollowUp, OutcomeCounts, Ranking,
)
from backend.memory_api import owner, protect_owner_key
from backend.memory_models import DeleteMemory, Scope


def service(request: Request, response: Response) -> FeedbackService:
    owner(request, response)
    return request.app.state.feedback


Authorized = Annotated[FeedbackService, Depends(service)]


def router(clock: Callable[[], datetime], local_write: Callable[[Request], None]) -> APIRouter:
    api = APIRouter(prefix="/api/v1/feedback", tags=["owner-feedback"])

    @api.get("/history")
    def history(feedback: Authorized, query: Annotated[FeedbackFilters, Query()]) -> list[FeedbackCard]:
        return feedback.history(query, clock())

    @api.get("/outcomes")
    def outcomes(feedback: Authorized, scope: Scope | None = None) -> list[OutcomeCounts]:
        return feedback.outcomes(clock(), scope=scope)

    @api.get("/readiness")
    def readiness(feedback: Authorized) -> DatasetReadiness:
        return feedback.readiness(clock())

    @api.get("/ranking")
    def ranking(report_id: UUID, feedback: Authorized) -> Ranking:
        now = clock()
        return feedback.rank(feedback.memory.captured(report_id, now), now)

    @api.get("/records/{identifier}")
    def detail(identifier: UUID, feedback: Authorized) -> FeedbackRecord:
        return feedback.detail(identifier, clock())

    @api.post("/records", status_code=201)
    def create(entry: CreateFeedback, feedback: Authorized, request: Request) -> FeedbackRecord:
        local_write(request)
        protect_owner_key(request, entry.notes)
        return feedback.create(entry, clock())

    @api.patch("/records/{identifier}")
    def correct(identifier: UUID, entry: FeedbackInput, feedback: Authorized, request: Request) -> FeedbackRecord:
        local_write(request)
        protect_owner_key(request, entry.notes)
        return feedback.correct(identifier, entry, clock())

    @api.post("/records/{identifier}/delete")
    def delete(identifier: UUID, confirmation: DeleteMemory, feedback: Authorized, request: Request) -> dict[str, bool]:
        local_write(request)
        feedback.delete(identifier, clock())
        return {"deleted": True}

    @api.post("/follow-up")
    def follow_up(entry: FollowUp, feedback: Authorized, request: Request) -> Evaluation:
        local_write(request)
        return feedback.follow_up(entry, clock())

    @api.post("/export")
    def export(entry: ExportFeedback, feedback: Authorized, request: Request, response: Response) -> dict:
        local_write(request)
        now = clock()
        # The supervised dataset does not need owner notes. Cases and observed metrics remain local.
        rows = [item.model_dump(exclude={"notes"}) for item in feedback.records(now, limit=entry.limit + 1, offset=entry.offset)]
        response.headers["Content-Disposition"] = 'attachment; filename="trion-feedback.json"'
        return {"dataset_version": "trion-feedback-v1", "schema_version": 3, "exported_utc": now, "offset": entry.offset,
                "next_offset": entry.offset + entry.limit if len(rows) > entry.limit else None, "rows": rows[:entry.limit]}

    return api
