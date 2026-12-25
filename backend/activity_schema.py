"""Move existing specialized activity into the canonical store in one transaction."""
from datetime import datetime

from backend.activity_events import record

ACTIVITY_TABLES = (
    """CREATE TABLE activity_events (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT, at_utc TEXT NOT NULL, schema_version INTEGER NOT NULL DEFAULT 1,
        category TEXT NOT NULL, event_type TEXT NOT NULL, severity TEXT NOT NULL, status TEXT NOT NULL,
        description TEXT NOT NULL, client_id TEXT, integration_id TEXT, credential_id TEXT, request_id TEXT,
        provider TEXT, model TEXT, duration_ms INTEGER, input_tokens INTEGER, output_tokens INTEGER,
        total_tokens INTEGER, reason TEXT, from_provider TEXT, policy TEXT, compatibility TEXT,
        dispatched INTEGER, legacy INTEGER NOT NULL DEFAULT 0
    )""",
    "CREATE INDEX activity_chronology ON activity_events(at_utc,sequence)",
    "CREATE INDEX activity_category ON activity_events(category,at_utc,sequence)",
    "CREATE INDEX activity_type ON activity_events(event_type,at_utc,sequence)",
    "CREATE INDEX activity_client ON activity_events(client_id,at_utc,sequence)",
    "CREATE INDEX activity_provider ON activity_events(provider,at_utc,sequence)",
    "CREATE INDEX activity_request ON activity_events(request_id,sequence)",
    """CREATE TABLE activity_settings (singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        retention_days INTEGER NOT NULL, history_revision INTEGER NOT NULL DEFAULT 0)""",
)

VIEWS = (
    """CREATE VIEW vault_events AS SELECT sequence,credential_id,provider,event_type AS action,at_utc
       FROM activity_events WHERE category='vault'""",
    """CREATE VIEW integration_events AS SELECT sequence,integration_id AS tool,event_type AS action,at_utc
       FROM activity_events WHERE category='integrations'""",
    """CREATE VIEW gateway_events AS SELECT sequence,request_id,at_utc,client_id,provider,model,
       NULL AS credential_alias,input_tokens,output_tokens,total_tokens,duration_ms AS latency_ms,status,
       reason AS failover_reason FROM activity_events WHERE category='gateway' AND event_type='attempt'""",
)


def migrate_activity(db):
    for sql in ACTIVITY_TABLES:
        db.execute(sql)
    queries = (
        ("vault_events", "vault"), ("integration_events", "integrations"), ("gateway_events", "gateway"),
    )
    terminal = {}
    previous = {}
    for table, source in queries:
        for row in db.execute(f"SELECT * FROM {table} ORDER BY sequence"):
            when = datetime.fromisoformat(row["at_utc"])
            if source == "vault":
                record(db, when, source, row["action"], credential_id=row["credential_id"], provider=row["provider"], legacy=True)
            elif source == "integrations":
                record(db, when, source, row["action"], integration_id=row["tool"], legacy=True)
            else:
                identity, client = row["request_id"], row["client_id"]
                status, provider = row["status"], row["provider"]
                record(db, when, source, "attempt", status=status, client_id=client, request_id=identity,
                       provider=provider, model=row["model"], duration_ms=row["latency_ms"], input_tokens=row["input_tokens"],
                       output_tokens=row["output_tokens"], total_tokens=row["total_tokens"],
                       reason=row["failover_reason"], legacy=True)
                prior = previous.get(identity)
                if prior and prior != provider and row["failover_reason"]:
                    record(db, when, source, "provider_switch", status="completed" if status == "completed" else "unknown",
                           client_id=client, request_id=identity, from_provider=prior, provider=provider,
                           reason=row["failover_reason"], legacy=True)
                previous[identity] = provider
                terminal[identity] = when, status, client, provider
        db.execute(f"DROP TABLE {table}")
    for identity, (when, status, client, provider) in terminal.items():
        record(db, when, "gateway", "request", status=status if status in {"completed", "cancelled"} else "unknown",
               request_id=identity, client_id=client, provider=provider, legacy=True)
    for sql in VIEWS:
        db.execute(sql)
