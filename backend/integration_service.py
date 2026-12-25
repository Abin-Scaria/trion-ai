"""Owner-reviewed integration state and local model discovery."""
import asyncio
import base64
import hashlib
import http.client
import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

from backend.gateway_api import Runtime
from backend.activity_events import publish
from backend.gateway_models import GatewayError
from backend.integration_config import MODEL, Document, provider
from backend.integration_files import atomic_write, changed, checked, private_directory, read_file
from backend.integration_registry import ADAPTERS, Discovery
from backend.storage import utc_key
from backend.vault_secure import DpapiStore, SecureStorageError


def fingerprint(data: bytes | None) -> str | None:
    return hashlib.sha256(data).hexdigest() if data is not None else None


def probe_gateway(port: int, token: str) -> str:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", "/v1/models", headers={"Authorization": "Bearer " + token, "Connection": "close"})
        response = connection.getresponse()
        if response.status == 401:
            return "authentication_failed"
        if response.status != 200:
            return "gateway_unreachable"
        payload = response.read(16_385)
        body = json.loads(payload) if len(payload) <= 16_384 else {}
        items = body.get("data") if isinstance(body, dict) else None
        if isinstance(items, list) and any(isinstance(item, dict) and item.get("id") == MODEL for item in items):
            return "connection_verified"
        return "model_unavailable"
    except (ValueError, RecursionError, OSError, http.client.HTTPException):
        return "gateway_unreachable"
    finally:
        connection.close()


@dataclass(frozen=True)
class Plan:
    tool: str
    action: str
    config_name: str | None
    before: str | None
    client: str | None
    make_default: bool
    restore_allowed: bool
    expires: float


class Integrations:
    def __init__(self, runtime: Runtime, discovery: Discovery) -> None:
        self.runtime, self.discovery = runtime, discovery
        self.gateway = runtime.gateway
        self.repository = self.gateway.store.repository
        self.private = self.repository.path.with_suffix(".integrations")
        self.backups = DpapiStore(self.private, max_ciphertext=200_000)
        self.detection = None
        self.plans: dict[UUID, Plan] = {}
        self.lock = asyncio.Lock()

    @property
    def endpoint(self) -> str:
        return f"http://127.0.0.1:{self.runtime.port}/v1"

    def event(self, tool: str, action: str) -> None:
        publish(self.repository, self.gateway.clock(), "integrations", action, integration_id=tool)

    def events(self) -> list[dict]:
        with self.repository.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM integration_events ORDER BY sequence DESC LIMIT 40")]

    def row(self, tool: str) -> sqlite3.Row | None:
        with self.repository.connect() as db:
            return db.execute("""SELECT i.*, c.created_utc AS token_created_utc, s.last_utc, s.models_utc
                FROM integrations i LEFT JOIN gateway_clients c ON i.client_id=c.id
                LEFT JOIN gateway_client_seen s ON s.client_id=c.id WHERE i.tool=?""", (tool,)).fetchone()

    def scan(self, refresh: bool = False) -> None:
        if self.detection is None or refresh:
            previous = self.detection or {}
            self.detection = self.discovery.detect()
            for tool, state in self.detection.items():
                if state.installed and state != previous.get(tool):
                    self.event(tool, "tool_detected")

    def status(self) -> dict:
        self.scan()
        result = []
        for name, adapter in ADAPTERS.items():
            detected = self.detection[name]
            state = detected.state
            config_found = False
            config_safe = True
            if name == "opencode":
                try:
                    _, raw = self.discovery.config()
                    config_found = raw is not None
                except (GatewayError, OSError):
                    config_safe = False
            entry = self.row(name)
            if entry:
                state = self.entry_status(name, entry)
            elif name == "opencode" and state == "detected":
                state = "not_configured" if config_safe else "manual_setup_required"
            result.append({"id": name, "name": adapter.name, "installed": detected.installed,
                           "version": detected.version, "supported_version": adapter.automatic_version or None,
                           "automatic": bool(adapter.automatic_version) and detected.state == "detected" and config_safe,
                           "manual": bool(adapter.instructions), "instructions": adapter.instructions,
                           "documentation": adapter.documentation or None, "configuration_found": config_found,
                           "state": state, "configured": entry is not None and entry["status"] != "disconnected",
                           "client_id": entry["client_id"] if entry else None,
                           "token_created_utc": entry["token_created_utc"] if entry else None,
                           "last_authenticated_utc": entry["last_utc"] if entry else None,
                           "verified_utc": (entry["verified_utc"] or entry["models_utc"]) if entry else None,
                           "revoked": bool(entry and entry["client_id"] and entry["token_created_utc"] is None),
                           "default_model": bool(entry and entry["default_model"]),
                           "has_backup": bool(entry and entry["backup_slot"])})
        return {"endpoint": self.endpoint, "model": MODEL, "gateway_running": self.runtime.running, "tools": result,
                "events": self.events()}

    def entry_status(self, tool: str, entry: sqlite3.Row) -> str:
        if entry["status"] == "disconnected":
            return "disconnected"
        if entry["config_name"]:
            try:
                path, current = self.discovery.config()
                if path.name != entry["config_name"] or fingerprint(current) != entry["applied_sha"]:
                    return "configuration_changed_externally"
            except (GatewayError, OSError):
                return "configuration_changed_externally"
        if entry["token_created_utc"] is None:
            return "authentication_failed"
        if not self.runtime.running:
            return "gateway_unreachable"
        if entry["verified_utc"] or (not entry["config_name"] and entry["models_utc"]):
            return "connection_verified"
        if not entry["config_name"] and entry["status"] == "configured":
            return "manual_setup_required"
        return entry["status"]

    def preview(self, tool: str, action: str, make_default: bool) -> dict:
        adapter = ADAPTERS.get(tool)
        if adapter is None:
            raise GatewayError("unknown_tool", "Unknown integration.", 404)
        entry = self.row(tool)
        scope = before = None
        restore_allowed = False
        if action == "connect":
            self.scan()
            if tool != "opencode" or self.detection[tool].state != "detected":
                raise GatewayError("manual_setup_required", "Automatic setup needs a verified OpenCode version.", 409)
            if entry and entry["status"] != "disconnected":
                raise GatewayError("already_configured", "Disconnect the existing integration first.", 409)
            path, raw = self.discovery.config()
            policy = self.gateway.store.policy()
            Document.read(raw).patch(provider(self.endpoint, (self.private / "preview.token").as_posix(),
                                              policy.max_context_tokens), make_default)
            scope, before = path.name, fingerprint(raw)
            changes = ["Register the TRION provider and TRION Auto in the current-user config.",
                       "Create a current-user encrypted backup and a dedicated gateway client token.",
                       "Apply the gateway context allowance and the default output token limit.",
                       "Project and custom configuration can override the global default."]
            if make_default:
                changes.append("Set the global default model to trion/trion-auto.")
            self.event(tool, "connection_requested")
        else:
            if entry is None or entry["status"] == "disconnected":
                raise GatewayError("not_configured", "This integration is not connected.", 409)
            scope = entry["config_name"]
            changed_externally = bool(scope and not self.matches(entry))
            restore_allowed = bool(scope and not changed_externally)
            if action == "restore" and (not entry["backup_slot"] or changed_externally):
                raise GatewayError("restore_conflict", "Restore requires the exact unchanged TRION configuration.", 409)
            changes = ["Revoke this integration’s dedicated gateway client token."]
            if scope:
                changes.append("Leave the externally changed file in place." if changed_externally else
                               "Restore the original bytes and previous default from the protected backup.")
            make_default = False
        now = time.monotonic()
        self.plans = {key: plan for key, plan in self.plans.items() if plan.expires > now}
        if len(self.plans) >= 32:
            raise GatewayError("preview_limit", "Wait for an earlier review to expire.", 429)
        identity = uuid4()
        self.plans[identity] = Plan(tool, action, scope, before, entry["client_id"] if entry else None,
                                    make_default, restore_allowed, now + 180)
        return {"id": str(identity), "state": "configuration_pending_approval", "action": action,
                "scope": f"Current-user OpenCode {scope}" if scope else "Gateway credential only",
                "changes": changes, "expires_in_seconds": 180}

    def matches(self, entry: sqlite3.Row) -> bool:
        try:
            path, raw = self.discovery.config()
            return path.name == entry["config_name"] and fingerprint(raw) == entry["applied_sha"]
        except (GatewayError, OSError):
            return False

    async def apply(self, identity: UUID, approved: bool) -> dict:
        if not approved:
            raise GatewayError("approval_required", "Explicit approval is required.", 403)
        async with self.lock:
            plan = self.plans.pop(identity, None)
            if plan is None or plan.expires <= time.monotonic():
                raise GatewayError("preview_expired", "Review a new configuration preview.", 409)
            entry = self.row(plan.tool)
            if (entry["client_id"] if entry else None) != plan.client:
                raise changed()
            self.event(plan.tool, "owner_authorization_granted")
            if plan.action == "connect":
                try:
                    return await self.connect(plan, entry)
                except (GatewayError, OSError, SecureStorageError, sqlite3.Error, asyncio.CancelledError):
                    self.event(plan.tool, "connection_failed")
                    raise
            return self.disconnect(plan, entry)

    async def health_check(self, token: str) -> str:
        if not self.runtime.running:
            return "gateway_unreachable"
        return await asyncio.to_thread(probe_gateway, self.runtime.port, token)

    def database_status(self, tool: str, state: str, *, verified: bool = False) -> None:
        with self.repository.connect() as db:
            db.execute("UPDATE integrations SET status=?, verified_utc=? WHERE tool=?",
                       (state, utc_key(self.gateway.clock()) if verified else None, tool))

    def save(self, tool: str, client: str, backup: UUID | None, config: str | None, before: bytes | None,
             after: bytes | None, default: bool) -> None:
        with self.repository.connect() as db:
            db.execute("""INSERT OR REPLACE INTO integrations
                (tool,client_id,token_slot,backup_slot,config_name,original_sha,applied_sha,created_utc,status,default_model)
                VALUES (?,?,?,?,?,?,?,?,?,?)""", (tool, client, client if config else None, str(backup) if backup else None,
                config, fingerprint(before), fingerprint(after), utc_key(self.gateway.clock()), "configured", int(default)))

    def token_file(self, slot: UUID) -> Path:
        return self.private / (slot.hex + ".token")

    def revoke(self, tool: str, client: str | None) -> None:
        if client and self.gateway.store.revoke(UUID(client)):
            self.gateway.cancel(client)
            self.event(tool, "client_credential_revoked")

    async def connect(self, plan: Plan, entry: sqlite3.Row | None) -> dict:
        if entry and entry["status"] != "disconnected":
            raise GatewayError("already_configured", "Disconnect the existing integration first.", 409)
        if not self.runtime.running:
            raise GatewayError("gateway_unreachable", "Start the local gateway before connecting OpenCode.", 503)
        if self.discovery.detect()["opencode"].state != "detected":
            raise GatewayError("version_unsupported", "OpenCode version changed after preview.", 409)
        path, raw = self.discovery.config()
        if path.name != plan.config_name or fingerprint(raw) != plan.before:
            raise changed()
        document = Document.read(raw)
        private_directory(self.private)
        backup = uuid4()
        self.backups.put(backup, "-" if raw is None else base64.b64encode(raw).decode("ascii"))
        self.event(plan.tool, "configuration_backup_created")
        issued = None
        token_path = None
        output = None
        saved = False
        applied = False
        try:
            issued = self.gateway.store.issue("OpenCode", self.gateway.clock())
            self.event(plan.tool, "client_credential_created")
            token_path = self.token_file(UUID(issued["id"]))
            policy = self.gateway.store.policy()
            output = document.patch(provider(self.endpoint, token_path.as_posix(), policy.max_context_tokens),
                                    plan.make_default)
            atomic_write(token_path, issued["token"].encode("ascii"), None)
            outcome = await self.health_check(issued["token"])
            if outcome != "connection_verified":
                raise GatewayError(outcome, "The gateway client and model could not be verified.", 409)
            self.save(plan.tool, issued["id"], backup, path.name, raw, output, plan.make_default)
            saved = True
            atomic_write(path, output, raw)
            applied = True
            self.event(plan.tool, "configuration_applied")
            found = read_file(path)
            if found != output:
                raise changed()
            Document.read(found)
            stored_token = read_file(token_path, 128)
            outcome = await self.health_check(stored_token.decode("ascii")) if stored_token else "authentication_failed"
            if outcome != "connection_verified":
                raise GatewayError(outcome, "The configured gateway client could not be verified.", 409)
            current_path, current = self.discovery.config()
            if current_path != path or current != output:
                raise changed()
            self.database_status(plan.tool, "connection_verified", verified=True)
            if plan.make_default:
                self.event(plan.tool, "default_model_changed")
            self.event(plan.tool, "connection_verified")
            if entry and entry["backup_slot"]:
                try:
                    previous = UUID(entry["backup_slot"])
                    if checked(self.private / (previous.hex + ".dpapi"), file=True):
                        self.backups.delete(previous)
                except (GatewayError, SecureStorageError):
                    pass
            return {"state": "connection_verified", "live_inference": "unverified"}
        except (GatewayError, OSError, SecureStorageError, sqlite3.Error, asyncio.CancelledError):
            if issued:
                self.revoke(plan.tool, issued["id"])
            if token_path:
                atomic_write(token_path, None, issued["token"].encode("ascii") if read_file(token_path) is not None else None)
            if applied and read_file(path) == output:
                atomic_write(path, raw, output)
                self.event(plan.tool, "configuration_restored")
            if saved:
                self.database_status(plan.tool, "disconnected" if read_file(path) == raw else "configuration_changed_externally")
            else:
                self.backups.delete(backup)
            raise

    def disconnect(self, plan: Plan, entry: sqlite3.Row | None) -> dict:
        if entry is None:
            raise GatewayError("not_configured", "This integration is not configured.", 409)
        matches = bool(plan.restore_allowed and entry["config_name"] and self.matches(entry))
        if plan.action == "restore" and not matches:
            raise GatewayError("restore_conflict", "External edits prevented restore.", 409)
        self.revoke(plan.tool, entry["client_id"])
        if entry["token_slot"]:
            token_path = self.token_file(UUID(entry["token_slot"]))
            atomic_write(token_path, None, read_file(token_path, 128))
        if matches:
            path, current = self.discovery.config()
            backup = UUID(entry["backup_slot"])
            if checked(self.private / (backup.hex + ".dpapi"), file=True) is None:
                raise GatewayError("backup_unavailable", "The protected backup is unavailable.", 409)
            source = self.backups.get(backup)
            original = None if source == "-" else base64.b64decode(source, validate=True)
            if fingerprint(original) != entry["original_sha"] or fingerprint(current) != entry["applied_sha"]:
                raise changed()
            atomic_write(path, original, current)
            self.event(plan.tool, "configuration_restored")
        state = "configuration_changed_externally" if entry["config_name"] and not matches else "disconnected"
        self.database_status(plan.tool, state)
        self.event(plan.tool, "integration_disconnected")
        return {"state": state}

    async def manual(self, tool: str) -> dict:
        adapter = ADAPTERS.get(tool)
        if not adapter or not adapter.instructions:
            raise GatewayError("unsupported", "This integration has no verified setup method.", 422)
        async with self.lock:
            entry = self.row(tool)
            if entry and entry["status"] != "disconnected":
                raise GatewayError("already_configured", "Disconnect or review the existing integration first.", 409)
            issued = self.gateway.store.issue(adapter.name, self.gateway.clock())
            try:
                self.save(tool, issued["id"], None, None, None, None, False)
            except sqlite3.Error:
                self.revoke(tool, issued["id"])
                raise
            self.event(tool, "client_credential_created")
            return {"token": issued["token"], "state": "manual_setup_required"}

    async def verify(self, tool: str) -> dict:
        if self.lock.locked():
            raise GatewayError("integration_busy", "Wait for the integration change to finish.", 429)
        async with self.lock:
            entry = self.row(tool)
            if not entry or entry["status"] == "disconnected":
                raise GatewayError("not_configured", "This integration is not configured.", 409)
            if entry["config_name"] and not self.matches(entry):
                state = "configuration_changed_externally"
            elif not self.runtime.running:
                state = "gateway_unreachable"
            elif not entry["token_created_utc"]:
                state = "authentication_failed"
            elif entry["token_slot"]:
                token = read_file(self.token_file(UUID(entry["token_slot"])), 128)
                state = await self.health_check(token.decode("ascii")) if token else "authentication_failed"
            else:
                state = "connection_verified" if entry["models_utc"] else "configured"
            self.database_status(tool, state, verified=state == "connection_verified")
            self.event(tool, "connection_verified" if state == "connection_verified" else "connection_check_incomplete")
            return {"state": state, "live_inference": "unverified"}
