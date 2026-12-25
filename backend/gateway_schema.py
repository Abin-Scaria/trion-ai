GATEWAY_TABLES = (
    "CREATE TABLE gateway_settings (singleton INTEGER PRIMARY KEY CHECK(singleton=1), policy TEXT NOT NULL)",
    """CREATE TABLE gateway_clients (
        id TEXT PRIMARY KEY, label TEXT NOT NULL, digest TEXT NOT NULL UNIQUE, created_utc TEXT NOT NULL
    )""",
    """CREATE TABLE gateway_events (
        sequence INTEGER PRIMARY KEY, request_id TEXT NOT NULL, at_utc TEXT NOT NULL, client_id TEXT NOT NULL,
        provider TEXT, model TEXT, credential_alias TEXT, input_tokens INTEGER, output_tokens INTEGER,
        total_tokens INTEGER, latency_ms INTEGER NOT NULL, status TEXT NOT NULL, failover_reason TEXT
    )""",
    """CREATE TABLE gateway_ledger (
        provider TEXT NOT NULL, utc_day TEXT NOT NULL, requests INTEGER NOT NULL, reserved_tokens INTEGER NOT NULL,
        reserved_cents INTEGER NOT NULL, PRIMARY KEY(provider,utc_day)
    )""",
)
