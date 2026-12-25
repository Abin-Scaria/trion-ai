import asyncio
import json
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.api import Settings, create_app
from backend.gateway_adapters import Adapter, local_name
from backend.gateway_api import Runtime, client_app
from backend.gateway_models import Chat, GatewayError, Policy, Target
from backend.gateway_service import Gateway
from backend.gateway_store import GatewayStore
from backend.gateway_transport import ConnectFailed, Upstream, connect
from backend.memory_access import key_path
from backend.storage import SQLiteRepository
from backend.vault import AddCredential, Vault
from backend.vault_providers import Probe
from tests.conftest import restore_legacy_activity
from tests.test_diagnostics import NOW, sample
from tests.test_vault import DisposableStore

FAKE_KEY = "fake-upstream-token-from-test"
BODY = {"model": "trion-auto", "messages": [{"role": "user", "content": "disposable prompt"}]}
PORT = 8765
MODEL = "local-test:small"
CATALOG = {"models": [{"name": MODEL, "digest": "a" * 64}]}
DETAIL = {"model_info": {"general.architecture": "llama", "general.parameter_count": 2000,
                        "llama.context_length": 8192}, "capabilities": ["completion", "tools"]}
USAGE = {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}
COMPLETION = {"choices": [{"index": 0, "message": {"role": "assistant", "content": "Fixture response"},
                           "finish_reason": "stop"}], "usage": USAGE,
              "headers": {"Authorization": FAKE_KEY}, "system_fingerprint": "upstream-private"}


async def chunks(*values: bytes) -> AsyncIterator[bytes]:
    for value in values:
        yield value


def json_reply(body, status=200, **headers):
    return Upstream(status, headers, chunks(json.dumps(body).encode()))


def frame(**fields):
    return b"data: " + json.dumps(fields).encode() + b"\n\n"


def build(path: Path, transport, *, paid_bound=None, monotonic=None) -> Gateway:
    repository = SQLiteRepository(path)
    repository.initialize(NOW, NOW - timedelta(days=14))
    vault = Vault(repository, DisposableStore(), lambda: NOW)
    return Gateway(GatewayStore(repository), vault, lambda: NOW, lambda name: Adapter(name, transport),
                   verified_quote=paid_bound, **({"monotonic": monotonic} if monotonic else {}))


def authorize_route(gateway, provider, alias, group="Lab group", paid=False):
    row = gateway.vault.add(AddCredential(provider=provider, alias=alias, secret=FAKE_KEY,
                                           quota_group=group, project="Lab"), "fake-owner")
    identity = UUID(row["id"])
    _, _, revision = gateway.vault.prepare_probe(identity, True)
    gateway.vault.record_probe(identity, revision, Probe("available", "catalog_verified"))
    return Target(provider=provider, model="test-model", credential_id=identity, remote_consent=True,
                  project="Lab", paid_opt_in=paid, day_cents=1 if paid else 0, month_cents=2 if paid else 0)


def client(gateway):
    credential = gateway.store.issue("Disposable client", NOW)
    return (credential, TestClient(client_app(gateway, PORT), client=("127.0.0.1", 57000),
                                   base_url="http://127.0.0.1:8765",
                                   headers={"Authorization": "Bearer " + credential["token"]}))


@asynccontextmanager
async def local_success(host, port, local, path, method, payload, secret, *, streaming):
    assert (host, port, local, secret) == ("127.0.0.1", 11434, True, None)
    if path == "/api/tags":
        assert method == "GET"
        yield json_reply(CATALOG)
    elif path == "/api/show":
        assert method == "POST" and payload == {"model": MODEL}
        yield json_reply(DETAIL)
    else:
        assert path == "/v1/chat/completions" and payload["model"] == MODEL
        yield json_reply(COMPLETION)


def test_public_client_auth_multiturn_usage_and_revocation(database_path):
    gateway = build(database_path, local_success)
    key, api = client(gateway)
    with api:
        assert api.get("/v1/models", headers={"Authorization": "Bearer invalid"}).status_code == 401
        assert api.get("/v1/models", headers={"Origin": "http://127.0.0.1:5173"}).status_code == 403
        assert api.get("/v1/models", headers={"Host": "example.invalid"}).status_code == 403
        models = api.get("/v1/models")
        assert models.json()["data"][0]["id"] == "trion-auto"
        messages = BODY["messages"] + [{"role": "assistant", "content": "prior turn"},
                                      {"role": "user", "content": [{"type": "text", "text": "follow-up"}]}]
        response = api.post("/v1/chat/completions", json={**BODY, "messages": messages})
        assert response.status_code == 200 and response.json()["usage"] == USAGE
        assert FAKE_KEY not in response.text and "upstream-private" not in response.text
        events = gateway.store.recent()
        assert events[0]["total_tokens"] == 10 and events[0]["input_tokens"] == 7
        assert "disposable prompt" not in str(events)
        assert key["token"] not in str(gateway.store.clients())
        gateway.store.revoke(UUID(key["id"]))
        assert api.get("/v1/models").status_code == 401


def test_strict_budget_rejects_cloud_before_network_and_preserves_ledger(database_path):
    @asynccontextmanager
    async def never(*args, **kwargs):
        pytest.fail("Unexpected provider connection")
        yield

    gateway = build(database_path, never)
    remote = authorize_route(gateway, "openai", "Lab")
    gateway.store.update(Policy(targets=[remote]))
    _, api = client(gateway)
    with api:
        assert api.post("/v1/chat/completions", json=BODY).json()["error"]["code"] == "billing_unverified"
        assert api.post("/v1/chat/completions", json={**BODY, "url": "https://private.example"}).status_code == 400
        assert api.post("/v1/chat/completions", content=b" " * 256_001,
                        headers={"Content-Type": "application/json"}).status_code == 413
    gateway.verified_quote = lambda target, context: 1
    paid = authorize_route(gateway, "openai", "Paid", paid=True)
    with pytest.raises(GatewayError, match="verified cost"):
        gateway.authorize_cost(paid, Policy(), 800)
    gateway.store.reserve(paid, NOW, 800, 1)
    with pytest.raises(GatewayError, match="configured"):
        GatewayStore(gateway.store.repository).reserve(paid, NOW, 800, 1)
    gateway.store.reserve(paid, NOW + timedelta(days=1), 800, 1)
    with pytest.raises(GatewayError, match="configured"):
        GatewayStore(gateway.store.repository).reserve(paid, NOW + timedelta(days=2), 800, 1)
    gateway.store.update(Policy(free_only=False, targets=[paid]))
    _, budget_client = client(gateway)
    with budget_client:
        response = budget_client.post("/v1/chat/completions", json=BODY)
        assert response.status_code == 429 and response.json()["error"]["code"] == "budget_limit"


@pytest.mark.parametrize(("rejection", "reason"), [
    (401, "provider_authentication"), (429, "provider_rate_limit"), (403, "provider_permission"),
])
def test_explicit_rejection_falls_back_once(database_path, rejection, reason):
    outbound = []

    @asynccontextmanager
    async def transport(host, port, local, path, method, payload, secret, *, streaming):
        if local:
            async with local_success(host, port, local, path, method, payload, secret, streaming=streaming) as value:
                yield value
        else:
            assert host == "integrate.api.nvidia.com" and secret == FAKE_KEY
            outbound.append(path)
            if path == "/v1/models":
                yield json_reply({"data": [{"id": "test-model", "context_length": 8192, "capabilities": ["streaming"]}]})
            else:
                yield json_reply({"error": {"message": FAKE_KEY}}, rejection, **{"retry-after": "90"})

    now = [0.0]
    gateway = build(database_path, transport, paid_bound=lambda _, __: 0, monotonic=lambda: now[0])
    primary = authorize_route(gateway, "nvidia", "Primary")
    gateway.store.update(Policy(targets=[primary, Target(provider="ollama")]))
    _, api = client(gateway)
    with api:
        assert api.post("/v1/chat/completions", json=BODY).status_code == 200
        assert outbound == ["/v1/models", "/v1/chat/completions"]
        assert gateway.store.recent()[0]["failover_reason"] == reason
        assert api.post("/v1/chat/completions", json=BODY).status_code == 200
        assert len(outbound) == 2
        if rejection == 403:
            now[0] = 100
            assert api.post("/v1/chat/completions", json=BODY).status_code == 200
            assert len(outbound) == 4
        elif rejection == 401:
            assert gateway.vault.list()[0]["health"] == "invalid"


def test_shared_quota_hold_blocks_cross_provider_and_survives_delete(database_path):
    outbound = []

    @asynccontextmanager
    async def transport(host, port, local, path, method, payload, secret, *, streaming):
        outbound.append((host, path))
        if path == "/v1/models":
            yield json_reply({"data": [{"id": "test-model", "context_length": 2048}]})
        else:
            yield json_reply({"error": {"code": "insufficient_quota"}}, 429)

    gateway = build(database_path, transport, paid_bound=lambda _, __: 0)
    primary = authorize_route(gateway, "openai", "Primary")
    backup = authorize_route(gateway, "gemini", "Backup")
    gateway.store.update(Policy(targets=[primary, backup], cross_provider_context=True))
    _, api = client(gateway)
    with api:
        assert api.post("/v1/chat/completions", json=BODY).json()["error"]["code"] == "credential_unavailable"
        assert all(host == "api.openai.com" for host, _ in outbound)
        gateway.store.update(Policy(targets=[]))
        gateway.store.update(Policy(targets=[primary, backup], cross_provider_context=True))
        assert api.post("/v1/chat/completions", json=BODY).json()["error"]["code"] == "credential_unavailable"
        gateway.vault.delete(primary.credential_id)
        gateway.store.update(Policy(targets=[backup]))
        assert api.post("/v1/chat/completions", json=BODY).status_code == 403
        assert len(outbound) == 2


def test_context_requires_explicit_cross_provider_consent(database_path):
    @asynccontextmanager
    async def never(*args, **kwargs):
        pytest.fail("Conversation history was disclosed.")
        yield

    gateway = build(database_path, never, paid_bound=lambda _, __: 0)
    gateway.store.update(Policy(targets=[authorize_route(gateway, "gemini", "Remote")]))
    _, api = client(gateway)
    with api:
        response = api.post("/v1/chat/completions", json={**BODY,
            "messages": BODY["messages"] + [{"role": "assistant", "content": "previous local text"}]})
        assert response.json()["error"]["code"] == "cross_provider_context"


@pytest.mark.parametrize("interrupted", [False, True])
def test_stream_tool_calls_ids_usage_and_partial_interruption(database_path, interrupted):
    outbound = []

    @asynccontextmanager
    async def transport(host, port, local, path, method, payload, secret, *, streaming):
        if path != "/v1/chat/completions":
            async with local_success(host, port, local, path, method, payload, secret, streaming=streaming) as value:
                yield value
        else:
            outbound.append(payload)
            async def stream():
                yield frame(choices=[{"index": 0, "delta": {"role": "assistant", "tool_calls": [
                    {"id": "call_fixture", "index": 0, "type": "function", "function": {"name": "read", "arguments": "{"}}]},
                    "finish_reason": None}])
                if interrupted:
                    raise OSError("simulated lost upstream")
                yield frame(choices=[{"index": 0, "delta": {"tool_calls": [{"index": 0, "function": {"arguments": "}"}}]},
                    "finish_reason": None}])
                yield frame(choices=[{"index": 0, "delta": {}, "finish_reason": "tool_calls"}])
                yield frame(choices=[], usage=USAGE)
                yield b"data: [DONE]\n\n"
            yield Upstream(200, {"content-type": "text/event-stream"}, stream())

    gateway = build(database_path, transport)
    _, api = client(gateway)
    with api:
        response = api.post("/v1/chat/completions", json={**BODY, "stream": True,
            "stream_options": {"include_usage": True},
            "tools": [{"type": "function", "function": {"name": "read", "parameters": {"type": "object"}}}]})
        assert response.status_code == 200
        assert response.text.count("call_fixture") == 1 and len(outbound) == 1
        if interrupted:
            assert "stream_interrupted" in response.text and "[DONE]" not in response.text
        else:
            assert "[DONE]" in response.text and gateway.store.recent()[0]["total_tokens"] == 10


def test_local_model_contract_no_cloud_alias_or_unverified_vision(database_path):
    assert local_name("org/model:tag") and not local_name("model:cloud") and not local_name("https://example.com/model")
    gateway = build(database_path, local_success)
    gateway.store.update(Policy(profile="vision"))
    _, api = client(gateway)
    with api:
        assert api.post("/v1/chat/completions", json=BODY).json()["error"]["code"] == "unsupported_vision"
        wrong = {"role": "user", "content": [{"type": "image_url", "image_url": {"url": "http://127.0.0.1/"}}]}
        assert api.post("/v1/chat/completions", json={**BODY, "messages": [wrong]}).status_code == 400


def test_gateway_owner_routes_and_v4_migration(database_path):
    repository = SQLiteRepository(database_path)
    repository.initialize(NOW, NOW - timedelta(days=14))
    with repository.connect() as db:
        restore_legacy_activity(db)
        for table in ("gateway_client_seen", "integrations", "integration_events",
                      "gateway_settings", "gateway_events", "gateway_clients", "gateway_ledger"):
            db.execute(f"DROP TABLE {table}")
        db.execute("PRAGMA user_version=4")
        db.execute("INSERT INTO vault_holds VALUES ('group:prior',1,NULL)")
    app = create_app(Settings(database_path=database_path, disk_volume="C:\\"), collect=lambda: (sample(), []), clock=lambda: NOW)
    with TestClient(app, base_url="http://127.0.0.1") as web:
        prefix = "/api/v1/gateway"
        headers = {"X-TRION-Memory-Key": key_path(database_path).read_text().strip()}
        assert web.get(prefix).status_code == 403
        assert web.post(prefix + "/clients", json={"label": "Fixture"}, headers={**headers, "Origin": "https://evil.example"}).status_code == 403
        created = web.post(prefix + "/clients", json={"label": "Fixture"}, headers=headers)
        assert created.status_code == 201
        policy = Policy(targets=[Target(provider="gemini", credential_id=UUID(int=1), model="example-model")])
        assert web.put(prefix + "/policy", json=policy.model_dump(mode="json"), headers=headers).status_code == 200
        view = web.get(prefix, headers=headers)
        assert view.json()["running"] is False and created.json()["token"] not in view.text
        assert web.request("DELETE", prefix + "/clients/" + created.json()["id"], json={}, headers=headers).status_code == 200
    with repository.connect() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 7
        assert db.execute("SELECT quota FROM vault_holds WHERE scope='group:prior'").fetchone()[0] == 1


def test_transport_refuses_private_resolution(monkeypatch):
    async def run():
        async def addresses(*args, **kwargs):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443)),
                    (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 443))]
        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", addresses)
        with pytest.raises(OSError, match="No approved"):
            await connect("api.openai.com", 443, False)
        with pytest.raises(ValueError, match="Invalid local"):
            await connect("192.168.0.2", 11434, True)

    asyncio.run(run())


def test_real_loopback_port_conflict_background_and_shutdown(database_path):
    async def run():
        gateway = build(database_path, local_success)
        owner = gateway.store.issue("Loopback fixture", NOW)
        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen(1)
            port = occupied.getsockname()[1]
            runtime = Runtime(gateway, port)
            with pytest.raises(GatewayError, match="port"):
                await runtime.start()
        await runtime.start()
        await runtime.start()
        try:
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=5) as tool:
                headers = {"Authorization": "Bearer " + owner["token"]}
                assert (await tool.get("/v1/models", headers=headers)).status_code == 200
                response = await tool.post("/v1/chat/completions", headers=headers, json=BODY)
                assert response.json()["choices"][0]["message"]["content"] == "Fixture response"
        finally:
            await runtime.close()
        assert not runtime.running
        with socket.socket() as probe:
            assert probe.connect_ex(("127.0.0.1", port)) != 0

    asyncio.run(run())

def test_wire_stream_cancellation_releases_upstream_and_concurrency(database_path, monkeypatch):
    async def run():
        disconnected = asyncio.Event()
        sent = []

        async def mock(reader, writer):
            try:
                header = await reader.readuntil(b"\r\n\r\n")
                path = header.split(b" ", 2)[1]
                headers = dict(line.lower().split(b": ", 1) for line in header.split(b"\r\n")[1:] if b": " in line)
                assert b"authorization" not in headers
                length = int(headers.get(b"content-length", b"0"))
                payload = json.loads(await reader.readexactly(length)) if length else None
                sent.append(path)
                if path == b"/v1/chat/completions":
                    assert payload["messages"] == BODY["messages"]
                    writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n")
                    writer.write(frame(choices=[{"index": 0, "delta": {"content": "first"}, "finish_reason": None}]))
                    await writer.drain()
                    if not await reader.read(1):
                        disconnected.set()
                else:
                    result = json.dumps(CATALOG if path == b"/api/tags" else DETAIL).encode()
                    writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: " +
                                 str(len(result)).encode() + b"\r\nConnection: close\r\n\r\n" + result)
                    await writer.drain()
            finally:
                writer.close()

        async with await asyncio.start_server(mock, "127.0.0.1", 0) as upstream:
            upstream_port = upstream.sockets[0].getsockname()[1]

            async def connect_to_fixture(host, port, local):
                assert (host, port, local) == ("127.0.0.1", 11434, True)
                return await asyncio.open_connection("127.0.0.1", upstream_port)

            monkeypatch.setattr("backend.gateway_transport.connect", connect_to_fixture)
            from backend.gateway_transport import request
            gateway = build(database_path, request)
            gateway.store.update(Policy(max_concurrent=1))
            issued = gateway.store.issue("Wire client", NOW)
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            runtime = Runtime(gateway, port)
            await runtime.start()
            try:
                async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=4, trust_env=False,
                                             headers={"Authorization": "Bearer " + issued["token"]}) as api:
                    async with api.stream("POST", "/v1/chat/completions", json={**BODY, "stream": True}) as response:
                        first = await anext(response.aiter_lines())
                        assert "first" in first and response.status_code == 200
                        other = await api.post("/v1/chat/completions", json=BODY)
                        assert other.status_code == 429 and other.json()["error"]["code"] == "gateway_busy"
                    await asyncio.wait_for(disconnected.wait(), timeout=4)
                    assert sent == [b"/api/tags", b"/api/show", b"/v1/chat/completions"]
            finally:
                await runtime.close()
            assert gateway.store.recent()[0]["status"] == "cancelled"

    asyncio.run(run())


@pytest.mark.parametrize(("provider", "hostname", "prefix"), [
    ("nvidia", "integrate.api.nvidia.com", "/v1"),
    ("gemini", "generativelanguage.googleapis.com", "/v1beta/openai"),
    ("openai", "api.openai.com", "/v1"),
])
def test_remote_adapter_nonstream_contract_with_mock_billing_attestation(database_path, provider, hostname, prefix):
    @asynccontextmanager
    async def mock(host, port, local, path, method, payload, secret, *, streaming):
        assert host == hostname and port == 443 and not local and secret == FAKE_KEY
        if method == "GET":
            assert path == prefix + "/models"
            yield json_reply({"data": [{"id": "test-model", "context_length": 8192,
                                       "capabilities": ["tools", "streaming"]}]})
        else:
            assert path == prefix + "/chat/completions" and payload["model"] == "test-model"
            assert payload["tools"][0]["function"]["name"] == "read"
            assert "Authorization" not in payload
            yield json_reply({"choices": [{"index": 0, "message": {"role": "assistant", "content": None,
                               "tool_calls": [{"id": "provider_call_id", "type": "function", "function": {
                                   "name": "read", "arguments": "{}"}}]}, "finish_reason": "tool_calls"}]})

    gateway = build(database_path, mock, paid_bound=lambda _, __: 0)
    gateway.store.update(Policy(targets=[authorize_route(gateway, provider, "Fixture cloud")]))
    _, api = client(gateway)
    with api:
        result = api.post("/v1/chat/completions", json={**BODY, "tools": [{"type": "function", "function": {"name": "read"}}]})
        assert result.status_code == 200 and result.json()["choices"][0]["message"]["tool_calls"][0]["id"] == "provider_call_id"
        assert "usage" not in result.json() and gateway.store.recent()[0]["total_tokens"] is None


def test_no_replay_after_server_error_and_unreachable_provider_status(database_path):
    attempts = []

    @asynccontextmanager
    async def broken(host, port, local, path, method, payload, secret, *, streaming):
        attempts.append((host, path))
        if not local and method == "GET":
            yield json_reply({"data": [{"id": "test-model", "context_length": 2048}]})
        elif not local:
            yield json_reply({"error": "upstream may have processed the request"}, 503)
        else:
            raise ConnectFailed

    gateway = build(database_path, broken, paid_bound=lambda _, __: 0)
    primary = authorize_route(gateway, "openai", "Cloud")
    fallback = Target(provider="ollama")
    gateway.store.update(Policy(targets=[primary, fallback]))
    _, api = client(gateway)
    with api:
        assert api.post("/v1/chat/completions", json=BODY).json()["error"]["code"] == "provider_response"
        assert len(attempts) == 2 and all(not host.startswith("127") for host, _ in attempts)
        assert api.post("/v1/chat/completions", json=BODY).json()["error"]["code"] == "provider_connection"
        assert attempts[-1][0] == "127.0.0.1"
