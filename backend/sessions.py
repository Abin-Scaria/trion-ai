from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, Field, field_validator

from backend.storage import SQLiteRepository, utc_key

Workload = Literal["idle", "browsing", "coding", "video_playback", "gaming", "multitasking", "other", "unlabelled"]
SESSION_LIMIT = 256
WORKLOAD_HISTORY_LIMIT = 30


class WorkloadStart(BaseModel, extra="forbid"):
    category: Workload
    note: str | None = Field(default=None, max_length=240)

    @field_validator("note")
    @classmethod
    def printable_note(cls, note: str | None) -> str | None:
        if note is None:
            return None
        if note and not note.isprintable():
            raise ValueError("Use a single line of printable text.")
        return note.strip() or None


class WorkloadSession(WorkloadStart):
    id: UUID
    start_utc: AwareDatetime
    end_utc: AwareDatetime | None


class WorkloadEnd(BaseModel, extra="forbid"):
    pass


class WorkloadHistory(BaseModel):
    active: WorkloadSession | None
    recent: list[WorkloadSession]


class MonitoringRun(BaseModel):
    id: int
    start_utc: AwareDatetime
    stop_utc: AwareDatetime | None
    last_sample_utc: AwareDatetime | None
    interval_seconds: float


class WorkloadConflict(Exception):
    """A workload session conflicts with a recorded boundary."""


class SessionRepository:
    def __init__(self, storage: SQLiteRepository) -> None:
        self.storage = storage

    def start_workload(self, entry: WorkloadStart, now: datetime) -> WorkloadSession:
        timestamp = utc_key(now)
        with self.storage.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute(
                "SELECT end_utc FROM workload_sessions ORDER BY start_utc DESC, rowid DESC LIMIT 1",
            ).fetchone()
            if previous is not None and (previous["end_utc"] is None or previous["end_utc"] > timestamp):
                raise WorkloadConflict
            session = WorkloadSession(**entry.model_dump(), id=uuid4(), start_utc=now, end_utc=None)
            db.execute("INSERT INTO workload_sessions VALUES (?, ?, ?, ?, NULL)",
                       (str(session.id), entry.category, entry.note, timestamp))
            return session

    def end_workload(self, session_id: UUID, now: datetime) -> WorkloadSession | None:
        timestamp = utc_key(now)
        with self.storage.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM workload_sessions WHERE id = ?", (str(session_id),)).fetchone()
            if row is None:
                return None
            session = WorkloadSession.model_validate(dict(row))
            if session.end_utc is not None:
                return session
            if timestamp < row["start_utc"]:
                raise WorkloadConflict
            db.execute("UPDATE workload_sessions SET end_utc = ? WHERE id = ?", (timestamp, str(session_id)))
            return session.model_copy(update={"end_utc": now})

    def workload_history(self) -> WorkloadHistory:
        with self.storage.connect() as db:
            rows = db.execute("SELECT * FROM workload_sessions ORDER BY start_utc DESC, rowid DESC LIMIT ?",
                              (WORKLOAD_HISTORY_LIMIT,))
            recent = [WorkloadSession.model_validate(dict(row)) for row in rows]
        return WorkloadHistory(active=next((record for record in recent if record.end_utc is None), None), recent=recent)

    def start_monitoring(self, now: datetime, interval: float) -> int:
        with self.storage.connect() as db:
            row = db.execute(
                "INSERT INTO collector_runs(start_utc, interval_seconds) VALUES (?, ?) RETURNING id",
                (utc_key(now), interval),
            ).fetchone()
            return int(row["id"])

    def stop_monitoring(self, run_id: int, now: datetime) -> None:
        with self.storage.connect() as db:
            db.execute("UPDATE collector_runs SET stop_utc = MAX(?, start_utc, COALESCE(last_sample_utc, start_utc)) WHERE id = ?",
                       (utc_key(now), run_id))

    def context_windows(
        self, start: datetime, end: datetime,
    ) -> tuple[list[WorkloadSession], list[MonitoringRun], bool]:
        with self.storage.connect() as db:
            db.execute("BEGIN")
            before, after = utc_key(start), utc_key(end)
            workloads = db.execute(
                """SELECT id, category, NULL AS note, start_utc, end_utc FROM workload_sessions
                   WHERE start_utc < ? AND (end_utc IS NULL OR end_utc > ?)
                   ORDER BY start_utc, rowid LIMIT ?""",
                (after, before, SESSION_LIMIT + 1),
            ).fetchall()
            runs = db.execute(
                """SELECT * FROM collector_runs WHERE start_utc < ?
                   AND COALESCE(stop_utc, last_sample_utc, start_utc) >= ?
                   ORDER BY start_utc, id LIMIT ?""",
                (after, before, SESSION_LIMIT + 1),
            ).fetchall()
        return (
            [WorkloadSession.model_validate(dict(row)) for row in workloads[:SESSION_LIMIT]],
            [MonitoringRun.model_validate(dict(row)) for row in runs[:SESSION_LIMIT]],
            len(workloads) > SESSION_LIMIT or len(runs) > SESSION_LIMIT,
        )
