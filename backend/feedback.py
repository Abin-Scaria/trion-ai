"""Local owner feedback, evidence assessments, and narrowly scoped adaptive ordering."""
from collections import defaultdict
from datetime import datetime, timedelta
import re
from math import ceil
from uuid import UUID, uuid4

from backend.diagnostic_models import ReportRequest
from backend.feedback_evaluation import assess
from backend.feedback_models import (
    CreateFeedback, DatasetReadiness, Evaluation, FeedbackCard, FeedbackFilters, FeedbackInput,
    FeedbackRecord, FollowUp, OutcomeCounts, Ranking,
)
from backend.memory_models import Snapshot
from backend.memory_store import MemoryProblem, missing
from backend.storage import utc_key
from backend.system_memory import MemoryService, snapshot

LIMIT = 1500
UTILITY = {"helpful": 1.0, "partially_helpful": .65, "not_helpful": 0.0,
           "problem_resolved": .75, "problem_persists": .25}
CARD = """f.id, f.report_id, f.memory_id, nullif(f.recommendation_key,'') AS recommendation_id,
    f.scope, f.target, f.rating, f.attempted, f.outcome, f.evidence_utc, f.created_utc, f.updated_utc, f.evaluation_state"""
ACTIVE = """f.expires_utc > ? AND (f.memory_id IS NULL OR EXISTS (
    SELECT 1 FROM memory_records m WHERE m.id = f.memory_id AND m.expires_utc > ?))"""


def invalid(code: str, message: str) -> MemoryProblem:
    return MemoryProblem(422, code, message)


def feedback_intent(text: str) -> tuple[str, str | None] | None:
    value = text.casefold()
    if re.search(r"\b(this|that)\s+(recommendation|solution|advice)\b.*\b(did not work|didn't work|failed|not helpful)\b", value):
        return "propose", "not_helpful"
    if re.search(r"\b(this|that)\s+(recommendation|solution|advice)\b.*\b(helped|worked|was helpful)\b", value):
        return "propose", "helpful"
    if re.search(r"\b(before and after|before versus after|before vs\.? after)\b", value):
        return "compare", None
    if re.search(r"\b(feedback history|most useful|previously helped|work last time|worked last time)\b", value):
        return ("history" if "feedback history" in value else "helpful"), None
    return None


def validate(entry: FeedbackInput, target: str) -> None:
    if target == "response":
        if (entry.rating not in ("helpful", "partially_helpful", "not_helpful", "incorrect_explanation")
                or entry.attempted is not None or entry.outcome != "pending" or entry.after_report_id):
            raise invalid("response_feedback_shape", "Response quality feedback cannot record an action or outcome.")
        return
    if entry.attempted is None or (not entry.attempted and (entry.outcome != "pending" or entry.after_report_id)):
        raise invalid("attempt_required", "Specify whether the recommendation was attempted. A follow-up requires an attempt.")
    if entry.rating == "incorrect_explanation":
        raise invalid("response_rating_required", "Use response feedback to flag an incorrect explanation.")
    required = {"problem_resolved": "resolved", "problem_persists": "persists", "outcome_uncertain": "uncertain"}
    if ((entry.rating == "not_attempted" and entry.attempted)
            or (entry.rating in required and (not entry.attempted or entry.outcome != required[entry.rating]))):
        raise invalid("rating_conflict", "The selected rating must agree with the attempt and owner-reported outcome.")


class FeedbackService:
    def __init__(self, memory: MemoryService, cpu_limit: float) -> None:
        self.memory = memory
        self.store = memory.store
        self.repository = self.store.repository
        self.cpu_limit = cpu_limit

    @staticmethod
    def _recommendation(snapshot: Snapshot, key: str) -> None:
        if key not in {item.finding_id for item in snapshot.recommendations}:
            raise invalid("unknown_recommendation", "Select a recommendation from the source diagnostic report.")

    def _assess(self, before: Snapshot, after: Snapshot, key: str) -> Evaluation:
        self._recommendation(before, key)
        if before.scope != after.scope or after.captured_utc <= before.captured_utc:
            raise invalid("invalid_follow_up", "Use a later diagnostic report with the same scope.")
        return assess(self.repository, before, after, key, self.cpu_limit)

    def follow_up(self, entry: FollowUp, now: datetime) -> Evaluation:
        before = self.store.detail(entry.memory_id, now).snapshot
        self._recommendation(before, entry.recommendation_id)
        report = self.memory.diagnostics.generate_report(ReportRequest(scope=before.scope))
        return self._assess(before, snapshot(report), entry.recommendation_id)

    def create(self, entry: CreateFeedback, now: datetime) -> FeedbackRecord:
        validate(entry, entry.target)
        memory = self.store.detail(entry.memory_id, now) if entry.memory_id else None
        before = memory.snapshot if memory else self.memory.captured(entry.report_id, now)
        if before.source_report_id != entry.report_id:
            raise invalid("report_mismatch", "The selected report does not belong to this saved record.")
        if entry.recommendation_id:
            self._recommendation(before, entry.recommendation_id)
        evaluation = self._assess(before, self.memory.captured(entry.after_report_id, now), entry.recommendation_id) if (
            entry.after_report_id and entry.recommendation_id) else None
        identifier, stamp = uuid4(), utc_key(now)
        finding = next((item for item in before.findings if item.id == entry.recommendation_id), None)
        evidence_utc = utc_key((finding.observation.observed_utc if finding else None) or before.captured_utc)
        with self.store.transaction() as db:
            self.store.purge(db, stamp)
            if entry.memory_id:
                self.store.active(db, entry.memory_id, now)
            if db.execute("SELECT 1 FROM recommendation_feedback WHERE report_id=? AND target=? AND recommendation_key=?",
                          (str(entry.report_id), entry.target, entry.recommendation_id or "")).fetchone():
                raise MemoryProblem(409, "duplicate_feedback", "Feedback already exists for this report and target. Edit it in Feedback history.")
            if entry.target == "recommendation" and db.execute(
                """SELECT 1 FROM recommendation_feedback WHERE target='recommendation'
                   AND scope=? AND recommendation_key=? AND evidence_utc=?""",
                (before.scope, entry.recommendation_id, evidence_utc),
            ).fetchone():
                raise MemoryProblem(409, "duplicate_observation", "This observation already has feedback for the recommendation.")
            if db.execute("SELECT count(*) FROM recommendation_feedback").fetchone()[0] >= LIMIT:
                raise MemoryProblem(409, "feedback_limit", "Delete or expire a feedback record before saving another.")
            expires = utc_key(now + timedelta(days=self.store.settings(db).retention_days))
            db.execute("""INSERT INTO recommendation_feedback (id, report_id, memory_id, recommendation_key, scope, target,
                rating, attempted, outcome, notes, evaluation, evaluation_state, evidence_utc, created_utc, updated_utc, expires_utc)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (str(identifier), str(entry.report_id), str(entry.memory_id) if entry.memory_id else None,
                        entry.recommendation_id or "", before.scope, entry.target,
                        *self._fields(entry, evaluation), evidence_utc, stamp, stamp, expires))
            return self._detail(db, identifier, now)

    @staticmethod
    def _fields(entry: FeedbackInput, evaluation: Evaluation | None) -> tuple:
        return (entry.rating, entry.attempted, entry.outcome, entry.notes,
                evaluation.model_dump_json() if evaluation else None, evaluation.state if evaluation else None)

    @staticmethod
    def _record(row) -> FeedbackRecord:
        fields = dict(row)
        raw = fields.pop("evaluation")
        return FeedbackRecord(**fields, evaluation=Evaluation.model_validate_json(raw) if raw else None)

    def _detail(self, db, identifier: UUID, now: datetime) -> FeedbackRecord:
        stamp = utc_key(now)
        row = db.execute(f"SELECT {CARD}, f.notes, f.evaluation FROM recommendation_feedback f WHERE {ACTIVE} AND f.id=?",
                         (stamp, stamp, str(identifier))).fetchone()
        if row is None:
            raise missing()
        return self._record(row)

    def detail(self, identifier: UUID, now: datetime) -> FeedbackRecord:
        with self.repository.connect() as db:
            return self._detail(db, identifier, now)

    def correct(self, identifier: UUID, entry: FeedbackInput, now: datetime) -> FeedbackRecord:
        current = self.detail(identifier, now)
        validate(entry, current.target)
        evaluation = None
        if entry.after_report_id and current.memory_id and current.recommendation_id:
            before = self.store.detail(current.memory_id, now).snapshot
            evaluation = self._assess(before, self.memory.captured(entry.after_report_id, now), current.recommendation_id)
        stamp = utc_key(now)
        with self.store.transaction() as db:
            current = self._detail(db, identifier, now)
            if evaluation is None and entry.attempted:
                evaluation = current.evaluation
            db.execute("""UPDATE recommendation_feedback SET rating=?, attempted=?, outcome=?, notes=?, evaluation=?,
                       evaluation_state=?, updated_utc=? WHERE id=?""",
                       (*self._fields(entry, evaluation), stamp, str(identifier)))
            return self._detail(db, identifier, now)

    def delete(self, identifier: UUID, now: datetime) -> None:
        with self.store.transaction() as db:
            self._detail(db, identifier, now)
            db.execute("DELETE FROM recommendation_feedback WHERE id = ?", (str(identifier),))

    def history(self, query: FeedbackFilters, now: datetime) -> list[FeedbackCard]:
        args = [utc_key(now), utc_key(now)]
        where = [ACTIVE]
        for key, value in (("scope", query.scope), ("target", query.target), ("memory_id", query.memory_id),
                           ("report_id", query.report_id)):
            if value is not None:
                where.append(f"f.{key}=?")
                args.append(str(value))
        with self.repository.connect() as db:
            rows = db.execute(f"""SELECT {CARD} FROM recommendation_feedback f WHERE {' AND '.join(where)}
                ORDER BY f.created_utc DESC, f.id LIMIT ? OFFSET ?""", (*args, query.limit, query.offset))
            return [FeedbackCard.model_validate(dict(row)) for row in rows]

    def records(self, now: datetime, *, scope: str | None = None, limit: int = LIMIT, offset: int = 0) -> list[FeedbackRecord]:
        stamp = utc_key(now)
        with self.repository.connect() as db:
            rows = db.execute(f"""SELECT {CARD}, f.notes, f.evaluation FROM recommendation_feedback f WHERE {ACTIVE}
                AND (? IS NULL OR f.scope=?) ORDER BY f.created_utc, f.id LIMIT ? OFFSET ?""",
                              (stamp, stamp, scope, scope, limit, offset))
            return [self._record(row) for row in rows]

    def _cards(self, now: datetime, scope: str | None = None) -> list[FeedbackCard]:
        stamp = utc_key(now)
        with self.repository.connect() as db:
            rows = db.execute(f"""SELECT {CARD} FROM recommendation_feedback f WHERE {ACTIVE}
                AND (? IS NULL OR f.scope=?) ORDER BY f.created_utc, f.id LIMIT ?""", (stamp, stamp, scope, scope, LIMIT))
            return [FeedbackCard.model_validate(dict(row)) for row in rows]

    def assistant_records(self, now: datetime, scope: str | None, mode: str) -> tuple[list[FeedbackCard], FeedbackRecord | None]:
        cards = list(reversed(self._cards(now, scope)))
        if mode == "helpful":
            cards = [item for item in cards if item.attempted and (item.rating in (
                "helpful", "partially_helpful", "problem_resolved") or item.outcome == "resolved")]
        if mode == "compare":
            cards = [item for item in cards if item.evaluation_state is not None]
        selected = []
        for card in cards[:1] if mode == "compare" else cards[:3]:
            if card.memory_id and card.recommendation_id:
                try:
                    source = self.store.detail(card.memory_id, now)
                except MemoryProblem as issue:
                    if issue.status == 404:
                        continue
                    raise
                action = next((item.action for item in source.snapshot.recommendations
                               if item.finding_id == card.recommendation_id), None)
                card.recommendation_action = action
            selected.append(card)
        if mode == "compare" and selected:
            try:
                return selected, self.detail(selected[0].id, now)
            except MemoryProblem as issue:
                if issue.status != 404:
                    raise
                return [], None
        return selected, None

    def visible(self, identifiers: list[UUID], now: datetime) -> set[UUID]:
        if not identifiers:
            return set()
        stamp = utc_key(now)
        marks = ",".join("?" for _ in identifiers)
        with self.repository.connect() as db:
            return {UUID(row["id"]) for row in db.execute(
                f"SELECT f.id FROM recommendation_feedback f WHERE {ACTIVE} AND f.id IN ({marks})",
                (stamp, stamp, *map(str, identifiers)))}

    def outcomes(self, now: datetime, *, scope: str | None = None) -> list[OutcomeCounts]:
        counts: dict[tuple[str, str], OutcomeCounts] = {}
        for item in self._cards(now, scope):
            if not item.recommendation_id:
                continue
            key = (item.scope, item.recommendation_id)
            row = counts.setdefault(key, OutcomeCounts(scope=item.scope, recommendation_id=item.recommendation_id,
                                                       last_feedback_utc=item.updated_utc))
            row.last_feedback_utc = max(row.last_feedback_utc, item.updated_utc)
            if not item.attempted:
                row.not_attempted += 1
                continue
            row.attempted += 1
            row.helpful += item.rating == "helpful"
            row.partially_helpful += item.rating == "partially_helpful"
            row.unhelpful += item.rating == "not_helpful"
            row.uncertain += item.rating == "outcome_uncertain" or item.outcome == "uncertain"
            row.owner_resolved += item.outcome == "resolved"
            row.owner_persists += item.outcome == "persists"
            row.comparable += item.evaluation_state in ("observed_improvement", "observed_deterioration", "no_clear_change")
            row.measured_improvements += item.evaluation_state == "observed_improvement"
        return sorted(counts.values(), key=lambda item: item.last_feedback_utc, reverse=True)

    def readiness(self, now: datetime) -> DatasetReadiness:
        rows = self._cards(now)
        attempted = [item for item in rows if item.attempted]
        labels = [item for item in attempted if item.rating in ("helpful", "partially_helpful", "not_helpful")]
        comparable = {item.report_id: item.created_utc for item in labels if item.evaluation_state in
                      ("observed_improvement", "observed_deterioration", "no_clear_change")}
        ordered = sorted(comparable.values())
        cutoff = ordered[ceil(.8 * len(ordered)) - 1] if ordered else None
        held_out = sum(when > cutoff for when in ordered) if cutoff else 0
        return DatasetReadiness(rows=len(rows), response_rows=sum(item.target == "response" for item in rows),
                                attempted_rows=len(attempted), missing_usefulness_labels=len(attempted)-len(labels),
                                labelled_attempts=len(labels), comparable_labelled_reports=len(ordered),
                                chronological_holdout_reports=held_out,
                                state="review_candidate" if len(ordered) >= 30 and held_out >= 6 else "insufficient_feedback",
                                limitations=["Owner labels describe usefulness or reported outcomes. They are not verified anomaly labels.",
                                             "Chronological counts are a review gate. Check shared observation windows, workload diversity, and label quality before training.",
                                             "This dataset does not retrain models or change scoring thresholds."])

    def rank(self, report: Snapshot, now: datetime) -> Ranking:
        ids = [item.finding_id for item in report.recommendations]
        history = defaultdict(list)
        for item in self._cards(now, report.scope):
            if item.attempted and item.recommendation_id in ids and item.rating in UTILITY:
                history[item.recommendation_id].append(item)
        eligible = {key: rows for key, rows in history.items() if len({row.report_id for row in rows}) >= 3}

        def score(key: str) -> int:
            total, weight = 2., 4.
            for row in eligible[key]:
                age = max(0., (now - row.created_utc).total_seconds() / 86400)
                w = 2 ** (-age / 90)
                effect = {"resolved": .1, "persists": -.1}.get(row.outcome, 0)
                evidence = {"observed_improvement": .1, "observed_deterioration": -.1}.get(row.evaluation_state, 0)
                total += w * min(1., max(0., UTILITY[row.rating] + effect + evidence))
                weight += w
            return int(20 * total / weight)

        ordered = iter(sorted((key for key in ids if key in eligible), key=score, reverse=True))
        ranked = [next(ordered) if key in eligible else key for key in ids]
        return Ranking(report_id=report.source_report_id, recommendation_ids=ranked, adjusted=ranked != ids,
                       eligible_history_counts={key: len(rows) for key, rows in eligible.items()},
                       reason="Only currently relevant recommendations with at least three distinct attempted reports can move. "
                              "Recency, owner feedback, and comparable evidence affect ordering.")
