VAULT_TABLES = (
    """CREATE TABLE vault_credentials (
        id TEXT PRIMARY KEY, provider TEXT NOT NULL, alias TEXT NOT NULL,
        account TEXT, project TEXT, quota_group TEXT, endpoint TEXT,
        priority INTEGER NOT NULL, enabled INTEGER NOT NULL,
        slot TEXT, created_utc TEXT NOT NULL, updated_utc TEXT NOT NULL,
        health TEXT NOT NULL, reason TEXT, checked_utc TEXT, cooldown_utc TEXT,
        revision INTEGER NOT NULL DEFAULT 0
    )""",
    """CREATE TABLE vault_events (
        sequence INTEGER PRIMARY KEY, credential_id TEXT NOT NULL,
        provider TEXT NOT NULL, action TEXT NOT NULL, at_utc TEXT NOT NULL
    )""",
    "CREATE TABLE vault_cleanup (slot TEXT PRIMARY KEY)",
    """CREATE TABLE vault_holds (
        scope TEXT PRIMARY KEY, quota INTEGER NOT NULL DEFAULT 0, cooldown_utc TEXT
    )""",
)
