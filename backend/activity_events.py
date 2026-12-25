"""Versioned, allowlisted activity records shared by local modules."""
import re
import sqlite3
import logging
from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

Category = Literal["gateway", "vault", "integrations", "security", "system", "assistant", "windows", "ml", "live", "vision", "computer", "automation"]
CATEGORIES = ("gateway", "vault", "integrations", "security", "system", "assistant", "windows", "ml", "live", "vision", "computer", "automation")
PROVIDERS = ("nvidia", "gemini", "openai", "anthropic", "groq", "deepseek", "openrouter", "ollama", "custom")
TOOLS = ("opencode", "cline", "continue", "aider", "roo", "kilo", "cursor", "claude", "codex", "windsurf", "custom")
SOURCE_TYPES = {
    "gateway": {"request", "attempt", "provider_switch", "routing_policy_changed"},
    "vault": {"added", "edited", "enabled", "disabled", "replaced", "deleted", "validation_attempted",
              *("validation_" + value for value in ("available", "invalid", "expired", "rate_limited",
                                                    "quota_unavailable", "unknown", "network_unavailable"))},
    "integrations": {"tool_detected", "connection_requested", "owner_authorization_granted",
                     "configuration_backup_created", "configuration_applied", "connection_verified",
                     "connection_failed", "default_model_changed", "client_credential_created",
                     "client_credential_revoked", "integration_disconnected", "configuration_restored",
                     "connection_check_incomplete"},
    "security": {"authentication_rejected", "unauthorized_access_rejected", "client_created", "client_revoked"},
    "system": {"collector_started", "collector_stopped"},
    "assistant": {"request_started", "request_finished"},
    "windows": {"action_state"},
    "ml": {"candidate_built"},
    "live": {"session_started", "session_ended", "provider_connected", "provider_unavailable",
             "microphone_permission_changed", "response_interrupted", "authorized_action_executed",
             "action_rejected", "session_error", "emergency_stop", "companion_opened", "companion_closed"},
    "vision": {"screen_authorized", "target_selected", "screen_started", "screen_paused", "screen_stopped",
               "capture_failed", "ocr_completed", "visual_question", "cloud_blocked", "sensitive_blocked", "emergency_stop"},
    "computer": {"control_authorized", "control_revoked", "action_proposed", "action_validated", "action_submitted",
                 "action_blocked", "action_failed",
                 "action_cancelled", "outcome_verified", "outcome_unverified", "emergency_stop"},
    "automation": {"task_created", "plan_generated", "task_authorized", "task_resumed", "task_paused", "task_cancelled",
                   "step_verified", "step_failed", "task_completed", "task_partially_completed", "task_unverified", "task_failed"},
}
CODES = {
    "recorded", "completed", "failed", "cancelled", "blocked", "legacy", "no_route", "invalid_api_key",
    "gateway_busy", "unsupported_vision", "context_limit", "gateway_timeout", "cross_provider_context",
    "policy_changed", "provider_cooldown", "privacy_policy", "billing_unverified", "budget_limit",
    "unsupported_capability", "provider_rate_limit", "provider_quota", "provider_authentication",
    "provider_permission", "provider_rejected", "provider_response", "provider_connection",
    "credential_unavailable", "upstream_interrupted", "invalid_upstream", "upstream_size", "model_unavailable",
    "model_unverified", "awaiting_confirmation", "scheduled", "executing", "submitted", "confirmed",
    "expired", "authorizing", "authorized", "requested", "countdown", "rejected", "disarmed", "started", "failed_unknown", "unknown",
}
ERRORS = {"failed", "provider_response", "upstream_interrupted", "invalid_upstream", "invalid_api_key",
          "gateway_timeout", "provider_connection", "provider_authentication", "authentication_rejected"}
POLICIES = {"fallback_allowed", "fallback_disabled", "retry_unsafe", "context_consent_required", "candidate_blocked"}
COMPATIBILITY = {"compatible", "incompatible", "unverified"}
ID = re.compile(r"(?:[a-fA-F0-9]{32}|[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12})\Z")
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,159}\Z")
MODEL_SECRET = re.compile(r"sk[-_]|trion-gw-|nvapi[-_]|AIza[A-Za-z0-9_-]{10}|gh[pousr]_", re.I)


class FutureEvent(StrEnum):
    """Reserved producer contract. These events are not accepted by today's writer."""
    LIVE_SESSION_STARTED = "live.session_started"
    LIVE_SESSION_ENDED = "live.session_ended"
    LIVE_PERMISSION_CHANGED = "live.microphone_permission_changed"
    LIVE_INTERRUPTED = "live.response_interrupted"
    LIVE_PROVIDER_UNAVAILABLE = "live.voice_provider_unavailable"
    VISION_AUTHORIZED = "vision.screen_access_authorized"
    VISION_STOPPED = "vision.screen_access_stopped"
    VISION_BLOCKED = "vision.sensitive_content_access_blocked"
    COMPUTER_PROPOSED = "computer_use.action_proposed"
    COMPUTER_APPROVED = "computer_use.action_approved"
    COMPUTER_COMPLETED = "computer_use.action_completed"
    COMPUTER_FAILED = "computer_use.action_failed"
    COMPUTER_STOPPED = "computer_use.emergency_stop_triggered"
    AUTOMATION_STARTED = "automation.task_started"
    AUTOMATION_STEP = "automation.step_completed"
    AUTOMATION_PAUSED = "automation.task_paused"
    AUTOMATION_CANCELLED = "automation.task_cancelled"
    AUTOMATION_COMPLETED = "automation.task_completed"


def utc(value: datetime) -> str:
    if value.utcoffset() is None:
        raise ValueError("Activity timestamps require UTC-aware time.")
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def allowed(value: str | None, values) -> str | None:
    return value if value in values else None


def safe_id(value: str | None) -> str | None:
    return value if isinstance(value, str) and ID.fullmatch(value) else None


def count(value: int | None, limit: int = 10_000_000) -> int | None:
    return value if type(value) is int and 0 <= value <= limit else None


def record(db: sqlite3.Connection, now: datetime, source: Category, event_type: str, *,
           status: str = "recorded", client_id: str | None = None, integration_id: str | None = None,
           credential_id: str | None = None, request_id: str | None = None, provider: str | None = None,
           model: str | None = None, duration_ms: int | None = None, input_tokens: int | None = None,
           output_tokens: int | None = None, total_tokens: int | None = None, reason: str | None = None,
           from_provider: str | None = None, policy: str | None = None, compatibility: str | None = None,
           dispatched: bool | None = None, legacy: bool = False, secret: str | None = None) -> None:
    if event_type not in SOURCE_TYPES.get(source, set()):
        return
    status = allowed(status, CODES) or "unknown"
    reason = allowed(reason, CODES)
    severity = ("error" if status in ERRORS or event_type == "connection_failed" else "warning"
                if status in {"blocked", "provider_rate_limit", "provider_quota", "cancelled"}
                or event_type.endswith("rejected") else "info")
    if not isinstance(model, str) or not MODEL.fullmatch(model) or MODEL_SECRET.search(model) or (secret and secret in model):
        model = None
    description = (event_type + (" " + status if status != "recorded" else "")).replace("_", " ").capitalize()
    client_id = safe_id(client_id)
    if client_id and source == "gateway":
        entry = db.execute("SELECT tool FROM integrations WHERE client_id=? ORDER BY tool LIMIT 1", (client_id,)).fetchone()
        integration_id = entry[0] if entry else None
    db.execute("""INSERT INTO activity_events
        (at_utc,category,event_type,severity,status,description,client_id,integration_id,credential_id,request_id,
         provider,model,duration_ms,input_tokens,output_tokens,total_tokens,reason,from_provider,
         policy,compatibility,dispatched,legacy)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (utc(now), source, event_type, severity, status, description, client_id, allowed(integration_id, TOOLS),
         safe_id(credential_id), safe_id(request_id), allowed(provider, PROVIDERS), model, count(duration_ms),
         count(input_tokens), count(output_tokens), count(total_tokens), reason, allowed(from_provider, PROVIDERS),
         allowed(policy, POLICIES), allowed(compatibility, COMPATIBILITY),
         int(dispatched) if type(dispatched) is bool else None, int(legacy)))


def publish(repository, now: datetime, source: Category, event_type: str, **fields) -> None:
    """Observability must not change the outcome of the operation being observed."""
    try:
        with repository.connect() as db:
            record(db, now, source, event_type, **fields)
    except sqlite3.Error:
        logging.getLogger(__name__).warning("Activity record could not be saved.")
