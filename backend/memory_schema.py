"""Additive SQLite schema. Telemetry and memory have separate lifecycles."""
import sqlite3
from backend.activity_schema import migrate_activity
from backend.feedback_schema import FEEDBACK_TABLES
from backend.gateway_schema import GATEWAY_TABLES
from backend.integration_schema import INTEGRATION_TABLES
from backend.vault_schema import VAULT_TABLES

SCHEMA_VERSION = 7
TABLES = (
    """CREATE TABLE memory_settings (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        retention_days INTEGER NOT NULL CHECK (retention_days BETWEEN 1 AND 365),
        response_detail TEXT NOT NULL CHECK (response_detail IN ('standard', 'concise', 'detailed')),
        updated_utc TEXT
    )""",
    "INSERT INTO memory_settings VALUES (1, 90, 'standard', NULL)",
    """CREATE TABLE memory_records (
        id TEXT PRIMARY KEY, report_id TEXT NOT NULL UNIQUE,
        kind TEXT NOT NULL CHECK (kind IN ('diagnostic', 'incident')),
        category TEXT NOT NULL, title TEXT NOT NULL,
        status TEXT CHECK (status IN ('open', 'under_review', 'resolved', 'unresolved')),
        notes TEXT NOT NULL, snapshot TEXT NOT NULL, search_text TEXT NOT NULL,
        captured_utc TEXT NOT NULL, created_utc TEXT NOT NULL,
        updated_utc TEXT NOT NULL, expires_utc TEXT NOT NULL,
        CHECK ((kind = 'diagnostic' AND status IS NULL) OR (kind = 'incident' AND status IS NOT NULL))
    )""",
    "CREATE INDEX memory_category_time ON memory_records(category, created_utc DESC)",
    "CREATE INDEX memory_status_time ON memory_records(status, created_utc DESC)",
    "CREATE INDEX memory_expiry ON memory_records(expires_utc)",
    """CREATE TABLE memory_outcomes (
        memory_id TEXT NOT NULL REFERENCES memory_records(id) ON DELETE CASCADE,
        recommendation_id TEXT NOT NULL,
        attempted INTEGER NOT NULL CHECK (attempted IN (0, 1)),
        status TEXT NOT NULL CHECK (status IN ('pending', 'improved', 'unchanged', 'worsened', 'unknown')),
        notes TEXT NOT NULL, recorded_utc TEXT NOT NULL, updated_utc TEXT NOT NULL, after_snapshot TEXT,
        PRIMARY KEY (memory_id, recommendation_id),
        CHECK (attempted = 1 OR (status = 'pending' AND after_snapshot IS NULL))
    )""",
)
TRIGGERS = (
    """CREATE TRIGGER memory_fts_insert AFTER INSERT ON memory_records BEGIN
        INSERT INTO memory_fts VALUES(new.id, new.title, new.notes, new.search_text);
    END""",
    """CREATE TRIGGER memory_fts_delete AFTER DELETE ON memory_records BEGIN
        DELETE FROM memory_fts WHERE id = old.id;
    END""",
    """CREATE TRIGGER memory_fts_update AFTER UPDATE OF title, notes, search_text ON memory_records BEGIN
        DELETE FROM memory_fts WHERE id = old.id;
        INSERT INTO memory_fts VALUES(new.id, new.title, new.notes, new.search_text);
    END""",
)


def migrate(connection: sqlite3.Connection) -> None:
    connection.execute("BEGIN IMMEDIATE")
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version >= SCHEMA_VERSION:
        return
    if version not in (1, 2, 3, 4, 5, 6):
        raise RuntimeError("Archive migration requires telemetry schema version 1 through 6.")
    if version == 1:
        for statement in TABLES:
            connection.execute(statement)
        try:
            connection.execute("CREATE VIRTUAL TABLE memory_fts USING fts5(id UNINDEXED, title, notes, search_text)")
        except sqlite3.OperationalError as error:
            if "no such module: fts5" not in str(error).lower():
                raise
        else:
            for statement in TRIGGERS:
                connection.execute(statement)
    if version <= 2:
        for statement in FEEDBACK_TABLES:
            connection.execute(statement)
    if version <= 3:
        for statement in VAULT_TABLES:
            connection.execute(statement)
    if version <= 4:
        for statement in GATEWAY_TABLES:
            connection.execute(statement)
    if version <= 5:
        for statement in INTEGRATION_TABLES:
            connection.execute(statement)
    migrate_activity(connection)
    connection.execute("PRAGMA user_version = 7")
    connection.commit()
