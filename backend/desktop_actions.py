"""Windows targets and explicitly leased, single-use action authorization."""
import asyncio
import ctypes
import hmac
import os
import secrets
import subprocess
from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from time import monotonic
from typing import Literal
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, Field, TypeAdapter

Target = Literal["chrome", "edge", "vscode", "calculator", "notepad", "spotify", "whatsapp", "python_site",
                 "microsoft_site", "documents", "project", "lock", "shutdown", "restart"]
Kind = Literal["application", "website", "folder", "lock", "shutdown", "restart"]
Status = Literal["requested", "awaiting_confirmation", "authorized", "countdown", "executing", "submitted", "cancelled", "failed"]
TERMINAL = {"submitted", "cancelled", "failed"}
LEASE_SECONDS = 600
CONFIRM_SECONDS = 30
POWER_SECONDS = 20
PACKAGES = {
    "spotify": "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify",
    "whatsapp": "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App",
}


class ActionError(Exception):
    def __init__(self, code: str, detail: str, status: int = 409) -> None:
        self.code, self.detail, self.status = code, detail, status


class SessionInput(BaseModel, extra="forbid"):
    session_id: UUID


class ActionRequest(SessionInput):
    target: Target


class Confirmation(ActionRequest):
    action_id: UUID
    challenge: str = Field(min_length=32, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")


class Cancellation(SessionInput):
    action_id: UUID


class TargetStatus(BaseModel):
    id: Target
    label: str
    kind: Kind
    sensitive: bool
    available: bool


class ActionRecord(BaseModel):
    id: UUID
    target: Target
    label: str
    kind: Kind
    requested_utc: AwareDatetime
    updated_utc: AwareDatetime
    state: Status
    detail: str
    confirmation_expires_utc: AwareDatetime | None = None
    submit_utc: AwareDatetime | None = None


class Proposal(BaseModel):
    action: ActionRecord
    challenge: str | None = None


class ActionStatus(BaseModel):
    authorized: bool
    expires_utc: AwareDatetime | None
    desktop_unlocked: bool
    history_persistent: bool
    targets: list[TargetStatus]
    pending: ActionRecord | None
    confirmation_challenge: str | None = None


def system_directory() -> Path:
    buffer = ctypes.create_unicode_buffer(32768)
    size = ctypes.windll.kernel32.GetSystemDirectoryW(buffer, len(buffer))
    if not 0 < size < len(buffer):
        raise OSError("Windows system directory is unavailable.")
    return Path(buffer.value)


def desktop_unlocked() -> bool:
    """Fail closed unless TRION is in the console's interactive, input-receiving desktop."""
    try:
        user, kernel = ctypes.windll.user32, ctypes.windll.kernel32
        pid_session = ctypes.c_ulong()
        if not kernel.ProcessIdToSessionId(os.getpid(), ctypes.byref(pid_session)):
            return False
        if pid_session.value != kernel.WTSGetActiveConsoleSessionId():
            return False
        user.OpenInputDesktop.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        user.OpenInputDesktop.restype = ctypes.c_void_p
        user.GetUserObjectInformationW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p,
                                                   ctypes.c_ulong, ctypes.c_void_p]
        user.CloseDesktop.argtypes = [ctypes.c_void_p]
        handle = user.OpenInputDesktop(0, 0, 0x0001)
        if not handle:
            return False
        try:
            buffer = ctypes.create_unicode_buffer(64)
            needed = ctypes.c_ulong()
            return bool(user.GetUserObjectInformationW(handle, 2, buffer, ctypes.sizeof(buffer),
                                                        ctypes.byref(needed))) and buffer.value.casefold() == "default"
        finally:
            user.CloseDesktop(handle)
    except (AttributeError, OSError):
        return False


def installed(path: Path, root: Path) -> str | None:
    try:
        resolved = path.resolve(strict=True)
        if (resolved.is_file() and resolved.is_relative_to(root.resolve(strict=True))
                and os.path.normcase(str(resolved)) == os.path.normcase(str(path.absolute()))):
            return str(resolved)
    except OSError:
        pass
    return None


REGISTRY: dict[Target, tuple[str, Kind]] = {
    "chrome": ("Google Chrome", "application"), "edge": ("Microsoft Edge", "application"),
    "vscode": ("Visual Studio Code", "application"), "calculator": ("Calculator", "application"),
    "notepad": ("Notepad", "application"), "spotify": ("Spotify", "application"),
    "whatsapp": ("WhatsApp", "application"), "python_site": ("Python website", "website"),
    "microsoft_site": ("Microsoft website", "website"), "documents": ("Documents", "folder"),
    "project": ("TRION project", "folder"), "lock": ("Lock this Windows session", "lock"),
    "shutdown": ("Shut down this computer", "shutdown"), "restart": ("Restart this computer", "restart"),
}


class WindowsActions:
    def __init__(self, project: Path) -> None:
        self.project = project
        self.packages: set[str] = set()

    def resolve(self, target: Target) -> str | None:
        if target in ("lock", "restart", "shutdown"):
            return str(system_directory())
        if target == "project":
            return str(self.project.resolve()) if self.project.is_dir() else None
        if target == "documents":
            buffer = ctypes.create_unicode_buffer(32768)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buffer) != 0:  # CSIDL_PERSONAL
                return None
            path = Path(buffer.value)
            return str(path.resolve()) if path.is_dir() and not str(path.resolve()).startswith("\\\\") else None
        websites = {"python_site": "https://www.python.org/", "microsoft_site": "https://www.microsoft.com/"}
        if target in websites:
            return websites[target]
        if target in PACKAGES and PACKAGES[target] in self.packages:
            return "shell:AppsFolder\\" + PACKAGES[target]
        if target in ("calculator", "notepad"):
            root = system_directory()
            return installed(root / ("calc.exe" if target == "calculator" else "notepad.exe"), root)
        children = {"chrome": "Google/Chrome/Application/chrome.exe",
                    "edge": "Microsoft/Edge/Application/msedge.exe",
                    "vscode": "Microsoft VS Code/Code.exe"}
        if target in children:
            for key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
                value = os.environ.get(key)
                if not value:
                    continue
                root = Path(value)
                relative = ("Programs/" if key == "LOCALAPPDATA" and target == "vscode" else "") + children[target]
                executable = installed(root / relative, root)
                if executable:
                    return executable
        return None

    async def execute(self, target: Target, destination: str) -> str:
        kind = REGISTRY[target][1]
        if kind == "lock":
            if not ctypes.windll.user32.LockWorkStation():
                raise OSError("Windows declined to lock the workstation.")
            return "Lock request submitted to Windows."
        if kind in ("shutdown", "restart"):
            switch = "/s" if kind == "shutdown" else "/r"
            process = subprocess.Popen(
                [str(Path(destination) / "shutdown.exe"), switch, "/t", "0"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000,
            )
            try:
                if await asyncio.to_thread(process.wait, 5):
                    raise OSError("Windows declined the power request.")
            except subprocess.TimeoutExpired:
                raise OSError("Windows submission could not be verified.") from None
            return "Non-forced request accepted by Windows. Completion is unverified."
        if kind == "application" and not destination.startswith("shell:AppsFolder\\"):
            subprocess.Popen([destination], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
            return "Windows created the registered application process. Window readiness is unverified."
        os.startfile(destination)
        return "Open request submitted to Windows. Result is unverified."


RECORDS = TypeAdapter(list[ActionRecord])


class ActionEngine:
    def __init__(self, executor: WindowsActions, clock: Callable[[], datetime], journal: Path | None = None,
                 *, elapsed: Callable[[], float] = monotonic, unlocked: Callable[[], bool] = desktop_unlocked,
                 countdown: float = POWER_SECONDS, activity: Callable[[UUID, str], None] | None = None) -> None:
        self.activity = activity
        self.executor, self.clock, self.journal = executor, clock, journal
        self.elapsed, self.unlocked, self.countdown = elapsed, unlocked, countdown
        self.session: UUID | None = None
        self.expires = 0.
        self.expiry_utc: datetime | None = None
        self.records: deque[ActionRecord] = deque(maxlen=64)
        self.persistent = journal is not None
        self.pending: ActionRecord | None = None
        self.challenge: str | None = None
        self.challenge_due = 0.
        self.power_task: asyncio.Task | None = None
        self._execution = asyncio.Lock()
        self.recent: tuple[Target, float] | None = None
        if journal and journal.is_file():
            try:
                with journal.open("rb") as source:
                    raw = source.read(65537)
                if len(raw) > 65536:
                    raise ValueError
                self.records.extend(RECORDS.validate_json(raw)[-64:])
                for record in self.records:
                    if record.state not in TERMINAL:
                        uncertain = record.state == "executing"
                        record.state = "failed" if uncertain else "cancelled"
                        record.detail = ("Previous service stopped during Windows submission. Result is unknown."
                                         if uncertain else "Previous service stopped before submission.")
                        record.updated_utc = clock()
                self._save()
            except (OSError, ValueError):
                self.persistent = False

    def _save(self) -> None:
        if self.journal and self.persistent:
            try:
                temporary = self.journal.with_suffix(".tmp")
                temporary.write_bytes(RECORDS.dump_json(list(self.records)))
                temporary.replace(self.journal)
            except OSError:
                self.persistent = False

    def _update(self, record: ActionRecord, state: Status, detail: str) -> None:
        record.state, record.detail, record.updated_utc = state, detail, self.clock()
        self._save()
        if self.activity:
            self.activity(record.id, state)

    def authorized(self, session: UUID) -> bool:
        return self.session == session and self.elapsed() < self.expires and self.unlocked()

    def arm(self, session: UUID) -> None:
        if not self.unlocked():
            raise ActionError("desktop_locked", "An unlocked local Windows desktop is required.", 403)
        self.disarm()
        self.session, self.expires = session, self.elapsed() + LEASE_SECONDS
        self.expiry_utc = self.clock() + timedelta(seconds=LEASE_SECONDS)

    def disarm(self) -> None:
        self.session, self.expiry_utc, self.expires = None, None, 0
        if self.pending and self.pending.state in ("awaiting_confirmation", "countdown"):
            self._update(self.pending, "cancelled", "Action authorization ended before Windows submission.")
            self.pending, self.challenge = None, None
            if self.power_task:
                self.power_task.cancel()

    def require(self, session: UUID) -> None:
        if not self.authorized(session):
            raise ActionError("action_disarmed", "Enable actions within an unlocked owner session first.", 403)

    def expire(self) -> None:
        if self.session and not self.authorized(self.session):
            self.disarm()
        if (self.pending and self.pending.state == "awaiting_confirmation"
                and (self.elapsed() >= self.challenge_due
                     or self.clock() >= self.pending.confirmation_expires_utc)):
            self._update(self.pending, "cancelled", "The confirmation window expired.")
            self.pending, self.challenge = None, None

    def status(self, session: UUID) -> ActionStatus:
        self.expire()
        approved = self.authorized(session)
        return ActionStatus(authorized=approved, expires_utc=self.expiry_utc if approved else None,
                            desktop_unlocked=self.unlocked(), history_persistent=self.persistent,
                            targets=[TargetStatus(id=target, label=label, kind=kind,
                                                  sensitive=kind in ("lock", "shutdown", "restart"),
                                                  available=self.executor.resolve(target) is not None)
                                     for target, (label, kind) in REGISTRY.items()],
                            pending=self.pending.model_copy() if approved and self.pending else None,
                            confirmation_challenge=self.challenge if approved else None)

    async def propose(self, entry: ActionRequest) -> Proposal:
        self.expire()
        self.require(entry.session_id)
        if self.pending or self._execution.locked():
            raise ActionError("action_pending", "Resolve the pending desktop action first.")
        destination = self.executor.resolve(entry.target)
        if not destination:
            raise ActionError("target_unavailable", "This registered target is unavailable.")
        label, kind = REGISTRY[entry.target]
        if self.recent and self.recent[0] == entry.target and self.elapsed() - self.recent[1] < 2:
            raise ActionError("action_duplicate", "A duplicate action was suppressed.")
        self.recent = (entry.target, self.elapsed())
        now = self.clock()
        record = ActionRecord(id=uuid4(), target=entry.target, label=label, kind=kind, requested_utc=now,
                              updated_utc=now, state="requested", detail="Registered target requested.")
        self.records.append(record)
        if kind in ("lock", "shutdown", "restart"):
            self.pending = record
            self.challenge = secrets.token_urlsafe(24)
            self.challenge_due = self.elapsed() + CONFIRM_SECONDS
            record.confirmation_expires_utc = now + timedelta(seconds=CONFIRM_SECONDS)
            self._update(record, "awaiting_confirmation", "Owner confirmation is required. Save unsaved work first.")
            return Proposal(action=record.model_copy(), challenge=self.challenge)
        self._update(record, "authorized", "The current owner lease authorized the registered target.")
        await self._submit(record, entry.session_id)
        return Proposal(action=record.model_copy())

    async def confirm(self, entry: Confirmation) -> ActionRecord:
        self.expire()
        self.require(entry.session_id)
        record = self.pending
        if (not record or record.state != "awaiting_confirmation" or not self.challenge
                or record.id != entry.action_id or record.target != entry.target
                or not hmac.compare_digest(self.challenge, entry.challenge)):
            raise ActionError("invalid_confirmation", "Confirmation is stale, used, or does not match this action.", 403)
        if record.kind in ("shutdown", "restart") and self.elapsed() + self.countdown + 1 >= self.expires:
            raise ActionError("lease_expiring", "Renew owner authorization before confirming a power request.")
        self.challenge = None
        if record.kind == "lock":
            self._update(record, "authorized", "Fresh confirmation received.")
            try:
                await self._submit(record, entry.session_id)
            finally:
                self.pending = None
                self.disarm()
        else:
            record.submit_utc = self.clock() + timedelta(seconds=self.countdown)
            self._update(record, "countdown", "Save your work. Cancel before TRION submits the request to Windows.")
            self.power_task = asyncio.create_task(self._power(record, entry.session_id))
        return record.model_copy()

    async def _power(self, record: ActionRecord, session: UUID) -> None:
        due, previous = self.elapsed() + self.countdown, self.elapsed()
        prior_utc = self.clock()
        try:
            while True:
                now = self.elapsed()
                wall = self.clock()
                if now - previous > 3 or not 0 <= (wall - prior_utc).total_seconds() <= 3 or not self.authorized(session):
                    self._update(record, "cancelled", "Desktop locked, authorization expired, or timer was interrupted.")
                    return
                if now >= due:
                    await self._submit(record, session)
                    return
                previous = now
                prior_utc = wall
                await asyncio.sleep(min(.25, due - now))
        finally:
            if self.pending is record:
                self.pending = None
            if self.power_task is asyncio.current_task():
                self.power_task = None

    def cancel(self, entry: Cancellation) -> ActionRecord:
        self.expire()
        self.require(entry.session_id)
        record = self.pending
        if not record or record.id != entry.action_id or record.state not in ("awaiting_confirmation", "countdown"):
            raise ActionError("not_cancellable", "No matching TRION action can still be cancelled.")
        self._update(record, "cancelled", "Cancelled before Windows submission.")
        self.pending, self.challenge = None, None
        if self.power_task:
            self.power_task.cancel()
        return record.model_copy()

    async def _submit(self, record: ActionRecord, session: UUID) -> None:
        async with self._execution:
            if not self.authorized(session):
                self._update(record, "cancelled", "Authorization ended before execution.")
                return
            destination = self.executor.resolve(record.target)
            if not destination:
                self._update(record, "failed", "The registered target became unavailable.")
                return
            self._update(record, "executing", "Submitting the registered action.")
            try:
                detail = await self.executor.execute(record.target, destination)
            except asyncio.CancelledError:
                self._update(record, "failed", "Service stopped during Windows submission. Result is unknown.")
                raise
            except (OSError, ValueError):
                self._update(record, "failed", "Windows did not confirm submission of this registered action.")
            else:
                self._update(record, "submitted", detail)

    async def close(self) -> None:
        task = self.power_task
        self.disarm()
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
