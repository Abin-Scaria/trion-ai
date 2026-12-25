"""Persist owner policy, hashed client secrets and bounded request metadata."""
import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from backend.gateway_models import GatewayError, Policy, Target
from backend.activity_events import publish, record
from backend.storage import SQLiteRepository, utc_key


class GatewayStore:
    def __init__(self, repository: SQLiteRepository) -> None:
        self.repository = repository

    def policy(self) -> Policy:
        with self.repository.connect() as db:
            row = db.execute("SELECT policy FROM gateway_settings WHERE singleton=1").fetchone()
            return Policy.model_validate_json(row["policy"]) if row else Policy()

    def update(self, policy: Policy) -> None:
        with self.repository.connect() as db:
            db.execute("INSERT OR REPLACE INTO gateway_settings VALUES(1,?)", (policy.model_dump_json(),))

    def issue(self, label: str, now: datetime) -> dict:
        token = "trion-gw-" + secrets.token_urlsafe(32)
        identity = str(uuid4())
        with self.repository.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT count(*) FROM gateway_clients").fetchone()[0] >= 32:
                raise GatewayError("client_limit", "Revoke an existing client before creating another.", 409)
            db.execute("INSERT INTO gateway_clients VALUES(?,?,?,?)", (identity, label, digest(token), utc_key(now)))
        publish(self.repository, now, "security", "client_created", client_id=identity)
        return {"id": identity, "token": token}

    def authenticate(self, token: str, now: datetime | None = None, *, models: bool = False) -> str | None:
        if len(token) != 52 or not token.startswith("trion-gw-") or not token.isascii():
            return None
        with self.repository.connect() as db:
            row = db.execute("SELECT id FROM gateway_clients WHERE digest=?", (digest(token),)).fetchone()
            if row and now is not None:
                stamp = utc_key(now)
                db.execute("""INSERT INTO gateway_client_seen VALUES(?,?,?)
                    ON CONFLICT(client_id) DO UPDATE SET last_utc=excluded.last_utc,
                    models_utc=coalesce(excluded.models_utc,models_utc)""", (row["id"], stamp, stamp if models else None))
            return row["id"] if row else None

    def clients(self) -> list[dict]:
        with self.repository.connect() as db:
            return [dict(row) for row in db.execute("SELECT id,label,created_utc FROM gateway_clients ORDER BY created_utc")]

    def revoke(self, identity: UUID) -> bool:
        with self.repository.connect() as db:
            removed = db.execute("DELETE FROM gateway_clients WHERE id=?", (str(identity),)).rowcount == 1
        if removed:
            publish(self.repository, datetime.now(UTC), "security", "client_revoked", client_id=str(identity))
        return removed

    def authorized(self, identity: str) -> bool:
        with self.repository.connect() as db:
            return db.execute("SELECT 1 FROM gateway_clients WHERE id=?", (identity,)).fetchone() is not None

    def reserve(self, target: Target, now: datetime, tokens: int, cents: int) -> None:
        day = utc_key(now)[:10]
        with self.repository.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            today = db.execute("SELECT requests,reserved_tokens,reserved_cents FROM gateway_ledger "
                               "WHERE provider=? AND utc_day=?", (target.provider, day)).fetchone()
            count, used, spent = tuple(today) if today else (0, 0, 0)
            month = db.execute("SELECT coalesce(sum(reserved_cents),0) FROM gateway_ledger WHERE provider=? AND utc_day LIKE ?",
                               (target.provider, day[:7] + "%")).fetchone()[0]
            if (count >= target.day_requests or used + tokens > target.day_tokens
                    or spent + cents > target.day_cents or month + cents > target.month_cents):
                raise GatewayError("budget_limit", "This provider reached a configured request, token or budget limit.", 429)
            db.execute("""INSERT INTO gateway_ledger VALUES(?,?,1,?,?)
                       ON CONFLICT(provider,utc_day) DO UPDATE SET requests=requests+1,
                       reserved_tokens=reserved_tokens+excluded.reserved_tokens,
                       reserved_cents=reserved_cents+excluded.reserved_cents""",
                       (target.provider, day, tokens, cents))
            db.execute("DELETE FROM gateway_ledger WHERE utc_day < ?", (utc_key(now - timedelta(days=45))[:10],))

    def event(self, request_id: str, now: datetime, client: str, provider: str | None, model: str | None,
              credential_id: str | None, usage: dict | None, latency_ms: int, status: str, reason: str | None,
              dispatched: bool, secret: str | None) -> None:
        usage = usage or {}
        with self.repository.connect() as db:
            record(db, now, "gateway", "attempt", request_id=request_id, client_id=client, provider=provider,
                   model=model, credential_id=credential_id, status=status, reason=reason, duration_ms=latency_ms,
                   input_tokens=usage.get("prompt_tokens"), output_tokens=usage.get("completion_tokens"),
                   total_tokens=usage.get("total_tokens"), dispatched=dispatched, secret=secret)

    def recent(self) -> list[dict]:
        with self.repository.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM gateway_events ORDER BY sequence DESC LIMIT 30")]


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("ascii")).hexdigest()
