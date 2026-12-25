import shutil
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest

from backend.gateway_schema import GATEWAY_TABLES
from backend.integration_schema import INTEGRATION_TABLES
from backend.vault_schema import VAULT_TABLES


def restore_legacy_activity(db) -> None:
    for view in ("vault_events", "gateway_events", "integration_events"):
        db.execute(f"DROP VIEW {view}")
    for statement in (*GATEWAY_TABLES, *INTEGRATION_TABLES, *VAULT_TABLES):
        if statement.split()[2] in {"vault_events", "gateway_events", "integration_events"}:
            db.execute(statement)
    db.execute("DROP TABLE activity_events")
    db.execute("DROP TABLE activity_settings")


@pytest.fixture
def database_path() -> Iterator[Path]:
    # Inherit the workspace ACL so the unelevated Windows sandbox can use the directory.
    directory = Path(__file__).resolve().parents[1] / "data" / f"test-{uuid4().hex}"
    directory.mkdir(parents=True)
    try:
        yield directory / "telemetry.sqlite3"
    finally:
        shutil.rmtree(directory)
