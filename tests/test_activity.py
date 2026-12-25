from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.activity_events import FutureEvent, record
from backend.activity_store import ActivityStore, Filters, csv_value
from backend.api import Settings, create_app
from backend.gateway_models import GatewayError, Target
from backend.gateway_store import GatewayStore
from backend.memory_access import key_path
from backend.storage import SQLiteRepository
from tests.conftest import restore_legacy_activity
from tests.test_diagnostics import NOW, sample

ROOT = "/api/v1/activity"


def initialized(path):
    repo = SQLiteRepository(path)
    repo.initialize(NOW, NOW - timedelta(days=14))
    return repo


def test_migrate_legacy_events_and_safe_model(database_path):
    repo = initialized(database_path)
    identity, client = uuid4().hex, uuid4().hex
    with repo.connect() as db:
        restore_legacy_activity(db)
        db.execute("PRAGMA user_version=6")
        db.execute("INSERT INTO gateway_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (1, identity, NOW.isoformat(), client, "openai", "sk-test-secret", "alias-secret", None, None, None,
                    33, "provider_rate_limit", None))
        db.execute("INSERT INTO gateway_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (2, identity, NOW.isoformat(), client, "ollama", "fixture:small", "alias-secret", 5, 5, 10,
                    10, "completed", "provider_rate_limit"))
        db.execute("INSERT INTO vault_events VALUES(1,?,?,?,?)", (str(uuid4()), "openai", "added", NOW.isoformat()))
        db.execute("INSERT INTO integration_events VALUES(1,?,?,?)", ("opencode", "tool_detected", NOW.isoformat()))
    repo.initialize(NOW, NOW - timedelta(days=14))
    repo.initialize(NOW, NOW - timedelta(days=14))
    store = ActivityStore(repo)
    recent = store.list(Filters(), NOW)["events"]
    assert len(recent) == 6 and all(item["legacy"] for item in recent)
    assert "secret" not in str(recent)
    assert len({row["sequence"] for row in recent}) == 6
    summary = store.analytics(Filters(), NOW)
    assert summary["requests"]["events"] == 1 and summary["requests"]["completed"] == 1
    assert summary["usage"]["total_tokens"] == 10 and summary["usage"]["unknown_attempts"] == 2
    assert summary["latency"]["average_ms"] is None
    with repo.connect() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 7
        assert db.execute("SELECT count(*) FROM gateway_events").fetchone()[0] == 2


def test_request_accounting_switches_tokens_and_unknown(database_path):
    repo = initialized(database_path)
    identity = uuid4().hex
    gateway = GatewayStore(repo)
    client = gateway.issue("Private client text", NOW)["id"]
    with repo.connect() as db:
        db.execute("""INSERT INTO integrations
            (tool,client_id,created_utc,status) VALUES('opencode',?,?,'configured')""", (client,NOW.isoformat()))
        record(db, NOW, "gateway", "attempt", status="provider_rate_limit", client_id=client, request_id=identity,
               provider="openai", model="fixture/model", total_tokens=7, dispatched=True)
        record(db, NOW, "gateway", "attempt", status="completed", client_id=client, request_id=identity,
               provider="ollama", model="fixture/model", total_tokens=5, input_tokens=2, dispatched=True)
        record(db, NOW, "gateway", "provider_switch", status="completed", client_id=client, request_id=identity,
               from_provider="openai", provider="ollama", reason="provider_rate_limit", policy="fallback_allowed",
               compatibility="compatible", dispatched=True)
        record(db, NOW, "gateway", "request", status="completed", client_id=client, request_id=identity, duration_ms=90)
        record(db, NOW, "gateway", "request", status="cancelled", client_id=client, request_id=uuid4().hex, duration_ms=10)
        record(db, NOW, "gateway", "request", status="failed", client_id=client, request_id=uuid4().hex, duration_ms=80)
        record(db, NOW, "assistant", FutureEvent.LIVE_SESSION_STARTED.value)
    store = ActivityStore(repo)
    result = store.analytics(Filters(), NOW)
    assert result["requests"] == dict(events=3, completed=1, failed=1, cancelled=1, unknown=0)
    assert result["usage"]["routing_attempts"] == result["usage"]["upstream_attempts"] == 2
    assert result["usage"]["total_tokens"] == 12 and result["usage"]["input_tokens"] == 2
    assert result["usage"]["output_tokens"] is None
    assert result["latency"]["median_ms"] == 80 and result["latency"]["p95_ms"] == 90
    assert result["provider_switches"] == 1 and result["usage"]["rate_limits"] == 1
    assert result["estimated_cost_cents"] is None and not result["pricing_available"]
    assert result["clients"][0]["integration_id"] == "opencode"
    assert "Private client text" not in str(result)
    filtered = store.analytics(Filters(provider="ollama"), NOW)
    assert filtered["requests"]["events"] == 1
    assert filtered["series"][0]["requests"] == filtered["clients"][0]["requests"] == 1
    assert not store.list(Filters(category="assistant"), NOW)["events"]


def test_pagination_order_search_and_incremental_watermark(database_path):
    repo = initialized(database_path)
    with repo.connect() as db:
        for n in range(8):
            record(db, NOW - timedelta(seconds=n // 2), "vault", "added", provider="openai")
        record(db, NOW, "security", "client_created")
        record(db, NOW - timedelta(days=2), "vault", "deleted")
    store = ActivityStore(repo)
    filters = Filters(category="vault", provider="openai", q="added")
    page = store.list(filters, NOW, 3)
    from backend.activity_store import Cursor
    following = store.list(filters, NOW, 3, Cursor.model_validate(page["cursor"]))
    assert len(page["events"]) == len(following["events"]) == 3
    assert {e["sequence"] for e in page["events"]}.isdisjoint(e["sequence"] for e in following["events"])
    with repo.connect() as db:
        record(db, NOW, "vault", "added", provider="openai")
    delta = store.list(filters, NOW, after=page["watermark"])
    assert len(delta["events"]) == 1
    assert not store.list(filters, NOW, after=delta["watermark"])["events"]
    assert len(store.list(Filters(period="7d", category="vault", q="deleted"), NOW)["events"]) == 1
    assert not store.list(Filters(category="vault", q="deleted"), NOW)["events"]


def test_owner_api_csv_retention_and_deletion_preserve_enforcement(database_path):
    app = create_app(Settings(database_path=database_path, disk_volume="C:\\"), collect=lambda: (sample(), []), clock=lambda: NOW)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        owner = {"X-TRION-Memory-Key": key_path(database_path).read_text().strip()}
        for path in ("/events", "/analytics", "/export"):
            assert client.get(ROOT + path).status_code == 403
            assert client.get(ROOT + path, headers={**owner, "Origin": "https://foreign.invalid"}).status_code == 403
        assert client.get(ROOT + "/events?limit=150", headers=owner).status_code == 422
        assert client.get(ROOT + "/events?period=custom", headers=owner).status_code == 422
        store = app.state.activity
        gateway = app.state.gateway.gateway.store
        target = Target(provider="ollama", day_requests=1)
        gateway.reserve(target, NOW, 100, 0)
        cred = gateway.issue("Fixture", NOW)
        with store.repository.connect() as db:
            db.execute("INSERT INTO vault_holds VALUES('provider:openai',1,NULL)")
            record(db, NOW - timedelta(days=5), "vault", "added", provider="openai")
        assert client.get(ROOT + "/events?limit=1", headers=owner).json()["events"]
        assert client.get(ROOT + "/analytics?period=7d", headers=owner).json()["holds"][0]["quota_reported"]
        exported = client.get(ROOT + "/export?format=csv&period=7d", headers=owner)
        assert exported.status_code == 200 and "trion-activity.csv" in exported.headers["content-disposition"]
        assert cred["token"] not in exported.text
        assert isinstance(client.get(ROOT + "/export?format=json", headers=owner).json()["events"], list)
        assert csv_value("=cmd") == "'=cmd" and csv_value(" +sum") == "' +sum"
        assert client.post(ROOT + "/delete", json={"confirm": "CLEAR ACTIVITY"}).status_code == 403
        assert client.post(ROOT + "/delete", headers=owner, json={"confirm": "DELETE SELECTED"}).status_code == 422
        assert client.put(ROOT + "/retention", headers=owner, json={"days": 2, "confirm": "CHANGE RETENTION"}).status_code == 200
        found = client.get(ROOT + "/events?period=7d", headers=owner).json()["events"]
        assert all(item["event_type"] != "added" for item in found)
        assert client.post(ROOT + "/delete", headers=owner, json={"confirm": "DELETE SELECTED", "ids": [found[0]["sequence"]]}).json()["deleted"] == 1
        assert client.post(ROOT + "/delete", headers=owner, json={"confirm": "CLEAR ACTIVITY"}).status_code == 200
        after_clear = client.get(ROOT + "/events", headers=owner).json()
        assert after_clear["events"] == [] and after_clear["history_revision"] == 3
        with pytest.raises(GatewayError, match="configured"):
            gateway.reserve(target, NOW, 100, 0)
        assert gateway.authenticate(cred["token"]) == cred["id"]
        assert client.get(ROOT + "/analytics", headers=owner).json()["holds"][0]["quota_reported"]
