"""Project trusted diagnostics into bounded, immutable historical records."""
import re
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from backend.diagnostic_models import DiagnosticReport, Observation, ReportRequest, Scope
from backend.diagnostics import DiagnosticTools
from backend.memory_models import (
    Inference, MemoryFilters, MemoryRecord, SaveMemory, SaveOutcome, SavedReadiness, Snapshot,
)
from backend.memory_store import MemoryProblem, MemoryStore

MAX_SNAPSHOT_BYTES = 24_576


class HistoricalComparison(BaseModel):
    metric: str
    historical: Observation
    current: Observation
    delta: float


class HistoricalMatch(BaseModel):
    id: UUID
    title: str
    category: Scope
    status: str | None
    captured_utc: datetime
    relevance: list[str]
    owner_outcomes: list[str]
    comparisons: list[HistoricalComparison]


def snapshot(report: DiagnosticReport) -> Snapshot:
    saved = Snapshot(
        source_report_id=report.id, captured_utc=report.created_utc, scope=report.scope, assessment=report.assessment,
        observed=report.observations[:12], findings=report.findings[:18], evidence=report.evidence[:40],
        inferred=[Inference.model_validate(item.model_dump(exclude={"processes"})) for item in report.contributors[:10]],
        recommendations=report.recommendations[:10], limitations=report.limitations[:10],
        readiness=[SavedReadiness.model_validate(item.model_dump()) for item in report.model_readiness.models[:8]],
    )
    if len(saved.model_dump_json().encode("utf-8")) > MAX_SNAPSHOT_BYTES:
        raise MemoryProblem(422, "snapshot_limit", "This report is too large. Open a resource-specific report to save it.")
    return saved


class MemoryService:
    def __init__(self, store: MemoryStore, diagnostics: DiagnosticTools) -> None:
        self.store, self.diagnostics = store, diagnostics

    def captured(self, identifier: UUID, now: datetime) -> Snapshot:
        report = self.diagnostics.captured_report(identifier, now)
        if report is None:
            raise MemoryProblem(409, "report_unavailable", "Open or refresh the diagnostic report before saving it.")
        return snapshot(report)

    def save(self, entry: SaveMemory, now: datetime) -> MemoryRecord:
        return self.store.create(entry, self.captured(entry.report_id, now), now)

    def outcome(self, identifier: UUID, entry: SaveOutcome, now: datetime) -> MemoryRecord:
        after = self.captured(entry.after_report_id, now) if entry.after_report_id else None
        return self.store.outcome(identifier, entry, after, now)

    def retrieve(self, *, category: Scope | None, now: datetime, unresolved: bool = False,
                 helped: bool = False, compare: bool = False) -> tuple[DiagnosticReport | None, list[HistoricalMatch]]:
        current = self.diagnostics.generate_report(ReportRequest(scope=category or "general")) if compare else None
        filters = MemoryFilters(category=category, kind="incident" if unresolved or helped else None, limit=3)
        cards = self.store.search(filters, now, unresolved=unresolved, helped=helped)
        matches = []
        for card in cards:
            try:
                record = self.store.detail(card.id, now)
            except MemoryProblem as error:
                if error.status != 404:
                    raise
                continue
            by_metric = {(item.metric, item.unit): item for item in record.snapshot.observed}
            comparisons = []
            for item in current.observations if current else []:
                historical = by_metric.get((item.metric, item.unit))
                if (historical and historical.value is not None and item.value is not None
                        and item.freshness == historical.freshness == "current"
                        and item.quality == historical.quality == "valid"):
                    comparisons.append(HistoricalComparison(metric=item.metric, historical=historical,
                                                            current=item, delta=item.value - historical.value))
            actions = {item.finding_id: item.action for item in record.snapshot.recommendations}
            matches.append(HistoricalMatch(
                id=record.id, title=record.title, category=record.category, status=record.status,
                captured_utc=record.captured_utc, relevance=card.relevance, comparisons=comparisons[:5],
                owner_outcomes=[f"{actions[item.recommendation_id]} — owner reported {item.status}."
                                for item in record.outcomes if item.attempted and item.status != "pending"][:4],
            ))
        return current, matches


def memory_intent(message: str, previous: Scope | None) -> tuple[Literal["save", "search"], dict] | None:
    text = message.casefold()
    if re.search(r"\b(remember|save)\b.{0,45}\b(report|diagnos\w*|incident)\b", text):
        return "save", {}
    if not re.search(r"\b(before|previous\w*|past|unresolved|historical incident|last\b.{0,24}\b(?:incident|issue|problem))\b|"
                     r"\bcompare\b.{0,65}\bincident\b", text):
        return None
    category = previous if re.search(r"\b(this|the same)\b", text) else None
    for words, candidate in (("cpu|processor", "cpu"), ("ram|memory", "memory"), ("storage|disk", "storage"),
                             ("network|wifi|wi-fi", "network"), ("collector|sampling", "collector")):
        if re.search(r"\b(" + words + r")\b", text):
            category = candidate
            break
    return "search", {
        "category": category if category != "general" else None,
        "unresolved": "unresolved" in text,
        "helped": bool(re.search(r"\b(helped|worked|solutions?)\b", text)),
        "compare": bool(re.search(r"\b(compare|experienced|same|before)\b", text)),
    }
