import asyncio
import os
from time import perf_counter
from uuid import uuid4

import pytest

from backend.automation import Automation, Control, Create
from backend.computer import ComputerUse
from backend.computer_models import Kind, Permission, Prepare
from backend.gateway_models import GatewayError
from tests.test_computer import FakeWorkspace
from tests.test_desktop_voice import until
from tests.test_diagnostics import NOW


async def setup(workspace, opener=None):
    capture, identity = uuid4(), uuid4()
    events = []
    async def open_fixture(_):
        return workspace
    clock = asyncio.get_running_loop().time
    computer = ComputerUse(lambda: NOW, clock, lambda item: item == identity, lambda _: capture,
                           lambda *args: None, opener or open_fixture)
    await computer.prepare(Prepare(session_id=identity, approved=True))
    await computer.authorize(Permission(session_id=identity, approved=True, target_id=computer.current.target_id,
        capture_id=capture, actions=[Kind.CLICK_ELEMENT, Kind.WAIT_FOR_ELEMENT, Kind.SELECT_ELEMENT],
        duration_seconds=120))
    return Automation(computer, clock, lambda event, _: events.append(event)), identity, events


def test_workflow_approval_verified_steps_and_replay():
    async def run():
        window = FakeWorkspace()
        engine, session, events = await setup(window)
        for objective in ("Click Allow and launch PowerShell", "Open Chrome and submit a form"):
            with pytest.raises(GatewayError):
                engine.create(Create(session_id=session, request_id=uuid4(), objective=objective))
        entry = Create(session_id=session, request_id=uuid4(), objective="Open Settings and select Details")
        with pytest.raises(GatewayError):
            engine.create(entry.model_copy(update={"max_steps": 2}))
        task = engine.create(entry)
        assert not window.calls and task.phase == "awaiting_authorization"
        approve = Control(session_id=session, task_id=task.id, operation="approve", confirmed=True)
        with pytest.raises(GatewayError):
            await engine.control(approve.model_copy(update={"confirmed": False}))
        await engine.control(approve)
        await until(lambda: task.worker is None)
        assert task.phase == "completed" and task.results == ["verified"] * 3
        assert events.count("step_verified") == 3 and engine.computer.sequence is None
        with pytest.raises(GatewayError):
            engine.create(entry)
        with pytest.raises(GatewayError):
            await engine.control(approve)
        await engine.close(session)
        assert engine.status(session) is None and engine.seen is None
    asyncio.run(run())


def test_workflow_pauses_at_verified_boundary_and_cancels_in_flight():
    async def run():
        window = FakeWorkspace()
        engine, session, _ = await setup(window)
        window.pending = asyncio.Event()
        task = engine.create(Create(session_id=session, request_id=uuid4(), objective="review workbench tabs"))
        def ctl(operation):
            return Control(session_id=session, task_id=task.id, operation=operation, confirmed=True)
        await engine.control(ctl("approve"))
        await until(lambda: len(window.calls) == 1)
        await engine.control(ctl("pause"))
        window.pending.set()
        await until(lambda: task.phase == "paused")
        assert task.results == ["verified"]
        window.pending = asyncio.Event()
        await engine.control(ctl("resume"))
        await until(lambda: len(window.calls) == 2)
        await engine.cancel(session)
        assert task.phase == "cancelled" and task.results == ["verified"] and engine.computer.sequence is None
    asyncio.run(run())


def test_unverified_step_stops_without_retry():
    class FailsVerification(FakeWorkspace):
        async def perform(self, command):
            await super().perform(command)
            return {"outcome": "unverified"} if len(self.calls) == 2 else self.result
    async def run():
        window = FailsVerification()
        engine, session, _ = await setup(window)
        task = engine.create(Create(session_id=session, request_id=uuid4(), objective="open settings and select details"))
        await engine.control(Control(session_id=session, task_id=task.id, operation="approve", confirmed=True))
        await until(lambda: task.worker is None)
        assert len(window.calls) == 2 and task.phase == "partially_completed"
        assert task.results == ["verified", "unverified"]
    asyncio.run(run())


def test_real_windows_workflow():
    if os.name != "nt" or os.getenv("TRION_VERIFY_AUTOMATION_NATIVE") != "1":
        pytest.skip("Opt-in disposable Windows Workbench")
    from backend.computer_windows import open_workspace
    async def run():
        engine, session, _ = await setup(None, open_workspace)
        try:
            start = perf_counter()
            task = engine.create(Create(session_id=session, request_id=uuid4(), objective="open settings and select details"))
            planning = (perf_counter() - start) * 1000
            await engine.control(Control(session_id=session, task_id=task.id, operation="approve", confirmed=True))
            await until(lambda: task.worker is None, seconds=25)
            assert task.phase == "completed" and task.results == ["verified"] * 3
            print(f"planning_ms={planning:.2f} workflow_wall_ms={(perf_counter()-start)*1000:.0f}")
        finally:
            await engine.cancel(session)
            await engine.computer.stop(session, "disable")
    asyncio.run(run())
