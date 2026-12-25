INTEGRATION_TABLES = (
    """CREATE TABLE gateway_client_seen (
        client_id TEXT PRIMARY KEY REFERENCES gateway_clients(id) ON DELETE CASCADE,
        last_utc TEXT NOT NULL, models_utc TEXT)""",
    """CREATE TABLE integrations (
        tool TEXT PRIMARY KEY, client_id TEXT, token_slot TEXT, backup_slot TEXT, config_name TEXT,
        original_sha TEXT, applied_sha TEXT, created_utc TEXT NOT NULL, status TEXT NOT NULL,
        default_model INTEGER NOT NULL DEFAULT 0, verified_utc TEXT
    )""",
    """CREATE TABLE integration_events (
        sequence INTEGER PRIMARY KEY, tool TEXT NOT NULL, action TEXT NOT NULL, at_utc TEXT NOT NULL
    )""",
)
