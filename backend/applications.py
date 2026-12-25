"""One explicit, ephemeral application task per Live session."""
import asyncio
import operator
import re
import psutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol
from urllib.parse import quote_plus
from uuid import UUID, uuid4

from pydantic import Field, StrictStr

from backend.desktop_actions import WindowsActions
from backend.gateway_models import GatewayError
from backend.live_models import SessionInput
from backend.vision import SECRET

App = Literal["calculator", "notepad", "edge", "chrome", "vscode"]
PUBLIC_PAGES = frozenset({"https://www.python.org/", "https://www.microsoft.com/", "https://www.wikipedia.org/"})
OPERATORS = {"+": ("plus", operator.add), "-": ("minus", operator.sub), "*": ("multiply", operator.mul)}
LEASE = 90
STEP_TIMEOUT = 12


class Proposal(SessionInput):
    request_id: UUID
    app: App
    operation: Literal["calculate", "edit", "navigate", "search"]
    value: StrictStr = Field(min_length=1, max_length=160)
    inspect: bool = Field(default=False, strict=True)


class Control(SessionInput):
    task_id: UUID
    operation: Literal["approve", "pause", "resume", "cancel"]
    confirmed: bool = Field(default=False, strict=True)


@dataclass(frozen=True)
class Step:
    operation: str
    expected: str
    value: str = ""
    result: str = ""


class Adapter(Protocol):
    async def launch(self) -> dict: ...
    async def perform(self, step: Step) -> dict: ...
    async def close(self) -> None: ...


def plan(entry: Proposal) -> tuple[Step, ...]:
    text = entry.value.strip()
    if not text or SECRET.search(text) or not all(ch.isprintable() for ch in text):
        raise GatewayError("app_input", "Use short, non-sensitive printable text.", 422)
    if entry.app == "calculator" and entry.operation == "calculate" and not entry.inspect:
        match = re.fullmatch(r"([0-9]{1,2}) *([+*-]) *([0-9]{1,2})", text)
        if match:
            left, op, right = match.groups()
            name, calculate = OPERATORS[op]
            expected = str(calculate(int(left), int(right)))
            return (Step("number", "Verify first operand", str(int(left)), "0"),
                    Step("operator", "Select " + name, name, str(int(left))),
                    Step("number", "Verify second operand", str(int(right)), str(int(left))),
                    Step("equals", "Verify display equals " + expected, "equal", expected))
    if entry.app in ("notepad", "vscode") and entry.operation == "edit" and not entry.inspect:
        return (Step("focus", "Verify empty editor and focus"),
                Step("insert", "Insert and verify text", text),
                Step("select", "Select inserted text", text, text),
                Step("replace", "Verify edited text", text + "!", text))
    if entry.app in ("chrome", "edge"):
        if entry.operation == "navigate" and text in PUBLIC_PAGES:
            url = text
        elif entry.operation == "search" and re.fullmatch(r"[a-zA-Z0-9 ._-]{1,80}", text):
            url = "https://www.google.com/search?q=" + quote_plus(text)
        else:
            raise GatewayError("app_destination", "Choose an approved HTTPS page or a simple search.", 422)
        steps = (Step("navigate", "Verify exact destination", url),)
        if entry.inspect:
            steps += (Step("read", "Read visible page text", url),)
        return steps
    raise GatewayError("app_unsupported", "Choose a supported application and operation.", 422)


@dataclass
class Task:
    entry: Proposal
    steps: tuple[Step, ...]
    executable: Path
    id: UUID = field(default_factory=uuid4)
    phase: str = "awaiting_authorization"
    index: int = 0
    deadline: float = 0
    pause: bool = False
    detail: str = ""
    result: str = ""
    identity: dict = field(default_factory=dict)
    adapter: Adapter | None = None
    worker: asyncio.Task | None = None

    def public(self) -> dict:
        return {"id": str(self.id), "app": self.entry.app, "operation": self.entry.operation,
                "value": self.entry.value, "inspect": self.entry.inspect, "phase": self.phase,
                "index": self.index, "detail": self.detail, "result": self.result, "identity": self.identity,
                "pause_requested": self.pause, "steps": [
                    {"expected": step.expected, "verified": i < self.index} for i, step in enumerate(self.steps)]}


class Applications:
    def __init__(self, valid: Callable[[UUID], bool], clock: Callable[[], float], factory=None):
        self.valid, self.clock = valid, clock
        self.current: Task | None = None
        self.seen: set[UUID] = set()
        self.registry = WindowsActions(Path.cwd())
        self.factory = factory
        self.inventory: dict[str, bool] = {}
        self.next_probe = 0.

    def discover(self) -> dict:
        if not self.inventory or self.clock() >= self.next_probe:
            self.inventory = {name: bool(self.registry.resolve(name)) for name in ("calculator", "notepad", "edge", "chrome", "vscode")}
            self.next_probe = self.clock() + 60
        return self.inventory

    def status(self, session: UUID) -> dict | None:
        task = self.current
        return task.public() if task and task.entry.session_id == session else None

    def create(self, entry: Proposal) -> Task:
        if not self.valid(entry.session_id) or self.current and self.current.phase in (
                "executing", "paused", "awaiting_authorization"):
            raise GatewayError("app_busy", "Finish the current task or start a new Live session.", 409)
        if entry.request_id in self.seen or len(self.seen) >= 32:
            raise GatewayError("app_replay", "Use a fresh request within the session limit.", 409)
        steps = plan(entry)
        if entry.app == "vscode":
            raise GatewayError("app_unsupported", "This VS Code editor did not expose a verified writable control.", 422)
        path = self.registry.resolve(entry.app)
        if not path:
            raise GatewayError("app_missing", "The application is unavailable.", 409)
        self.seen.add(entry.request_id)
        self.current = Task(entry, steps, Path(path), deadline=self.clock() + 30)
        return self.current

    def permitted(self, task: Task) -> bool:
        return (self.current is task and self.valid(task.entry.session_id) and self.clock() < task.deadline
                and self.registry.resolve(task.entry.app) == str(task.executable))

    async def control(self, entry: Control) -> None:
        task = self.current
        if not task or entry.task_id != task.id or entry.session_id != task.entry.session_id:
            raise GatewayError("app_target", "Task identity changed.", 403)
        if entry.operation == "cancel":
            await self.cancel(entry.session_id)
            return
        if not self.permitted(task):
            await self.cancel(entry.session_id)
            raise GatewayError("app_expired", "The application permission expired.", 403)
        if entry.operation == "pause" and task.phase == "executing":
            task.pause = True
            return
        expected = {"approve": "awaiting_authorization", "resume": "paused"}.get(entry.operation)
        if not entry.confirmed or task.phase != expected or task.worker:
            raise GatewayError("app_confirmation", "Confirm the exact application task.", 403)
        if entry.operation == "approve":
            task.deadline = self.clock() + LEASE
        task.phase = "executing"
        task.pause = False
        task.worker = asyncio.create_task(self.run(task))

    async def run(self, task: Task) -> None:
        try:
            if not self.permitted(task):
                raise PermissionError
            if task.adapter is None:
                from backend.application_windows import adapter
                task.adapter = (self.factory or adapter)(task.entry.app, task.executable)
                async with asyncio.timeout(STEP_TIMEOUT):
                    task.identity = await task.adapter.launch()
            while task.index < len(task.steps):
                if not self.permitted(task):
                    raise PermissionError
                if task.pause:
                    task.phase = "paused"
                    return
                step = task.steps[task.index]
                async with asyncio.timeout(min(STEP_TIMEOUT, task.deadline - self.clock())):
                    outcome = await task.adapter.perform(step)
                if not self.permitted(task) or not outcome.get("verified"):
                    raise PermissionError
                task.result = outcome.get("result", "")[:600]
                task.index += 1
            task.phase, task.detail = "completed", "All steps verified."
        except asyncio.CancelledError:
            task.phase, task.detail = "cancelled", "Stopped. A submitted step may remain."
            raise
        except (OSError, RuntimeError, ValueError, TimeoutError, psutil.Error):
            task.phase, task.detail = "failed", "Stopped. Check the target, focus and expected result."
        finally:
            try:
                if task.phase != "paused":
                    await self.release(task)
            finally:
                task.worker = None

    async def release(self, task: Task) -> None:
        if task.adapter:
            target, task.adapter = task.adapter, None
            try:
                await target.close()
            except (OSError, RuntimeError, TimeoutError, psutil.Error):
                task.detail = "Application cleanup could not be verified."
                task.phase = "failed"

    async def cancel(self, session: UUID) -> None:
        task = self.current
        if not task or task.entry.session_id != session:
            return
        if task.worker and not task.worker.done():
            task.worker.cancel()
            await asyncio.gather(task.worker, return_exceptions=True)
        if task.phase in ("paused", "awaiting_authorization", "executing"):
            task.phase = "cancelled"
        await self.release(task)

    async def expire(self, session: UUID) -> None:
        task = self.current
        if task and task.phase in ("paused", "executing", "awaiting_authorization") and not self.permitted(task):
            await self.cancel(session)

    async def close(self, session: UUID) -> None:
        await self.cancel(session)
        self.current = None
        self.seen.clear()
