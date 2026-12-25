"""Bounded SQLite reads and owner-controlled transactions for system memory."""
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from backend.memory_models import (
    EditMemory, EvidenceAvailability, MemoryCard, MemoryFilters, MemoryRecord, MemorySettings, MemorySummary,
    Outcome, SaveMemory, SaveOutcome, Snapshot,
)
from backend.storage import SQLiteRepository, utc_key

LIMIT = 500
CARD = """id, kind, category, title, status, created_utc, updated_utc, expires_utc, captured_utc,
    EXISTS(SELECT 1 FROM memory_outcomes o WHERE o.memory_id = memory_records.id AND o.status = 'improved')
    AS has_improved_outcome"""


class MemoryProblem(Exception):
    def __init__(self, status: int, code: str, detail: str) -> None:
        self.status, self.code, self.detail = status, code, detail


def missing() -> MemoryProblem:
    return MemoryProblem(404, "memory_not_found", "The saved memory is unavailable, deleted, or expired.")


class MemoryStore:
    def __init__(self, repository: SQLiteRepository) -> None:
        self.repository = repository
        with repository.connect() as db:
            self.fts = db.execute("SELECT 1 FROM sqlite_master WHERE name = 'memory_fts'").fetchone() is not None

    @contextmanager
    def transaction(self):
        with self.repository.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def settings(db: sqlite3.Connection) -> MemorySettings:
        return MemorySettings.model_validate(dict(db.execute(
            "SELECT retention_days, response_detail FROM memory_settings WHERE singleton = 1"
        ).fetchone()))

    @staticmethod
    def purge(db: sqlite3.Connection, stamp: str) -> int:
        db.execute("DELETE FROM recommendation_feedback WHERE expires_utc <= ?", (stamp,))
        return db.execute("DELETE FROM memory_records WHERE expires_utc <= ?", (stamp,)).rowcount

    def sweep(self, now: datetime) -> int:
        with self.transaction() as db:
            return self.purge(db, utc_key(now))

    def summary(self, now: datetime) -> MemorySummary:
        with self.repository.connect() as db:
            db.execute("BEGIN")
            row = db.execute("""SELECT count(*) AS total, coalesce(sum(kind = 'incident'), 0) AS incidents,
                coalesce(sum(status IN ('open', 'under_review', 'unresolved')), 0) AS open_incidents,
                coalesce(sum(status = 'resolved'), 0) AS resolved_incidents,
                coalesce(sum(length(cast(snapshot AS blob)) + length(cast(notes AS blob)) + length(cast(title AS blob))), 0)
                + (SELECT coalesce(sum(length(cast(o.notes AS blob)) + coalesce(length(cast(o.after_snapshot AS blob)), 0)), 0)
                    FROM memory_outcomes o JOIN memory_records m ON m.id = o.memory_id WHERE m.expires_utc > ?)
                AS payload_bytes FROM memory_records WHERE expires_utc > ?""", (utc_key(now), utc_key(now))).fetchone()
            return MemorySummary(**dict(row), diagnostics=row["total"] - row["incidents"], record_limit=LIMIT,
                                 settings=self.settings(db), search_mode="fts5" if self.fts else "keyword")

    def search(self, filters: MemoryFilters, now: datetime, *, unresolved: bool = False,
             helped: bool = False) -> list[MemoryCard]:
        where = ["expires_utc > ?"]
        args: list[str | int] = [utc_key(now)]
        for column, value in (("category", filters.category), ("kind", filters.kind), ("status", filters.status),
                              ("report_id", filters.report_id)):
            if value:
                where.append(column + " = ?")
                args.append(str(value))
        if filters.start:
            where.append("created_utc >= ?")
            args.append(utc_key(filters.start))
        if filters.end:
            where.append("created_utc < ?")
            args.append(utc_key(filters.end))
        if unresolved:
            where.append("status IN ('open', 'under_review', 'unresolved')")
        if helped:
            where.append("""EXISTS(SELECT 1 FROM memory_outcomes o
                         WHERE o.memory_id = memory_records.id AND o.status = 'improved')""")
        tokens = list(dict.fromkeys(re.findall(r"[^\W_]+", filters.q.casefold())))[:8]
        order = "created_utc DESC, id ASC"
        sort_args = []
        if tokens:
            if self.fts:
                where.append("id IN (SELECT id FROM memory_fts WHERE memory_fts MATCH ?)")
                args.append(" OR ".join(f'"{word}"' for word in tokens))
                order = "coalesce((SELECT rank FROM memory_fts WHERE memory_fts MATCH ? AND memory_fts.id = memory_records.id),0), " + order
                sort_args = [args[-1]]
            else:
                corpus = "lower(title || ' ' || notes || ' ' || search_text)"
                checks = [f"instr({corpus}, ?) > 0" for _ in tokens]
                where.append("(" + " OR ".join(checks) + ")")
                args.extend(tokens)
                order = "(" + " + ".join("(" + check + ")" for check in checks) + ") DESC, " + order
                sort_args = tokens
        elif filters.q.strip():
            return []
        relevance = [text for enabled, text in (
            (tokens, "Keyword match"), (filters.category, "Same resource category"),
            (filters.status or unresolved, "Requested incident status"), (helped, "Owner reported improvement"),
        ) if enabled] or ["Recent saved record"]
        query = f"SELECT {CARD} FROM memory_records WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ? OFFSET ?"
        with self.repository.connect() as db:
            return [MemoryCard.model_validate(dict(row) | {"relevance": relevance})
                    for row in db.execute(query, (*args, *sort_args, filters.limit, filters.offset))]

    @staticmethod
    def active(db: sqlite3.Connection, identifier: UUID, now: datetime) -> sqlite3.Row:
        row = db.execute(f"SELECT {CARD}, notes, snapshot FROM memory_records WHERE id = ? AND expires_utc > ?",
                         (str(identifier), utc_key(now))).fetchone()
        if row is None:
            raise missing()
        return row

    @staticmethod
    def availability(db: sqlite3.Connection, snapshot: Snapshot) -> list[EvidenceAvailability]:
        first = db.execute("SELECT min(timestamp_utc) FROM samples").fetchone()[0]
        result = []
        for source in snapshot.evidence:
            if not source.available:
                state = "unavailable"
            elif source.endpoint.startswith("/api/v1/metrics/") and source.end_utc is not None:
                end = utc_key(source.end_utc)
                start = utc_key(source.start_utc) if source.start_utc else end
                found = db.execute("SELECT 1 FROM samples WHERE timestamp_utc BETWEEN ? AND ? LIMIT 1",
                                   (start, end)).fetchone()
                state = "expired_or_missing" if not found else "partial" if first and first > start else "present"
            else:
                state = "live_source"
            result.append(EvidenceAvailability(evidence_id=source.id, state=state))
        return result

    def detail(self, identifier: UUID, now: datetime) -> MemoryRecord:
        with self.repository.connect() as db:
            db.execute("BEGIN")
            return self._detail(db, identifier, now)

    def _detail(self, db: sqlite3.Connection, identifier: UUID, now: datetime) -> MemoryRecord:
        record = dict(self.active(db, identifier, now))
        snapshot = Snapshot.model_validate_json(record["snapshot"])
        outcomes = []
        for row in db.execute("""SELECT recommendation_id, attempted, status, notes, recorded_utc, updated_utc,
                                 after_snapshot FROM memory_outcomes WHERE memory_id = ? ORDER BY recorded_utc, recommendation_id""",
                              (str(identifier),)):
            fields = dict(row)
            raw = fields.pop("after_snapshot")
            after = Snapshot.model_validate_json(raw) if raw else None
            outcomes.append(Outcome(**fields, after=after, after_availability=self.availability(db, after) if after else []))
        record.update(snapshot=snapshot, evidence_availability=self.availability(db, snapshot), outcomes=outcomes)
        return MemoryRecord.model_validate(record)

    def create(self, entry: SaveMemory, snapshot: Snapshot, now: datetime) -> MemoryRecord:
        identifier, stamp = uuid4(), utc_key(now)
        search = " ".join((snapshot.scope, *(item.title for item in snapshot.findings),
                           *(item.action for item in snapshot.recommendations)))
        with self.transaction() as db:
            self.purge(db, stamp)
            exists = db.execute("SELECT id FROM memory_records WHERE report_id = ?", (str(entry.report_id),)).fetchone()
            if exists:
                existing = self._detail(db, UUID(exists["id"]), now)
                if (existing.kind, existing.title, existing.notes) == (entry.kind, entry.title, entry.notes):
                    return existing
                raise MemoryProblem(409, "report_already_saved", "This diagnostic report already has a saved memory.")
            if db.execute("SELECT count(*) FROM memory_records").fetchone()[0] >= LIMIT:
                raise MemoryProblem(409, "memory_limit", "Delete a saved record before adding another.")
            expiry = utc_key(now + timedelta(days=self.settings(db).retention_days))
            db.execute("""INSERT INTO memory_records (id, report_id, kind, category, title, status, notes, snapshot,
                      search_text, captured_utc, created_utc, updated_utc, expires_utc)
                      VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                       (str(identifier), str(entry.report_id), entry.kind, snapshot.scope, entry.title,
                        "open" if entry.kind == "incident" else None, entry.notes, snapshot.model_dump_json(), search,
                        utc_key(snapshot.captured_utc), stamp, stamp, expiry))
            return self._detail(db, identifier, now)

    def update(self, identifier: UUID, entry: EditMemory, now: datetime) -> MemoryRecord:
        with self.transaction() as db:
            existing = self.active(db, identifier, now)
            if entry.status and existing["kind"] != "incident":
                raise MemoryProblem(422, "not_an_incident", "Only incidents have a status.")
            db.execute("UPDATE memory_records SET title = ?, notes = ?, status = ?, updated_utc = ? WHERE id = ?",
                       (entry.title, entry.notes, entry.status or existing["status"], utc_key(now), str(identifier)))
            return self._detail(db, identifier, now)

    def outcome(self, identifier: UUID, entry: SaveOutcome, after: Snapshot | None, now: datetime) -> MemoryRecord:
        with self.transaction() as db:
            record = self._detail(db, identifier, now)
            if record.kind != "incident" or entry.recommendation_id not in {
                recommendation.finding_id for recommendation in record.snapshot.recommendations
            }:
                raise MemoryProblem(422, "unknown_recommendation", "Select a saved recommendation on this incident.")
            if after and (after.scope != record.category or after.captured_utc <= record.captured_utc):
                raise MemoryProblem(422, "invalid_comparison", "Choose a later report with the same diagnostic scope.")
            stamp = utc_key(now)
            db.execute("""INSERT INTO memory_outcomes VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(memory_id, recommendation_id) DO UPDATE SET attempted=excluded.attempted,
                status=excluded.status, notes=excluded.notes, updated_utc=excluded.updated_utc,
                after_snapshot=CASE WHEN excluded.attempted = 0 THEN NULL
                    ELSE coalesce(excluded.after_snapshot, memory_outcomes.after_snapshot) END""",
                       (str(identifier), entry.recommendation_id, int(entry.attempted), entry.status, entry.notes,
                        stamp, stamp, after.model_dump_json() if after else None))
            db.execute("UPDATE memory_records SET updated_utc = ? WHERE id = ?", (stamp, str(identifier)))
            return self._detail(db, identifier, now)

    def delete(self, identifier: UUID, now: datetime) -> None:
        with self.transaction() as db:
            self.active(db, identifier, now)
            db.execute("DELETE FROM memory_records WHERE id = ?", (str(identifier),))

    def clear(self) -> int:
        with self.transaction() as db:
            db.execute("DELETE FROM recommendation_feedback")
            return db.execute("DELETE FROM memory_records").rowcount

    def change_settings(self, settings: MemorySettings, now: datetime, *, confirm_expiration: bool = False) -> tuple[MemorySettings, int]:
        stamp = utc_key(now)
        with self.transaction() as db:
            expired = self.purge(db, stamp)
            db.execute("UPDATE memory_settings SET retention_days = ?, response_detail = ?, updated_utc = ?",
                       (settings.retention_days, settings.response_detail, stamp))
            dates = [(utc_key(datetime.fromisoformat(row["created_utc"]) + timedelta(days=settings.retention_days)), row["id"])
                     for row in db.execute("SELECT id, created_utc FROM memory_records")]
            feedback_dates = [(utc_key(datetime.fromisoformat(row["created_utc"]) + timedelta(days=settings.retention_days)), row["id"])
                              for row in db.execute("SELECT id, created_utc FROM recommendation_feedback")]
            if not confirm_expiration and any(expiry <= stamp for expiry, _ in [*dates, *feedback_dates]):
                raise MemoryProblem(409, "retention_confirmation", "Confirm expiration of existing records before applying this policy.")
            db.executemany("UPDATE memory_records SET expires_utc = ? WHERE id = ?", dates)
            db.executemany("UPDATE recommendation_feedback SET expires_utc = ? WHERE id = ?", feedback_dates)
            return settings, expired + self.purge(db, stamp)

    def export(self, ids: list[UUID], now: datetime) -> list[MemoryRecord]:
        with self.repository.connect() as db:
            db.execute("BEGIN")
            return [self._detail(db, identifier, now) for identifier in dict.fromkeys(ids)]

    def visible(self, ids: list[UUID], now: datetime) -> set[UUID]:
        if not ids:
            return set()
        arguments = [str(identifier) for identifier in dict.fromkeys(ids)]
        with self.repository.connect() as db:
            query = "SELECT id FROM memory_records WHERE expires_utc > ? AND id IN (" + ",".join("?" for _ in arguments) + ")"
            return {UUID(row["id"]) for row in db.execute(query, (utc_key(now), *arguments))}
