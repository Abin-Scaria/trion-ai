"""Reviewable local Workbench sequences. Screens and model output never supply instructions."""
import asyncio
from dataclasses import dataclass, field
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import Field, StringConstraints

from backend.computer import ComputerUse
from backend.computer_models import TargetedCommand, plan
from backend.gateway_models import GatewayError
from backend.live_models import SessionInput

MAX_STEPS = 4


class Create(SessionInput):
    request_id: UUID
    objective: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=220)]
    max_steps: int = Field(default=MAX_STEPS, ge=2, le=MAX_STEPS, strict=True)
    seconds: int = Field(default=40, ge=20, le=60, strict=True)


class Control(SessionInput):
    task_id: UUID
    operation: Literal["approve", "pause", "resume", "cancel"]
    confirmed: bool = Field(default=False, strict=True)


def workflow(text: str) -> tuple[str, tuple[str, ...]] | None:
    normalized = " ".join(text.lower().split()).rstrip(".")
    if normalized in {"open settings and select details", "open settings then select details"}:
        return "Settings and Details", ("click settings", "wait for settings", "select details")
    if normalized in {"review workbench tabs", "visit overview then details"}:
        return "Review Workbench tabs", ("select overview", "select details")
    if normalized == "scroll down and select details":
        return "Scroll and select Details", ("scroll down", "select details")
    prefix = "write notes: "
    if normalized.startswith(prefix):
        note = text.partition(":")[2].strip()
        if plan("type " + note):
            return "Write temporary Notes", ("focus notes", "type " + note)
    return None


@dataclass
class Workflow:
    id: UUID
    session: UUID
    target: UUID
    capture: UUID
    label: str
    commands: tuple[str, ...]
    seconds: int
    phase: str = "awaiting_authorization"
    index: int = 0
    results: list[str] = field(default_factory=list)
    pause_requested: bool = False
    deadline: float = 0
    worker: asyncio.Task | None = None

    def public(self) -> dict:
        return {"id": str(self.id), "label": self.label, "target_id": str(self.target), "phase": self.phase,
                "seconds": self.seconds, "index": self.index, "pause_requested": self.pause_requested,
                "steps": [{"kind": plan(command).kind, "expected": plan(command).expected,
                           "outcome": self.results[i] if i < len(self.results) else "pending"}
                          for i, command in enumerate(self.commands)]}


class Automation:
    def __init__(self, computer: ComputerUse, elapsed, event):
        self.computer, self.elapsed, self.event = computer, elapsed, event
        self.current: Workflow | None = None
        self.seen: tuple[UUID, set[UUID]] | None = None

    def status(self, session: UUID) -> dict | None:
        return self.current.public() if self.current and self.current.session == session else None

    def create(self, entry: Create) -> Workflow:
        if self.current and self.current.phase in ("awaiting_authorization", "executing", "paused"):
            raise GatewayError("automation_busy", "Finish or cancel the previous task.", 409)
        workspace = self.computer.require(entry.session_id)
        template = workflow(entry.objective)
        if not template or len(template[1]) > entry.max_steps:
            raise GatewayError("automation_plan", "Choose a supported Workbench objective within the step limit.", 422)
        if not self.computer.valid(workspace) or any(plan(item).kind not in workspace.allowed for item in template[1]):
            raise GatewayError("automation_scope", "Grant each required Workbench action before planning.", 403)
        if not self.seen or self.seen[0] != entry.session_id:
            self.seen = (entry.session_id, set())
        if entry.request_id in self.seen[1] or len(self.seen[1]) >= 40:
            raise GatewayError("automation_replay", "Use a fresh request or start a new Live session.", 409)
        self.seen[1].add(entry.request_id)
        self.current = Workflow(uuid4(), entry.session_id, workspace.target_id, workspace.capture_id, *template, entry.seconds)
        self.event("task_created", self.current.id)
        self.event("plan_generated", self.current.id)
        return self.current

    async def control(self, entry: Control) -> None:
        task = self.current
        if not task or task.id != entry.task_id or task.session != entry.session_id:
            raise GatewayError("automation_task", "The task is unavailable.", 404)
        if entry.operation == "cancel":
            await self.cancel(entry.session_id)
        elif entry.operation == "pause" and task.phase == "executing":
            task.pause_requested = True
        elif entry.operation in ("approve", "resume"):
            expected = "awaiting_authorization" if entry.operation == "approve" else "paused"
            if not entry.confirmed or task.phase != expected:
                raise GatewayError("automation_approval", "Confirm this exact task and scope.", 403)
            workspace = self.computer.require(task.session)
            if (not self.computer.valid(workspace, 9) or workspace.target_id != task.target or
                    workspace.capture_id != task.capture or any(plan(s).kind not in workspace.allowed for s in task.commands)):
                raise GatewayError("automation_scope", "The original permission or target changed.", 403)
            if entry.operation == "approve":
                task.deadline = self.elapsed() + task.seconds
            if self.elapsed() >= task.deadline:
                task.phase = "expired"
                raise GatewayError("automation_expired", "Start a new task.", 409)
            if not self.computer.reserve(task.id):
                raise GatewayError("automation_busy", "Finish the current Workbench action first.", 409)
            task.phase = "executing"
            task.pause_requested = False
            self.event("task_authorized" if entry.operation == "approve" else "task_resumed", task.id)
            task.worker = asyncio.create_task(self.run(task))

    async def run(self, task: Workflow) -> None:
        try:
            while task.index < len(task.commands):
                if task.pause_requested:
                    task.phase = "paused"
                    self.event("task_paused", task.id)
                    return
                remaining = task.deadline - self.elapsed()
                if remaining <= 0:
                    task.phase = "expired"
                    return
                try:
                    async with asyncio.timeout(remaining):
                        action = await self.computer.command(TargetedCommand(session_id=task.session, request_id=uuid4(),
                            target_id=task.target, capture_id=task.capture, instruction=task.commands[task.index]),
                            sequence=task.id)
                except GatewayError:
                    task.results.append("blocked")
                    break
                except TimeoutError:
                    task.results.append("unverified")
                    task.phase = "expired"
                    return
                if action.state != "completed":
                    task.results.append(action.state)
                    self.event("step_failed", task.id)
                    break
                task.results.append("verified")
                task.index += 1
                self.event("step_verified", task.id)
            task.phase = ("completed" if task.index == len(task.commands) else "partially_completed" if task.index
                          else "unverified" if "unverified" in task.results else "failed")
            self.event("task_" + task.phase, task.id)
        except asyncio.CancelledError:
            task.phase = "cancelled"
            self.event("task_cancelled", task.id)
            raise
        finally:
            self.computer.release(task.id)
            task.worker = None

    async def cancel(self, session: UUID) -> None:
        task = self.current
        if not task or task.session != session:
            return
        if task.worker:
            worker = task.worker
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
            self.computer.release(task.id)
            task.worker = None
        if task.phase in ("awaiting_authorization", "executing", "paused"):
            task.phase = "cancelled"
            self.event("task_cancelled", task.id)

    async def close(self, session: UUID) -> None:
        await self.cancel(session)
        if self.current and self.current.session == session:
            self.current = None
        if self.seen and self.seen[0] == session:
            self.seen = None
