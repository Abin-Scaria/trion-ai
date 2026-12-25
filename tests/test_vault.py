from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from backend.activity_store import ActivityStore
from backend.api import Settings, create_app
from backend.memory_access import key_path
from backend.storage import SQLiteRepository
from backend.vault import AddCredential, Metadata, ReplaceCredential, Vault, VaultError
from backend.vault_providers import PROVIDERS, Probe, catalog_request, classify, custom_endpoint, retry_delay
from backend.vault_secure import DpapiStore, SecureStorageError
from tests.conftest import restore_legacy_activity
from tests.test_diagnostics import NOW, sample


FAKE = "test-vault-credential-73"
ROOT = "/api/v1/vault"


class DisposableStore:
    def __init__(self):
        self.items = {}
        self.fail = False

    def put(self, slot, secret):
        if self.fail:
            raise SecureStorageError("fixture")
        self.items[slot] = secret

    def get(self, slot):
        return self.items[slot]

    def delete(self, slot):
        self.items.pop(slot, None)

    def purge_orphans(self, active):
        assert self.items.keys() <= active


def test_persistence_scope_priority_and_quota_holds(database_path: Path):
    repo = SQLiteRepository(database_path)
    repo.initialize(NOW, NOW - timedelta(days=14))
    fake = DisposableStore()
    now = NOW
    vault = Vault(repo, fake, lambda: now)

    def add(provider, alias, priority):
        record = vault.add(AddCredential(provider=provider, alias=alias, priority=priority,
                           project="work", quota_group="shared", secret=FAKE), "test-owner-key")
        identity = UUID(record["id"])
        _, _, revision = vault.prepare_probe(identity, True)
        vault.record_probe(identity, revision, Probe("available", "catalog_verified"))
        return identity

    first = add("openai", "First", 10)
    second = add("openai", "Backup", 20)
    other = add("gemini", "Other provider", 20)
    ids = frozenset({first, second, other})
    reopened = Vault(SQLiteRepository(database_path), fake, lambda: now)
    assert reopened.select("openai", None, "WORK", ids) == first
    assert reopened.select("openai", None, None, ids) is None
    assert reopened.select("openai", None, "work", frozenset()) is None
    reopened.edit(first, Metadata(alias="First", project="work", quota_group="shared",
                                  priority=10, enabled=False), "test-owner-key")
    assert reopened.select("openai", None, "work", ids) is None
    assert reopened.select("openai", None, "work", ids, replacement_permitted=True) == second
    _, _, revision = reopened.prepare_probe(second, True)
    reopened.record_probe(second, revision, Probe("rate_limited", "provider_rate_limit", 60))
    assert reopened.select("gemini", None, "work", ids) is None
    with pytest.raises(VaultError, match="cooldown"):
        reopened.prepare_probe(other, True)
    now += timedelta(seconds=61)
    assert reopened.select("gemini", None, "work", ids) == other
    _, _, revision = reopened.prepare_probe(second, True)
    reopened.record_probe(second, revision, Probe("quota_unavailable", "quota_or_billing"))
    assert reopened.replace(second, ReplaceCredential(secret="new-fake-value"))["health"] == "quota_unavailable"
    for enabled in (False, True):
        reopened.edit(second, Metadata(alias="Backup", project="work", quota_group="shared",
                                        priority=20, enabled=enabled), "test-owner-key")
        assert reopened.select("gemini", None, "work", ids) is None
    reopened.delete(second)
    assert "new-fake-value" not in fake.items.values()
    assert ActivityStore(repo).delete(None) > 0
    restarted = Vault(SQLiteRepository(database_path), fake, lambda: now)
    assert restarted.select("gemini", None, "work", ids) is None
    assert FAKE not in str(reopened.list()) + str(reopened.activity())
    with repo.connect() as db:
        assert FAKE not in "\n".join(db.iterdump())


@pytest.mark.parametrize(("status", "retry", "body", "expected"), [
    (200, "", b'{"data":[]}', "available"),
    (200, "", b'{"unknown":[]}', "unknown"),
    (302, "", b'{"data":[]}', "unknown"),
    (401, "", b'{"error":{"message":"private"}}', "invalid"),
    (403, "", b'{"error":{"details":[{"reason":"API_KEY_EXPIRED"}]}}', "expired"),
    (403, "", b'{}', "unknown"),
    (429, "90", b'{}', "rate_limited"),
    (429, "", b'{"error":{"code":"insufficient_quota"}}', "quota_unavailable"),
    (402, "", b'{}', "quota_unavailable"),
    (503, "", b'{}', "unknown"),
])
def test_safe_status_classification(status, retry, body, expected):
    result = classify(PROVIDERS["openai"], status, retry, body)
    assert result.state == expected and "private" not in result.reason
    if expected == "rate_limited":
        assert result.retry_seconds == 90


def test_rate_limit_respects_long_and_date_retry_after():
    from email.utils import format_datetime

    assert retry_delay("100000", NOW) == 100000
    assert retry_delay(format_datetime(NOW + timedelta(minutes=5), usegmt=True), NOW) == 300


def test_owner_access_crud_redaction_and_network_failure(database_path, monkeypatch):
    fake = DisposableStore()
    received = []

    def probe(provider, secret):
        received.append((provider.id, secret))
        raise OSError(FAKE)

    monkeypatch.setattr("backend.vault_api.catalog_request", probe)
    app = create_app(Settings(database_path=database_path, disk_volume="C:\\"), collect=lambda: (sample(), []), clock=lambda: NOW)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        app.state.vault.store = fake
        headers = {"X-TRION-Memory-Key": key_path(database_path).read_text().strip()}
        body = {"alias": "Lab", "provider": "openai", "secret": FAKE}
        assert client.get(ROOT + "/providers").status_code == 403
        assert client.post(ROOT + "/credentials", json=body, headers={**headers, "Origin": "https://elsewhere.example"}).status_code == 403
        fail = client.post(ROOT + "/credentials", json={**body, "alias": FAKE}, headers=headers)
        assert fail.status_code == 422 and FAKE not in fail.text
        response = client.post(ROOT + "/credentials", json=body, headers=headers)
        assert response.status_code == 201 and FAKE not in response.text
        path = ROOT + "/credentials/" + response.json()["id"]
        assert client.post(path + "/validate", json={"confirmed": False}, headers=headers).status_code == 403
        assert received == []
        checked = client.post(path + "/validate", json={"confirmed": True}, headers=headers)
        assert checked.status_code == 200 and checked.json()["health"] == "network_unavailable"
        assert received == [("openai", FAKE)] and FAKE not in checked.text
        fake.fail = True
        failure = client.put(path + "/secret", json={"secret": "never-persist-this"}, headers=headers)
        assert failure.status_code == 503 and "never-persist-this" not in failure.text
        assert list(fake.items.values()) == [FAKE]
        assert client.request("DELETE", path, json={"confirmed": False}, headers=headers).status_code == 422
        assert client.request("DELETE", path, json={"confirmed": True}, headers=headers).status_code == 200
        assert fake.items == {} and client.get(ROOT + "/credentials", headers=headers).json() == []
        activity = client.get(ROOT + "/activity", headers=headers)
        assert activity.headers["cache-control"] == "no-store" and FAKE not in activity.text


def test_windows_dpapi_disposable_roundtrip(database_path):
    slot = uuid4()
    folder = database_path.with_suffix(".vault")
    store = DpapiStore(folder)
    store.put(slot, FAKE)
    encrypted = list(folder.glob("*.dpapi"))
    assert len(encrypted) == 1 and FAKE.encode() not in encrypted[0].read_bytes()
    reopened = DpapiStore(folder)
    assert reopened.get(slot) == FAKE
    other = uuid4()
    encrypted[0].rename(folder / (other.hex + ".dpapi"))
    with pytest.raises(SecureStorageError):
        reopened.get(other)
    (folder / (other.hex + ".dpapi")).rename(encrypted[0])
    reopened.delete(slot)
    assert not encrypted[0].exists()


def test_v3_migration_keeps_archive_tables_unchanged(database_path):
    repo = SQLiteRepository(database_path)
    initialize = lambda: repo.initialize(NOW, NOW - timedelta(days=14))
    initialize()
    with repo.connect() as db:
        restore_legacy_activity(db)
        for table in ("gateway_client_seen", "integrations", "integration_events",
                      "vault_credentials", "vault_events", "vault_cleanup", "vault_holds",
                      "gateway_settings", "gateway_clients", "gateway_events", "gateway_ledger"):
            db.execute(f"DROP TABLE {table}")
        db.execute("PRAGMA user_version=3")
        db.execute("UPDATE memory_settings SET retention_days=31")
        archived = list(db.iterdump())
    initialize()
    with repo.connect() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 7
        assert set(archived) <= set(db.iterdump())
        assert db.execute("SELECT count(*) FROM vault_credentials").fetchone()[0] == 0


@pytest.mark.parametrize(("provider_id", "host", "path", "expected_auth"), [
    ("openai", "api.openai.com", "/v1/models", {"Authorization": "Bearer " + FAKE}),
    ("nvidia", "integrate.api.nvidia.com", "/v1/models", {"Authorization": "Bearer " + FAKE}),
    ("gemini", "generativelanguage.googleapis.com", "/v1beta/models", {"x-goog-api-key": FAKE}),
    ("ollama", "127.0.0.1", "/api/tags", {}),
])
def test_catalog_transport_is_fixed_and_does_not_follow_redirect(monkeypatch, provider_id, host, path, expected_auth):
    requests = []

    class Redirect:
        status = 302

        def getheader(self, name, default):
            return default

        def read(self, limit):
            assert limit == 65_537
            return b""

    class FakeConnection:
        sock = None

        def __init__(self, target, port=None, *, timeout):
            assert target == host and timeout == 5
            assert port == (11434 if provider_id == "ollama" else None)

        def connect(self):
            pass

        def request(self, method, endpoint, headers):
            requests.append((method, endpoint, headers))

        def getresponse(self):
            return Redirect()

        def close(self):
            pass

    monkeypatch.setattr("backend.vault_providers.http.client.HTTPSConnection", FakeConnection)
    monkeypatch.setattr("backend.vault_providers.http.client.HTTPConnection", FakeConnection)
    status, _, _ = catalog_request(PROVIDERS[provider_id], FAKE if expected_auth else None)
    assert status == 302
    assert requests == [("GET", path, {"Accept": "application/json", "Accept-Encoding": "identity", **expected_auth})]


@pytest.mark.parametrize("endpoint", ["http://example.com", "https://127.0.0.1", "https://service.internal",
                                     "https://example.com/v1?token=secret", "https://owner@example.com"])
def test_custom_endpoint_rejects_private_or_secret_bearing_forms(endpoint):
    with pytest.raises(ValueError):
        custom_endpoint(endpoint)
