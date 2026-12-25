"""Owner activity queries, retained usage analytics, and history management."""
from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from backend.activity_events import Category, utc
from backend.storage import SQLiteRepository

MAX_HISTORY = 100_000
DEFAULT_RETENTION = 30
MAX_EXPORT = 5000

COUNT_COLUMNS = """count(*) AS events,
    count(*) FILTER (WHERE status='completed') AS completed,
    count(*) FILTER (WHERE status='failed') AS failed,
    count(*) FILTER (WHERE status='cancelled') AS cancelled,
    count(*) FILTER (WHERE status='unknown') AS unknown"""
TOKEN_COLUMNS = """sum(input_tokens) AS input_tokens,sum(output_tokens) AS output_tokens,
    sum(total_tokens) AS total_tokens,count(input_tokens) AS input_reports,
    count(output_tokens) AS output_reports,count(total_tokens) AS total_reports"""
MODULES = {"gateway": "api_gateway", "vault": "credential_vault", "integrations": "tool_integrations",
           "security": "local_access_control", "system": "collector", "assistant": "diagnostic_assistant",
           "windows": "windows_action_engine", "ml": "candidate_builder", "live": "live_session", "vision": "screen_session",
           "computer": "computer_use", "automation": "workflows"}


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period: Literal["today", "24h", "7d", "30d", "custom"] = "24h"
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None
    category: Category | None = None
    client: Annotated[str, Field(pattern=r"^[a-fA-F0-9-]{32,36}$")] | None = None
    integration: Literal["opencode", "cline", "continue", "aider", "roo", "kilo", "cursor", "claude",
                         "codex", "windsurf", "custom"] | None = None
    provider: Annotated[str, Field(pattern=r"^[a-z_]{2,20}$")] | None = None
    status: Annotated[str, Field(pattern=r"^[a-z_]{2,35}$")] | None = None
    severity: Literal["info", "warning", "error"] | None = None
    view: Literal["all", "switching", "security"] = "all"
    q: Annotated[str, Field(max_length=80)] = ""
    order: Literal["newest", "oldest"] = "newest"

    @model_validator(mode="after")
    def dates(self):
        if self.period == "custom":
            if not self.start or not self.end or not timedelta(0) < self.end - self.start <= timedelta(days=31):
                raise ValueError("Use an ordered range of at most 31 days.")
        elif self.start is not None or self.end is not None:
            raise ValueError("Dates require a custom range.")
        return self

    def clause(self, now: datetime, *, analytics: bool = False) -> tuple[str, tuple]:
        end = now.astimezone(UTC)
        if self.period == "custom":
            start, end = self.start, self.end
        elif self.period == "today":
            start = end.replace(hour=0, minute=0, second=0, microsecond=0)
        else:
            start = end - timedelta(hours={"24h": 24, "7d": 168, "30d": 720}[self.period])
        conditions = ["at_utc>=?", "at_utc<=?"]
        values = [utc(start), utc(end)]
        columns = {"client": "client_id", "provider": "provider", "integration": "integration_id"}
        if not analytics:
            columns.update(category="category", status="status", severity="severity")
        for field, column in columns.items():
            value = getattr(self, field)
            if value is not None:
                conditions.append(column + "=?")
                values.append(value)
        if not analytics:
            if self.view == "security":
                conditions.append("(category IN ('security','vault','integrations') OR reason IN "
                                  "('privacy_policy','billing_unverified','budget_limit','invalid_api_key') OR status IN "
                                  "('privacy_policy','billing_unverified','budget_limit','invalid_api_key'))")
            if self.view == "switching":
                conditions.append("event_type='provider_switch'")
            if self.q.strip():
                conditions.append("instr(lower(description), lower(?))>0")
                values.append(self.q.strip())
        return " AND ".join(conditions), tuple(values)


class Cursor(BaseModel):
    at: AwareDatetime
    sequence: Annotated[int, Field(gt=0, le=9_223_372_036_854_775_807)]


class ActivityStore:
    def __init__(self, repository: SQLiteRepository):
        self.repository = repository

    def retention(self) -> int:
        with self.repository.connect() as db:
            row = db.execute("SELECT retention_days FROM activity_settings WHERE singleton=1").fetchone()
            return row["retention_days"] if row else DEFAULT_RETENTION

    def configure(self, days: int) -> None:
        with self.repository.connect() as db:
            db.execute("""INSERT INTO activity_settings(singleton,retention_days) VALUES(1,?)
                       ON CONFLICT(singleton) DO UPDATE SET retention_days=excluded.retention_days""", (days,))

    @staticmethod
    def history_changed(db, removed: int) -> None:
        if removed:
            db.execute("""INSERT INTO activity_settings(singleton,retention_days,history_revision) VALUES(1,?,1)
                       ON CONFLICT(singleton) DO UPDATE SET history_revision=history_revision+1""", (DEFAULT_RETENTION,))

    def sweep(self, now: datetime) -> None:
        cutoff = utc(now - timedelta(days=self.retention()))
        with self.repository.connect() as db:
            removed = db.execute("DELETE FROM activity_events WHERE at_utc<?", (cutoff,)).rowcount
            removed += db.execute("""DELETE FROM activity_events WHERE sequence <= (
                       SELECT sequence FROM activity_events ORDER BY sequence DESC LIMIT 1 OFFSET ?)""", (MAX_HISTORY,)).rowcount
            self.history_changed(db, removed)

    def list(self, filters: Filters, now: datetime, limit: int = 40, cursor: Cursor | None = None,
             after: int | None = None) -> dict:
        clause, values = filters.clause(now)
        with self.repository.connect() as db:
            db.execute("BEGIN")
            watermark = db.execute("SELECT coalesce(max(sequence),0) FROM activity_events").fetchone()[0]
            revision = db.execute("SELECT history_revision FROM activity_settings WHERE singleton=1").fetchone()
            direction, relation = ("ASC", ">") if filters.order == "oldest" else ("DESC", "<")
            order = f"at_utc {direction},sequence {direction}"
            if after is not None:
                clause += " AND sequence>?"
                values += (after,)
                order = "sequence ASC"
            elif cursor:
                clause += f" AND (at_utc,sequence) {relation} (?,?)"
                values += (utc(cursor.at), cursor.sequence)
            # Delta polling must seek the rowid, even when a broad time filter looks competitive.
            table = "activity_events NOT INDEXED" if after is not None else "activity_events"
            rows = db.execute(f"SELECT * FROM {table} WHERE {clause} ORDER BY {order} LIMIT ?",
                              (*values, limit + 1)).fetchall()
        events = [dict(row, source_module=MODULES.get(row["category"], "unknown")) for row in rows[:limit]]
        more = len(rows) > limit
        next_cursor = {"at": events[-1]["at_utc"], "sequence": events[-1]["sequence"]} if more and after is None else None
        return {"events": events, "cursor": next_cursor, "watermark": events[-1]["sequence"] if more and after is not None
                else max(watermark, after or 0), "more": more, "as_of_utc": utc(now),
                "history_revision": revision[0] if revision else 0}

    def analytics(self, filters: Filters, now: datetime) -> dict:
        clause, values = filters.clause(now, analytics=True)
        if filters.provider is not None:
            logical, logical_values = filters.model_copy(update={"provider": None}).clause(now, analytics=True)
            logical += " AND EXISTS (SELECT 1 FROM activity_events a WHERE a.request_id=activity_events.request_id "                        "AND a.event_type='attempt' AND a.provider=? AND a.dispatched=1)"
            logical_values += (filters.provider,)
        else:
            logical, logical_values = clause, values
        mixed = f"(event_type='request' AND {logical}) OR (event_type='attempt' AND {clause})"
        mixed_values = (*logical_values, *values)
        with self.repository.connect() as db:
            db.execute("BEGIN")
            outcomes = dict(db.execute(f"""SELECT {COUNT_COLUMNS} FROM activity_events
                WHERE event_type='request' AND {logical}""", logical_values).fetchone())
            metering = dict(db.execute(f"""SELECT {TOKEN_COLUMNS},count(*) AS routing_attempts,
                count(*) FILTER (WHERE dispatched=1) AS upstream_attempts,
                count(*) FILTER (WHERE dispatched IS NULL) AS unknown_attempts,
                count(*) FILTER (WHERE status='provider_rate_limit') AS rate_limits,
                count(*) FILTER (WHERE status='provider_quota') AS quota_events,
                count(*) FILTER (WHERE status IN ('budget_limit','billing_unverified')) AS budget_blocks
                FROM activity_events WHERE event_type='attempt' AND {clause}""", values).fetchone())
            latency = db.execute(f"""WITH ranked AS (
                SELECT duration_ms,row_number() OVER (ORDER BY duration_ms) AS position,count(*) OVER() AS n
                FROM activity_events WHERE event_type='request' AND duration_ms IS NOT NULL AND {logical})
                SELECT count(*) AS measured,avg(duration_ms) AS average_ms,
                avg(duration_ms) FILTER (WHERE position IN ((n+1)/2,(n+2)/2)) AS median_ms,
                max(duration_ms) FILTER (WHERE position=(95*n+99)/100) AS p95_ms FROM ranked""", logical_values).fetchone()
            sw = db.execute(f"""SELECT count(*) FROM activity_events WHERE event_type='provider_switch'
                              AND dispatched=1 AND from_provider<>provider AND {clause}""", values).fetchone()[0]
            clients = db.execute(f"""SELECT client_id,max(integration_id) AS integration_id,
                sum(input_tokens) AS input_tokens,sum(output_tokens) AS output_tokens,sum(total_tokens) AS total_tokens,
                group_concat(DISTINCT CASE WHEN event_type='attempt' AND dispatched=1 THEN provider END) AS providers,
                max(CASE WHEN event_type='request' AND status='completed' THEN at_utc END) AS last_success,
                count(*) FILTER (WHERE event_type='request') AS requests,
                count(*) FILTER (WHERE event_type='request' AND status='completed') AS successful,
                count(*) FILTER (WHERE event_type='request' AND status='failed') AS failures,
                EXISTS(SELECT 1 FROM gateway_clients WHERE id=activity_events.client_id) AS authorized,
                (SELECT last_utc FROM gateway_client_seen s WHERE s.client_id=activity_events.client_id) AS last_authenticated_utc
                FROM activity_events WHERE client_id IS NOT NULL AND ({mixed})
                GROUP BY client_id ORDER BY requests DESC,client_id LIMIT 50""", mixed_values).fetchall()
            active = db.execute(f"""SELECT count(DISTINCT client_id) FROM activity_events WHERE event_type='request'
                AND {logical} AND EXISTS(SELECT 1 FROM gateway_clients WHERE id=activity_events.client_id)""",
                logical_values).fetchone()[0]
            grouped = db.execute(f"""SELECT provider,model,credential_id,status,{TOKEN_COLUMNS},
                count(*) AS attempts,avg(duration_ms) AS average_ms,
                max(at_utc) FILTER (WHERE status='completed') AS last_success_utc,
                max(at_utc) FILTER (WHERE status<>'completed') AS last_error_utc
                FROM activity_events WHERE event_type='attempt' AND (dispatched=1 OR legacy=1)
                AND provider IS NOT NULL AND {clause}
                GROUP BY provider,model,credential_id,status ORDER BY attempts DESC,provider,model,credential_id,status LIMIT 100""", values).fetchall()
            provider_totals = db.execute(f"""SELECT provider,{COUNT_COLUMNS},sum(total_tokens) AS total_tokens
                FROM activity_events WHERE event_type='attempt' AND dispatched=1 AND provider IS NOT NULL AND {clause}
                GROUP BY provider ORDER BY provider""", values).fetchall()
            series = db.execute(f"""SELECT substr(at_utc,1,10) AS day,
                count(*) FILTER (WHERE event_type='request') AS requests,
                count(*) FILTER (WHERE event_type='request' AND status='completed') AS successful,
                sum(total_tokens) AS total_tokens FROM activity_events
                WHERE {mixed} GROUP BY day ORDER BY day""", mixed_values).fetchall()
        breakdown = []
        for row in clients:
            item = dict(row)
            item["providers"] = (item["providers"] or "").split(",") if item["providers"] else []
            breakdown.append(item)
        return {"requests": outcomes, "usage": metering, "latency": dict(latency), "provider_switches": sw,
                "active_clients": active,
                "clients": breakdown, "providers": [dict(row) for row in grouped], "series": [dict(row) for row in series],
                "provider_totals": [dict(row) for row in provider_totals],
                "estimated_cost_cents": None, "pricing_available": False, "as_of_utc": utc(now)}

    def delete(self, selected: list[int] | None) -> int:
        with self.repository.connect() as db:
            if selected is None:
                removed = db.execute("DELETE FROM activity_events").rowcount
            else:
                removed = db.execute("DELETE FROM activity_events WHERE sequence IN (" + ",".join("?" for _ in selected) +
                                     ")", tuple(selected)).rowcount
            self.history_changed(db, removed)
            return removed

    def export(self, filters: Filters, now: datetime) -> tuple[list[dict], bool]:
        result = self.list(filters, now, MAX_EXPORT)
        return result["events"], result["more"]


def csv_export(rows: list[dict]) -> str:
    fields = ("sequence", "at_utc", "schema_version", "category", "source_module", "event_type", "severity", "status", "description",
              "client_id", "integration_id", "credential_id", "request_id", "provider", "model", "duration_ms",
              "input_tokens", "output_tokens", "total_tokens", "reason", "from_provider", "policy", "compatibility",
              "dispatched", "legacy")
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(fields)
    for row in rows:
        writer.writerow([csv_value(row.get(field)) for field in fields])
    return output.getvalue()


def csv_value(value):
    if isinstance(value, str) and (value.startswith(("\t", "\r", "\n")) or
                                   value.lstrip().startswith(("=", "+", "-", "@"))):
        return "'" + value
    return value
