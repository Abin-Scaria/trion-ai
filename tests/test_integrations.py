import asyncio
import hashlib
import json
import socket
import stat
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.api import Settings, create_app
from backend.gateway_api import Runtime
from backend.gateway_models import GatewayError
from backend.integration_config import DEFAULT_MODEL, Document, provider
from backend.integration_files import atomic_write, read_file
from backend.integration_registry import Discovery
from backend.integration_service import Integrations, probe_gateway
from backend.memory_access import key_path
from tests.conftest import restore_legacy_activity
from tests.test_diagnostics import NOW, sample
from tests.test_gateway import BODY, build, local_success

SECRET = "fixture-unrelated-secret"
BEFORE = (b'{\r\n  // owner comment\r\n  "providers": {"other": {"settings": {"apiKey": "'
          + SECRET.encode() + b'"}},},\r\n  "model": "other/current",\r\n  "theme": "private",\r\n}\r\n')


def fixture_profile(path: Path, version="2.2.1"):
    home = path.parent / "Disposable profile with spaces"
    roaming = home / "Roaming"
    npm = roaming / "npm"
    package = npm / "node_modules" / "@opencode" / "cli"
    (package / "bin").mkdir(parents=True)
    (npm / "opencode.cmd").touch()
    (package / "bin" / "opencode.exe").touch()
    (package / "package.json").write_text(json.dumps({"name": "@opencode/cli", "version": version}), encoding="utf-8")
    config = home / ".config" / "opencode" / "opencode.jsonc"
    config.parent.mkdir(parents=True)
    config.write_bytes(BEFORE)
    cline = home / ".vscode" / "extensions" / "saoudrizwan.claude-dev-4.1.26"
    cline.mkdir(parents=True)
    return Discovery(home, roaming, home / "Local", {}), config


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_jsonc_preview_preserves_comments_settings_and_format():
    entry = provider("http://127.0.0.1:8765/v1", "C:/Private profiles/fixture.token")
    after = Document.read(BEFORE).patch(entry, True)
    current = Document.read(after).data
    original = Document.read(BEFORE).data
    assert current.pop("model") == DEFAULT_MODEL
    original.pop("model")
    assert current["providers"].pop("trion") == entry
    assert current == original
    assert b"// owner comment\r\n" in after and b'"theme": "private",\r\n' in after
    assert Document.read(Document.read(None).patch(entry, False)).data == {"providers": {"trion": entry}}


@pytest.mark.parametrize("data", [b'{"duplicate":1,"duplicate":2}', b'{"broken":', b'[]', b'{"n":NaN}', b'{,}'])
def test_jsonc_rejects_malformed_data(data):
    with pytest.raises(GatewayError, match="malformed"):
        Document.read(data)


def test_detection_missing_version_and_precedence(database_path):
    discovery, config = fixture_profile(database_path, version="9.9.9")
    results = discovery.detect()
    assert results["opencode"].installed and results["opencode"].state == "version_unsupported"
    assert results["cline"].version == "4.1.26" and results["cline"].state == "manual_setup_required"
    assert not results["aider"].installed
    assert discovery.config()[0] == config
    override = config.with_name("opencode.json")
    override.write_text("{}", encoding="utf-8")
    with pytest.raises(GatewayError, match="Multiple"):
        discovery.config()
    discovery.env["OPENCODE_CONFIG"] = "external.json"
    with pytest.raises(GatewayError, match="override"):
        discovery.config()


def test_files_reject_traversal_hardlinks_and_stale_replacements(database_path, monkeypatch):
    destination = database_path.parent / "config.jsonc"
    atomic_write(destination, b"{}", None)
    assert read_file(destination) == b"{}"
    with pytest.raises(GatewayError, match="safely"):
        read_file(destination.parent / ".." / destination.name)
    with pytest.raises(GatewayError, match="changed"):
        atomic_write(destination, b'{"new":true}', b"invalid expected")
    real = Path.lstat
    monkeypatch.setattr(Path, "lstat", lambda path: SimpleNamespace(
        st_mode=stat.S_IFREG, st_nlink=2, st_file_attributes=0) if path == destination else real(path))
    with pytest.raises(GatewayError, match="safely"):
        read_file(destination)


def test_opencode_connect_verify_complete_and_restore(database_path):
    async def run():
        discovery, path = fixture_profile(database_path)
        runtime = Runtime(build(database_path, local_success), free_port())
        service = Integrations(runtime, discovery)
        await runtime.start()
        try:
            review = service.preview("opencode", "connect", True)
            assert path.read_bytes() == BEFORE and SECRET not in repr(review)
            with pytest.raises(GatewayError, match="approval"):
                await service.apply(UUID(review["id"]), False)
            assert (await service.apply(UUID(review["id"]), True))["state"] == "connection_verified"
            with pytest.raises(GatewayError, match="new configuration preview"):
                await service.apply(UUID(review["id"]), True)
            with pytest.raises(GatewayError, match="existing"):
                service.preview("opencode", "connect", False)
            data = Document.read(path.read_bytes()).data
            assert data["model"] == DEFAULT_MODEL and data["theme"] == "private"
            settings = data["providers"]["trion"]["settings"]
            assert settings["baseURL"] == service.endpoint and settings["apiKey"].startswith("{file:")
            row = service.row("opencode")
            token = service.token_file(UUID(row["token_slot"])).read_text(encoding="ascii")
            assert token not in repr(service.status()) and token not in path.read_text(encoding="utf-8")
            assert (service.private / (UUID(row["backup_slot"]).hex + ".dpapi")).is_file()
            assert SECRET.encode() not in (service.private / (UUID(row["backup_slot"]).hex + ".dpapi")).read_bytes()
            assert row["last_utc"] is not None
            assert (await service.verify("opencode"))["state"] == "connection_verified"
            assert await asyncio.to_thread(probe_gateway, runtime.port, "invalid") == "authentication_failed"
            async with httpx.AsyncClient(base_url=service.endpoint, trust_env=False,
                                          headers={"Authorization": "Bearer " + token}) as external:
                result = await external.post("chat/completions", json=BODY)
                assert result.status_code == 200 and result.json()["model"] == "trion-auto"
                assert (await external.get(f"http://127.0.0.1:{runtime.port}/api/v1/integrations")).status_code == 404
            restore = service.preview("opencode", "restore", False)
            assert (await service.apply(UUID(restore["id"]), True))["state"] == "disconnected"
            assert path.read_bytes() == BEFORE and not service.token_file(UUID(row["token_slot"])).exists()
            assert await asyncio.to_thread(probe_gateway, runtime.port, token) == "authentication_failed"
        finally:
            await runtime.close()
        assert not runtime.running

    asyncio.run(run())


def test_failed_verification_rolls_back_and_blocks_after_external_edits(database_path, monkeypatch):
    async def run():
        discovery, path = fixture_profile(database_path)
        runtime = Runtime(build(database_path, local_success), free_port())
        service = Integrations(runtime, discovery)
        await runtime.start()
        original_check = service.health_check
        try:
            result = iter(["connection_verified", "model_unavailable"])
            async def fail(_token):
                return next(result)
            monkeypatch.setattr(service, "health_check", fail)
            preview = service.preview("opencode", "connect", True)
            with pytest.raises(GatewayError, match="could not be verified"):
                await service.apply(UUID(preview["id"]), True)
            assert path.read_bytes() == BEFORE and service.gateway.store.clients() == []
            assert service.row("opencode")["status"] == "disconnected"
            monkeypatch.setattr(service, "health_check", original_check)
            prior_plan = service.preview("opencode", "connect", False)
            unapproved = BEFORE.replace(b'"private"', b'"unrelated edit"')
            path.write_bytes(unapproved)
            with pytest.raises(GatewayError, match="changed"):
                await service.apply(UUID(prior_plan["id"]), True)
            assert path.read_bytes() == unapproved
            newer = service.preview("opencode", "connect", False)
            await service.apply(UUID(newer["id"]), True)
            external = path.read_bytes().replace(b'"unrelated edit"', b'"latest"')
            path.write_bytes(external)
            assert (await service.verify("opencode"))["state"] == "configuration_changed_externally"
            with pytest.raises(GatewayError, match="unchanged"):
                service.preview("opencode", "restore", False)
            disconnect = service.preview("opencode", "disconnect", False)
            assert (await service.apply(UUID(disconnect["id"]), True))["state"] == "configuration_changed_externally"
            assert external == path.read_bytes() and service.gateway.store.clients() == []
        finally:
            await runtime.close()

    asyncio.run(run())


def test_owner_api_manual_clients_and_additive_migration(database_path):
    discovery, path = fixture_profile(database_path)
    config_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    gateway = build(database_path, local_success)
    with gateway.store.repository.connect() as db:
        restore_legacy_activity(db)
        for table in ("gateway_client_seen", "integrations", "integration_events"):
            db.execute(f"DROP TABLE {table}")
        db.execute("PRAGMA user_version=5")
    app = create_app(Settings(database_path=database_path, disk_volume="C:\\"), collect=lambda: (sample(), []), clock=lambda: NOW)
    with TestClient(app, base_url="http://127.0.0.1") as web:
        app.state.gateway.port = free_port()
        app.state.integrations.discovery = discovery
        prefix = "/api/v1/integrations"
        headers = {"X-TRION-Memory-Key": key_path(database_path).read_text().strip()}
        assert web.get(prefix).status_code == 403
        assert web.post(prefix + "/refresh", json={}, headers={**headers, "Origin": "https://untrusted.example"}).status_code == 403
        assert web.post(prefix + "/cline/manual", json={"approved": False}, headers=headers).status_code == 403
        assert web.post(prefix + "/claude/manual", json={"approved": True}, headers=headers).status_code == 422
        assert web.post("/api/v1/gateway/start", json={}, headers=headers).status_code == 200
        manual = web.post(prefix + "/cline/manual", json={"approved": True}, headers=headers)
        assert manual.status_code == 201 and manual.headers["cache-control"] == "no-store"
        token = manual.json()["token"]
        assert web.post(prefix + "/cline/verify", json={}, headers=headers).json()["state"] == "configured"
        assert probe_gateway(app.state.gateway.port, token) == "connection_verified"
        assert web.post(prefix + "/cline/verify", json={}, headers=headers).json()["state"] == "connection_verified"
        status = web.get(prefix, headers=headers)
        assert SECRET not in status.text and token not in status.text
        cline = next(row for row in status.json()["tools"] if row["id"] == "cline")
        assert cline["last_authenticated_utc"] is not None
        assert hashlib.sha256(path.read_bytes()).hexdigest() == config_hash
    with gateway.store.repository.connect() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 7
        assert token not in "\n".join(db.iterdump())
