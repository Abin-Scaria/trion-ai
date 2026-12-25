"""Owner-scoped observe, act and verify with one in-flight Workbench action."""
import asyncio
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid4

from backend.computer_models import SUPPORTED, Command, Intent, Kind, Permission, Prepare, TargetedCommand, plan
from backend.computer_windows import Workspace, open_workspace
from backend.gateway_models import GatewayError

PERFORM_SECONDS = 8
LEASE_FLOOR = 9


@dataclass
class Action:
    id: UUID
    request_id: UUID
    kind: Kind
    expected: str
    requested: datetime
    capture_id: UUID
    target_id: UUID
    state: str = "validating"
    detail: str = ""
    discovery_ms: int | None = None
    dispatch_ms: int | None = None
    total_ms: int | None = None
    observed_utc: datetime | None = None

    def public(self) -> dict:
        return {"id": str(self.id), "kind": self.kind, "expected": self.expected, "state": self.state,
                "target_id": str(self.target_id), "capture_id": str(self.capture_id), "risk": "low",
                "authorization": "owner_workbench_lease", "requested_utc": self.requested.isoformat(),
                "timeout_seconds": PERFORM_SECONDS, "detail": self.detail, "discovery_ms": self.discovery_ms,
                "dispatch_ms": self.dispatch_ms, "total_ms": self.total_ms,
                "observed_utc": self.observed_utc.isoformat() if self.observed_utc else None}


@dataclass
class Workbench:
    session_id: UUID
    target_id: UUID
    window: Workspace
    capture_id: UUID | None = None
    allowed: frozenset[Kind] = frozenset()
    expires: float = 0
    phase: str = "disabled"
    task: asyncio.Task | None = None
    history: deque[Action] = field(default_factory=lambda: deque(maxlen=20))


class ComputerUse:
    def __init__(self, clock: Callable[[], datetime], elapsed: Callable[[], float],
                 live: Callable[[UUID], bool], capture: Callable[[UUID], UUID | None],
                 event: Callable[[str, UUID], None], opener=open_workspace) -> None:
        self.clock, self.elapsed, self.live, self.capture = clock, elapsed, live, capture
        self.event, self.opener = event, opener
        self.current: Workbench | None = None
        self.retired: tuple[UUID, list[dict]] | None = None
        self.replay: tuple[UUID, set[UUID]] | None = None
        self.lock = asyncio.Lock()
        self.sequence: UUID | None = None
        self.opening: tuple[UUID, asyncio.Task] | None = None

    def status(self, session_id: UUID) -> dict:
        workspace = self.current
        if not workspace or workspace.session_id != session_id:
            return {"phase": "opening" if self.opening and self.opening[0] == session_id else "disabled",
                    "supported": sorted(SUPPORTED),
                    "history": self.retired[1] if self.retired and self.retired[0] == session_id else []}
        return {"phase": workspace.phase, "target_id": str(workspace.target_id),
                "target_title": workspace.window.title, "shortcut_active": workspace.window.shortcut_active,
                "window_open": workspace.window.is_open(), "capture_id": str(workspace.capture_id) if workspace.capture_id else None,
                "remaining_seconds": max(0, int(workspace.expires - self.elapsed())), "supported": sorted(SUPPORTED),
                "allowed": sorted(workspace.allowed), "history": [action.public() for action in reversed(workspace.history)]}

    async def prepare(self, entry: Prepare) -> None:
        async with self.lock:
            if self.current is not None or self.opening is not None:
                raise GatewayError("computer_busy", "Close the existing Workbench first.", 409)
            if not self.live(entry.session_id):
                raise GatewayError("computer_live", "An active owner Live session is required.", 403)
            task = asyncio.create_task(self.opener(entry.shortcut))
            self.opening = (entry.session_id, task)
        try:
            window = await task
        except asyncio.CancelledError:
            async with self.lock:
                if self.opening == (entry.session_id, task):
                    self.opening = None
            return
        except (OSError, RuntimeError, ValueError, TimeoutError) as error:
            async with self.lock:
                if self.opening == (entry.session_id, task):
                    self.opening = None
            raise GatewayError("computer_workspace", "The Windows Workbench could not open.", 503) from error
        async with self.lock:
            if self.opening != (entry.session_id, task):
                await window.close()
                return
            self.opening = None
            if not self.live(entry.session_id) or self.current is not None:
                await window.close()
                return
            self.current = Workbench(entry.session_id, uuid4(), window)
            self.retired = None
            if not self.replay or self.replay[0] != entry.session_id:
                self.replay = (entry.session_id, set())

    async def authorize(self, entry: Permission) -> None:
        async with self.lock:
            workspace = self.require(entry.session_id)
            if workspace.target_id != entry.target_id or self.capture(entry.session_id) != entry.capture_id:
                raise GatewayError("computer_scope", "Share a current window and select your Workbench again.", 403)
            if workspace.task is not None or self.sequence is not None:
                raise GatewayError("computer_busy", "Cancel the current action first.", 409)
            if not frozenset(entry.actions) <= SUPPORTED:
                raise GatewayError("computer_unsupported", "The requested action is outside the Workbench policy.", 422)
            workspace.capture_id = entry.capture_id
            workspace.allowed = frozenset(entry.actions)
            workspace.expires = self.elapsed() + entry.duration_seconds
            workspace.phase = "ready"
            self.event("control_authorized", entry.session_id)

    def require(self, session: UUID) -> Workbench:
        workspace = self.current
        if not workspace or workspace.session_id != session or not workspace.window.is_open() or not self.live(session):
            raise GatewayError("computer_scope", "Open a Workbench in the active owner Live session.", 403)
        return workspace

    def valid(self, workspace: Workbench, margin: int = 0) -> bool:
        return (self.current is workspace and self.live(workspace.session_id) and workspace.window.is_open()
                and workspace.capture_id is not None and workspace.capture_id == self.capture(workspace.session_id)
                and workspace.expires > self.elapsed() + margin)

    def reserve(self, identity: UUID) -> bool:
        if self.sequence is not None or not self.current or self.current.task is not None:
            return False
        self.sequence = identity
        return True

    def release(self, identity: UUID) -> None:
        if self.sequence == identity:
            self.sequence = None

    async def command(self, entry: Command, *, wait: bool = True, sequence: UUID | None = None) -> Action | None:
        intent = plan(entry.instruction)
        if intent and intent.kind == Kind.CANCEL_ACTION:
            await self.stop(entry.session_id, "cancel")
            return None
        async with self.lock:
            workspace = self.require(entry.session_id)
            if self.sequence != sequence:
                raise GatewayError("computer_reserved", "The Workbench is reserved for its active workflow.", 409)
            if isinstance(entry, TargetedCommand) and (entry.target_id != workspace.target_id or
                                                       entry.capture_id != workspace.capture_id):
                raise GatewayError("computer_scope", "The approved Workbench or screen target changed.", 403)
            seen = self.replay[1]
            if entry.request_id in seen:
                raise GatewayError("computer_replay", "This action request has already been used.", 409)
            if not intent or intent.kind not in workspace.allowed or not self.valid(workspace, LEASE_FLOOR + entry.delay_seconds):
                self.event("action_blocked", entry.session_id)
                raise GatewayError("computer_blocked", "Command unavailable for this Workbench permission. Use an allowed target.", 403)
            if workspace.task is not None:
                raise GatewayError("computer_busy", "The current action must finish or be cancelled.", 409)
            if len(seen) >= 80:
                raise GatewayError("computer_limit", "Start a new Live session to submit additional actions.", 429)
            seen.add(entry.request_id)
            action = Action(uuid4(), entry.request_id, intent.kind, intent.expected, self.clock(),
                            workspace.capture_id, workspace.target_id)
            workspace.history.append(action)
            workspace.phase = "waiting" if entry.delay_seconds else "inspecting"
            self.event("action_proposed", action.id)
            workspace.task = asyncio.create_task(self._run(workspace, action, intent, entry.delay_seconds))
            task = workspace.task
        if not wait:
            return action
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            if not task.cancelled():
                await self.stop(entry.session_id, "cancel")
                raise
        return action

    async def _run(self, workspace: Workbench, action: Action, intent: Intent, delay: int) -> None:
        try:
            if delay:
                action.state = "waiting"
                await asyncio.sleep(delay)
            if not self.valid(workspace, LEASE_FLOOR):
                action.state, action.detail = "interrupted", "Permission expired before dispatch."
                self.event("action_cancelled", action.id)
                return
            workspace.phase = "executing"
            action.state = "executing"
            async with asyncio.timeout(PERFORM_SECONDS):
                outcome = await workspace.window.perform(intent)
            action.state = outcome.get("outcome") if outcome.get("outcome") in ("completed", "failed", "unverified") else "unverified"
            for key in ("discovery_ms", "dispatch_ms", "total_ms"):
                value = outcome.get(key)
                if type(value) is int and 0 <= value <= PERFORM_SECONDS * 1000:
                    setattr(action, key, value)
            if outcome.get("submitted") is True:
                self.event("action_validated", action.id)
                self.event("action_submitted", action.id)
            if isinstance(outcome.get("observed_utc"), str):
                try:
                    stamp = datetime.fromisoformat(outcome["observed_utc"])
                    if stamp.utcoffset() is not None:
                        action.observed_utc = stamp
                except ValueError:
                    pass
            if not self.valid(workspace):
                action.state = "unverified"
            if action.state == "completed":
                action.detail = "Observed the expected Workbench result."
                count = outcome.get("pointer_events")
                if action.kind == Kind.INSPECT_RESULT and type(count) is int and 0 <= count <= 100_000:
                    action.detail = f"Workbench reported {count} pointer events."
                self.event("outcome_verified", action.id)
            elif action.state == "failed":
                action.detail = "Target or focus checks rejected this operation."
                self.event("action_failed", action.id)
            else:
                action.detail = "Windows did not confirm the expected result."
                self.event("outcome_unverified", action.id)
        except asyncio.CancelledError:
            action.state, action.detail = "interrupted", "Cancelled. An already submitted effect may remain."
            self.event("action_cancelled", action.id)
            raise
        except (TimeoutError, OSError):
            action.state, action.detail = "unverified", "The Workbench did not confirm the result before timeout."
            self.event("outcome_unverified", action.id)
        finally:
            workspace.task = None
            if workspace.phase in ("executing", "inspecting", "waiting"):
                workspace.phase = "ready" if self.valid(workspace) else "disabled"

    async def expire(self, session_id: UUID) -> None:
        workspace = self.current
        if not workspace or workspace.session_id != session_id:
            return
        if not workspace.window.is_open() or not self.live(session_id):
            await self.stop(session_id, "disable")
        elif workspace.capture_id is not None and not self.valid(workspace):
            await self.stop(session_id, "pause")

    async def stop(self, session_id: UUID, operation: str) -> None:
        async with self.lock:
            if self.opening and self.opening[0] == session_id and operation in ("disable", "emergency"):
                task = self.opening[1]
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                self.opening = None
            workspace = self.current
            if not workspace or workspace.session_id != session_id:
                return
            if operation != "cancel":
                workspace.allowed = frozenset()
                workspace.capture_id = None
                workspace.expires = 0
                workspace.phase = "paused" if operation == "pause" else "disabled"
                self.event("emergency_stop" if operation == "emergency" else "control_revoked", session_id)
            if workspace.task is not None:
                task = workspace.task
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                workspace.task = None
            if operation in ("disable", "emergency"):
                self.retired = (session_id, [action.public() for action in reversed(workspace.history)])
                self.current = None
                await workspace.window.close()
