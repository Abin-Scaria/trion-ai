"""Day 17 vault. Credential selection is local policy and performs no routing."""
from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Annotated, Literal, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator, model_validator

from backend.storage import SQLiteRepository, utc_key
from backend.activity_events import record as activity_record, publish
from backend.vault_providers import Probe, ProviderId, PROVIDERS, custom_endpoint
from backend.vault_secure import SecureStorageError

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=48,
    pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _.\-]*$")]
MAX_RECORDS = 100


class VaultError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


class SecretStore(Protocol):
    def put(self, slot: UUID, secret: str) -> None: ...
    def get(self, slot: UUID) -> str: ...
    def delete(self, slot: UUID) -> None: ...
    def purge_orphans(self, active: set[UUID]) -> None: ...


class Metadata(BaseModel):
    model_config = ConfigDict(extra="forbid")
    alias: Label
    account: Label | None = None
    project: Label | None = None
    quota_group: Label | None = None
    priority: int = Field(default=50, strict=True, ge=1, le=100)
    enabled: bool = Field(default=True, strict=True)


def check_secret(value: SecretStr) -> SecretStr:
    raw = value.get_secret_value()
    if not 1 <= len(raw) <= 2048 or any(not 33 <= ord(char) <= 126 for char in raw):
        raise ValueError("Use a printable credential without spaces or line breaks.")
    return value


class AddCredential(Metadata):
    provider: ProviderId
    endpoint: str | None = Field(default=None, max_length=224)
    secret: SecretStr | None = None

    @model_validator(mode="after")
    def validate_provider(self):
        if (self.secret is None) != (self.provider == "ollama"):
            raise ValueError("Ollama requires no API key. Other providers require a key.")
        if self.secret is not None:
            check_secret(self.secret)
        if (self.endpoint is not None) != (self.provider == "custom"):
            raise ValueError("Only custom providers accept an endpoint.")
        if self.endpoint is not None:
            self.endpoint = custom_endpoint(self.endpoint)
        return self


class ReplaceCredential(BaseModel):
    model_config = ConfigDict(extra="forbid")
    secret: SecretStr
    _validate_secret = field_validator("secret")(check_secret)


def public(row: sqlite3.Row) -> dict:
    result = dict(row)
    had_secret = result.pop("slot") is not None
    result["masked"] = "••••••••" if had_secret else None
    result["enabled"] = bool(result["enabled"])
    if not result["enabled"]:
        result["health"] = "disabled"
    result.pop("revision")
    return result


class Vault:
    def __init__(self, repository: SQLiteRepository, store: SecretStore, clock: Callable[[], datetime]) -> None:
        self.repository, self.store, self.clock = repository, store, clock

    def _event(self, db: sqlite3.Connection, identity: str, provider: str, action: str) -> None:
        activity_record(db, self.clock(), "vault", action, credential_id=identity, provider=provider)

    def _row(self, db: sqlite3.Connection, identity: UUID) -> sqlite3.Row:
        row = db.execute("SELECT * FROM vault_credentials WHERE id=?", (str(identity),)).fetchone()
        if row is None:
            raise VaultError(404, "credential_not_found", "Credential not found.")
        return row

    def list(self) -> list[dict]:
        with self.repository.connect() as db:
            return [public(row) for row in db.execute("SELECT * FROM vault_credentials ORDER BY priority, created_utc, id")]

    def activity(self) -> list[dict]:
        with self.repository.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM vault_events ORDER BY sequence DESC LIMIT 100")]

    def _check_metadata(self, data: dict, *secrets: str | None) -> None:
        if any(secret and secret in value for secret in secrets for value in data.values() if isinstance(value, str)):
            raise VaultError(422, "secret_in_metadata", "Keep credentials out of aliases and scope labels.")

    @staticmethod
    def _scopes(row: sqlite3.Row) -> tuple[str, ...]:
        provider = "provider:" + row["provider"]
        group = row["quota_group"]
        return (provider, "group:" + group.casefold()) if group else (provider,)

    def _holds(self, db: sqlite3.Connection, scopes: set[str], *, quota: bool) -> bool:
        now = utc_key(self.clock())
        return any(row["scope"] in scopes and ((quota and row["quota"]) or
                   (row["cooldown_utc"] is not None and row["cooldown_utc"] > now))
                   for row in db.execute("SELECT scope,quota,cooldown_utc FROM vault_holds"))

    def record_hold(self, scopes: tuple[str, ...], *, quota: bool, seconds: int) -> None:
        if not quota and seconds <= 0:
            return
        now = self.clock()
        until = utc_key(now + timedelta(seconds=seconds)) if seconds else None
        with self.repository.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._record_holds(db, scopes, now, quota, until)

    @staticmethod
    def _record_holds(db: sqlite3.Connection, scopes: tuple[str, ...], now: datetime,
                      quota: bool, until: str | None) -> None:
        db.execute("DELETE FROM vault_holds WHERE quota=0 AND cooldown_utc<=?", (utc_key(now),))
        for scope in scopes:
            db.execute("""INSERT INTO vault_holds (scope,quota,cooldown_utc) VALUES (?,?,?)
                ON CONFLICT(scope) DO UPDATE SET quota=max(quota,excluded.quota),
                cooldown_utc=max(coalesce(cooldown_utc,''),coalesce(excluded.cooldown_utc,''))""",
                (scope, int(quota), until))

    def gateway_acquire(self, identity: UUID, provider: ProviderId, account: str | None,
                        project: str | None) -> tuple[str, str, tuple[str, ...], int]:
        with self.repository.connect() as db:
            row = self._row(db, identity)
            scopes = self._scopes(row)
            actual = tuple((row[key] or "").casefold() for key in ("account", "project"))
            expected = tuple((part or "").casefold() for part in (account, project))
            if (row["provider"] != provider or actual != expected or not row["enabled"]
                    or row["health"] != "available" or not row["slot"]):
                raise VaultError(409, "credential_unavailable", "The selected credential is unavailable.")
            if self._holds(db, set(scopes), quota=True):
                raise VaultError(429, "credential_hold", "Provider or shared quota policy blocks this credential.")
            return row["alias"], self.store.get(UUID(row["slot"])), scopes, row["revision"]

    def gateway_auth_failed(self, identity: UUID, revision: int, state: Literal["invalid", "expired"]) -> None:
        try:
            reason = "provider_confirmed_expiry" if state == "expired" else "authentication_failed"
            self.record_probe(identity, revision, Probe(state, reason))
        except VaultError as error:
            if error.code not in ("credential_changed", "credential_not_found"):
                raise

    def _discard_uncommitted(self, slot: UUID) -> None:
        with self.repository.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM vault_credentials WHERE slot=?", (str(slot),)).fetchone() is None:
                self.store.delete(slot)
                db.execute("DELETE FROM vault_cleanup WHERE slot=?", (str(slot),))

    def cleanup(self) -> None:
        # Keep failed deletions durable for retry on a later mutation or restart.
        with self.repository.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for row in db.execute("SELECT slot FROM vault_cleanup").fetchall():
                try:
                    self.store.delete(UUID(row["slot"]))
                except SecureStorageError:
                    continue
                db.execute("DELETE FROM vault_cleanup WHERE slot=?", (row["slot"],))
            active = {UUID(row["slot"]) for row in db.execute(
                "SELECT slot FROM vault_credentials WHERE slot IS NOT NULL UNION SELECT slot FROM vault_cleanup"
            )}
            self.store.purge_orphans(active)

    def add(self, data: AddCredential, owner_key: str) -> dict:
        identity = uuid4()
        slot = uuid4() if data.secret is not None else None
        secret = data.secret.get_secret_value() if data.secret is not None else None
        values = data.model_dump(exclude={"secret"})
        self._check_metadata(values, secret, owner_key)
        stamp = utc_key(self.clock())
        self.cleanup()
        try:
            with self.repository.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                if db.execute("SELECT count(*) FROM vault_credentials").fetchone()[0] >= MAX_RECORDS:
                    raise VaultError(409, "vault_full", "The vault has reached its credential limit.")
                if slot is not None and secret is not None:
                    self.store.put(slot, secret)
                db.execute("""INSERT INTO vault_credentials
                    (id,provider,alias,account,project,quota_group,endpoint,priority,enabled,slot,
                     created_utc,updated_utc,health) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (str(identity), data.provider, data.alias, data.account, data.project, data.quota_group,
                     data.endpoint, data.priority, data.enabled, str(slot) if slot else None,
                     stamp, stamp, "not_validated"))
                self._event(db, str(identity), data.provider, "added")
                result = public(self._row(db, identity))
        except Exception:
            if slot is not None:
                self._discard_uncommitted(slot)
            raise
        return result

    def edit(self, identity: UUID, data: Metadata, owner_key: str) -> dict:
        with self.repository.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._row(db, identity)
            secret = self.store.get(UUID(row["slot"])) if row["slot"] else None
            self._check_metadata(data.model_dump(), secret, owner_key)
            db.execute("""UPDATE vault_credentials SET alias=?, account=?, project=?, quota_group=?,
                priority=?, enabled=?, updated_utc=?, revision=revision+1 WHERE id=?""",
                (data.alias, data.account, data.project, data.quota_group, data.priority, data.enabled,
                 utc_key(self.clock()), str(identity)))
            action = "edited" if bool(row["enabled"]) == data.enabled else ("enabled" if data.enabled else "disabled")
            self._event(db, str(identity), row["provider"], action)
            return public(self._row(db, identity))

    def replace(self, identity: UUID, data: ReplaceCredential) -> dict:
        slot = uuid4()
        secret = data.secret.get_secret_value()
        self.cleanup()
        try:
            with self.repository.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                row = self._row(db, identity)
                if row["slot"] is None:
                    raise VaultError(422, "key_not_used", "This provider uses no API key.")
                self._check_metadata({key: row[key] for key in ("alias", "account", "project", "quota_group", "endpoint")}, secret)
                self.store.put(slot, secret)
                restricted = row["health"] in ("rate_limited", "quota_unavailable")
                db.execute("""UPDATE vault_credentials SET slot=?, updated_utc=?, health=?, reason=?,
                    checked_utc=?, cooldown_utc=?, revision=revision+1 WHERE id=?""",
                    (str(slot), utc_key(self.clock()), row["health"] if restricted else "not_validated",
                     row["reason"] if restricted else None, row["checked_utc"] if restricted else None,
                     row["cooldown_utc"] if restricted else None, str(identity)))
                db.execute("INSERT INTO vault_cleanup VALUES(?)", (row["slot"],))
                self._event(db, str(identity), row["provider"], "replaced")
                result = public(self._row(db, identity))
        except Exception:
            self._discard_uncommitted(slot)
            raise
        self.cleanup()
        return result

    def delete(self, identity: UUID) -> None:
        with self.repository.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._row(db, identity)
            if row["slot"] is not None:
                self.store.delete(UUID(row["slot"]))
            db.execute("DELETE FROM vault_credentials WHERE id=?", (str(identity),))
            self._event(db, str(identity), row["provider"], "deleted")

    def prepare_probe(self, identity: UUID, consent: bool) -> tuple[ProviderId, str | None, int]:
        with self.repository.connect() as db:
            row = self._row(db, identity)
            cooling = self._holds(db, set(self._scopes(row)), quota=False)
        provider = PROVIDERS[row["provider"]]
        publish(self.repository, self.clock(), "vault", "validation_attempted", credential_id=str(identity),
                provider=provider.id)
        if not row["enabled"]:
            raise VaultError(409, "credential_disabled", "Enable the credential before validation.")
        if provider.validation == "unsupported":
            raise VaultError(422, "validation_unsupported", "This provider has no validation adapter.")
        if provider.validation == "remote" and not consent:
            raise VaultError(403, "validation_consent_required", "Explicit authorization is required for a provider request.")
        if cooling:
            raise VaultError(409, "provider_cooldown", "Wait for the provider cooldown before retrying.")
        secret = self.store.get(UUID(row["slot"])) if row["slot"] else None
        return provider.id, secret, row["revision"]

    def record_probe(self, identity: UUID, revision: int, probe: Probe) -> dict:
        now = self.clock()
        with self.repository.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._row(db, identity)
            if row["revision"] != revision:
                raise VaultError(409, "credential_changed", "The credential changed during validation.")
            # Catalog access alone cannot prove a quota recovered.
            if row["health"] == "quota_unavailable" and probe.state == "available":
                probe = Probe("quota_unavailable", "catalog_verified_quota_unconfirmed")
            cooldown = utc_key(now + timedelta(seconds=probe.retry_seconds)) if probe.retry_seconds else None
            if probe.state == "quota_unavailable" or cooldown:
                self._record_holds(db, self._scopes(row), now, probe.state == "quota_unavailable", cooldown)
            db.execute("""UPDATE vault_credentials SET health=?, reason=?, checked_utc=?, cooldown_utc=?,
                revision=revision+1 WHERE id=?""",
                (probe.state, probe.reason, utc_key(now),
                 cooldown, str(identity)))
            self._event(db, str(identity), row["provider"], "validation_" + probe.state)
            return public(self._row(db, identity))

    def select(self, provider: ProviderId, account: str | None, project: str | None,
               authorized: frozenset[UUID], *, replacement_permitted: bool = False) -> UUID | None:
        """Return an eligible ID. Explicit authorization and provider policy must precede routing."""
        if PROVIDERS[provider].validation != "remote" or not authorized:
            return None
        with self.repository.connect() as db:
            rows = db.execute("SELECT * FROM vault_credentials ORDER BY priority,created_utc,id").fetchall()
        def scope(row: sqlite3.Row) -> bool:
            return tuple((value or "").casefold() for value in (row["account"], row["project"])) == tuple(
                (value or "").casefold() for value in (account, project))
        eligible = [row for row in rows if row["provider"] == provider and scope(row) and UUID(row["id"]) in authorized]
        scopes = {scope for row in eligible for scope in self._scopes(row)}
        # Provider-level hold is conservative when the actual scope of a limit is unknown.
        with self.repository.connect() as db:
            if self._holds(db, scopes, quota=True):
                return None
        for row in eligible if replacement_permitted else eligible[:1]:
            if row["enabled"] and row["health"] == "available" and row["slot"]:
                try:
                    self.store.get(UUID(row["slot"]))
                except SecureStorageError:
                    return None
                return UUID(row["id"])
        return None
