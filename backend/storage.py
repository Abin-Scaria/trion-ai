import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from pydantic import TypeAdapter

from agent.models import HostSample, ProcessSample
from backend.memory_schema import migrate

PROCESS_LIST = TypeAdapter(list[ProcessSample])

SCHEMA = """
CREATE TABLE IF NOT EXISTS device (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    id TEXT NOT NULL,
    os_family TEXT NOT NULL,
    created_at_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS samples (
    id INTEGER PRIMARY KEY,
    device_id TEXT NOT NULL,
    timestamp_utc TEXT NOT NULL,
    cpu_pct REAL,
    ram_pct REAL,
    ram_used_bytes INTEGER,
    ram_total_bytes INTEGER,
    disk_volume TEXT NOT NULL,
    disk_used_bytes INTEGER,
    disk_total_bytes INTEGER,
    network_rx_bytes_per_sec REAL,
    network_tx_bytes_per_sec REAL,
    quality_flags TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS samples_time ON samples (timestamp_utc, id);
CREATE TABLE IF NOT EXISTS latest_processes (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    sample_id INTEGER NOT NULL REFERENCES samples(id) ON DELETE CASCADE,
    processes_json BLOB NOT NULL
);
"""

SESSION_MIGRATION = """
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS workload_sessions (
    id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    note TEXT,
    start_utc TEXT NOT NULL,
    end_utc TEXT CHECK (end_utc >= start_utc)
);
CREATE UNIQUE INDEX IF NOT EXISTS workload_one_open ON workload_sessions ((1)) WHERE end_utc IS NULL;
CREATE INDEX IF NOT EXISTS workload_time ON workload_sessions (start_utc);
CREATE TABLE IF NOT EXISTS collector_runs (
    id INTEGER PRIMARY KEY,
    start_utc TEXT NOT NULL,
    stop_utc TEXT CHECK (stop_utc >= start_utc),
    last_sample_utc TEXT,
    interval_seconds REAL NOT NULL CHECK (interval_seconds > 0)
);
CREATE INDEX IF NOT EXISTS collector_runs_time ON collector_runs (start_utc);
PRAGMA user_version = 1;
COMMIT;
"""


def utc_key(value: datetime) -> str:
    if value.utcoffset() is None:
        raise ValueError("A timezone-aware timestamp is required")
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def read_sample(row: sqlite3.Row) -> HostSample:
    fields = dict(row)
    fields["quality_flags"] = json.loads(fields["quality_flags"])
    return HostSample.model_validate(fields)


class SQLiteRepository:
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=2)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self, now: datetime, cutoff: datetime) -> str:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(SCHEMA)
            if connection.execute("PRAGMA user_version").fetchone()[0] == 0:
                connection.executescript(SESSION_MIGRATION)
            migrate(connection)
            connection.execute(
                "INSERT OR IGNORE INTO device VALUES (1, ?, 'Windows', ?)",
                (str(uuid4()), utc_key(now)),
            )
            connection.execute("DELETE FROM samples WHERE timestamp_utc < ?", (utc_key(cutoff),))
            return connection.execute("SELECT id FROM device WHERE singleton = 1").fetchone()["id"]

    def record(
        self,
        device_id: str,
        sample: HostSample,
        processes: list[ProcessSample] | None,
        cutoff: datetime,
        run_id: int | None = None,
    ) -> None:
        values = sample.model_dump()
        values.update(
            device_id=device_id,
            timestamp_utc=utc_key(sample.timestamp_utc),
            quality_flags=json.dumps(sample.quality_flags),
        )
        with self.connect() as connection:
            record = connection.execute(
                """
                INSERT INTO samples (
                    device_id, timestamp_utc, cpu_pct, ram_pct, ram_used_bytes, ram_total_bytes,
                    disk_volume, disk_used_bytes, disk_total_bytes,
                    network_rx_bytes_per_sec, network_tx_bytes_per_sec, quality_flags
                ) VALUES (
                    :device_id, :timestamp_utc, :cpu_pct, :ram_pct, :ram_used_bytes, :ram_total_bytes,
                    :disk_volume, :disk_used_bytes, :disk_total_bytes,
                    :network_rx_bytes_per_sec, :network_tx_bytes_per_sec, :quality_flags
                )
                """,
                values,
            )
            if processes is not None:
                connection.execute(
                    """
                    INSERT INTO latest_processes VALUES (1, ?, ?)
                    ON CONFLICT(singleton) DO UPDATE SET
                        sample_id = excluded.sample_id, processes_json = excluded.processes_json
                    """,
                    (record.lastrowid, PROCESS_LIST.dump_json(processes)),
                )
            connection.execute("DELETE FROM samples WHERE timestamp_utc < ?", (utc_key(cutoff),))
            if run_id is not None:
                connection.execute(
                    """UPDATE collector_runs SET last_sample_utc = MAX(COALESCE(last_sample_utc, ?), ?)
                       WHERE id = ?""", (values["timestamp_utc"], values["timestamp_utc"], run_id),
                )

    def latest(self) -> HostSample | None:
        with self.connect() as connection:
            row = connection.execute("SELECT * FROM samples ORDER BY id DESC LIMIT 1").fetchone()
            return read_sample(row) if row is not None else None

    def latest_processes(self) -> tuple[HostSample, list[ProcessSample]] | None:
        with self.connect() as connection:
            row = connection.execute(
                """
                SELECT samples.*, latest_processes.processes_json
                FROM latest_processes JOIN samples ON samples.id = latest_processes.sample_id
                """
            ).fetchone()
            if row is None:
                return None
            return read_sample(row), PROCESS_LIST.validate_json(row["processes_json"])

    def history(self, start: datetime, end: datetime, limit: int) -> list[HostSample]:
        with self.connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM samples WHERE timestamp_utc >= ? AND timestamp_utc < ?
                ORDER BY timestamp_utc, id LIMIT ?
                """,
                (utc_key(start), utc_key(end), limit),
            )
            return [read_sample(row) for row in rows]

    @contextmanager
    def analysis_rows(self, start: datetime, end: datetime, limit: int) -> Iterator[sqlite3.Cursor]:
        # Read stored types directly so analysis can count invalid readings before coercion.
        connection = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
        try:
            connection.row_factory = sqlite3.Row
            cursor = connection.execute(
                """
                SELECT id, timestamp_utc, cpu_pct, ram_pct, ram_used_bytes, ram_total_bytes,
                       disk_volume, disk_used_bytes, disk_total_bytes, network_rx_bytes_per_sec,
                       network_tx_bytes_per_sec, quality_flags
                FROM samples WHERE timestamp_utc >= ? AND timestamp_utc < ?
                ORDER BY timestamp_utc, id LIMIT ?
                """,
                (utc_key(start), utc_key(end), limit),
            )
            try:
                yield cursor
            finally:
                cursor.close()
        finally:
            connection.close()
