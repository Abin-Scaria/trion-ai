import asyncio
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from backend import desktop_actions
from backend.desktop_actions import ActionEngine, ActionError, ActionRequest, Cancellation, Confirmation, WindowsActions, installed
from tests.test_diagnostics import NOW


class FakeWindows:
    def __init__(self):
        self.calls = []

    def resolve(self, target):
        return None if target == "spotify" else "approved"

    async def execute(self, target, _):
        self.calls.append(target)
        return "Test submission."


def test_allowlist_rejects_arbitrary_input_and_paths(database_path: Path):
    with pytest.raises(ValidationError):
        ActionRequest(session_id=uuid4(), target="notepad.exe & calc")
    with pytest.raises(ValidationError):
        ActionRequest(session_id=uuid4(), target="chrome", arguments=["--flag"])
    root = database_path.parent / "approved"
    root.mkdir()
    outside = database_path.parent / "unapproved.exe"
    outside.touch()
    assert installed(outside, root) is None
    assert installed(root / "not-installed.exe", root) is None


def test_sensitive_action_requires_matching_fresh_unused_confirmation_and_cancels():
    async def run():
        session, other = uuid4(), uuid4()
        executor = FakeWindows()
        tick = [0.]
        engine = ActionEngine(executor, lambda: NOW, elapsed=lambda: tick[0], unlocked=lambda: True)
        with pytest.raises(ActionError):
            await engine.propose(ActionRequest(session_id=session, target="shutdown"))
        engine.arm(session)
        request = ActionRequest(session_id=session, target="shutdown")
        proposal = await engine.propose(request)
        assert proposal.action.state == "awaiting_confirmation" and executor.calls == []
        confirmation = Confirmation(**request.model_dump(), action_id=proposal.action.id, challenge=proposal.challenge)
        for wrong in ({"session_id": other}, {"target": "restart"}, {"action_id": uuid4()}, {"challenge": "a" * 32}):
            with pytest.raises(ActionError):
                await engine.confirm(confirmation.model_copy(update=wrong))
        with pytest.raises(ActionError):
            await engine.propose(request)
        result = await engine.confirm(confirmation)
        assert result.state == "countdown"
        with pytest.raises(ActionError):
            await engine.confirm(confirmation)
        assert engine.cancel(Cancellation(session_id=session, action_id=proposal.action.id)).state == "cancelled"
        assert executor.calls == []
        tick[0] += 4
        stale = await engine.propose(ActionRequest(session_id=session, target="restart"))
        tick[0] += 31
        with pytest.raises(ActionError):
            await engine.confirm(Confirmation(session_id=session, target="restart", action_id=stale.action.id,
                                              challenge=stale.challenge))
        await engine.close()
    asyncio.run(run())


def test_mocked_power_checks_desktop_and_preserves_journal(database_path: Path):
    async def run():
        session = uuid4()
        executor = FakeWindows()
        unlocked = [True]
        journal = database_path.parent / "actions.json"
        engine = ActionEngine(executor, lambda: NOW, journal, unlocked=lambda: unlocked[0], countdown=.025)
        engine.arm(session)
        low = await engine.propose(ActionRequest(session_id=session, target="notepad"))
        assert low.action.state == "submitted"
        with pytest.raises(ActionError):
            await engine.propose(ActionRequest(session_id=session, target="spotify"))
        pending = await engine.propose(ActionRequest(session_id=session, target="restart"))
        await engine.confirm(Confirmation(session_id=session, target="restart", action_id=pending.action.id,
                                          challenge=pending.challenge))
        unlocked[0] = False
        await engine.power_task
        assert executor.calls == ["notepad"]
        unlocked[0] = True
        engine.arm(session)
        next_action = await engine.propose(ActionRequest(session_id=session, target="shutdown"))
        await engine.confirm(Confirmation(session_id=session, target="shutdown", action_id=next_action.action.id,
                                          challenge=next_action.challenge))
        await engine.power_task
        assert executor.calls == ["notepad", "shutdown"]
        assert engine.records[-1].state == "submitted"
        await engine.close()
        reopened = ActionEngine(executor, lambda: NOW, journal, unlocked=lambda: True)
        assert len(reopened.records) == 3 and not reopened.status(session).authorized
        assert next_action.challenge not in journal.read_text()
    asyncio.run(run())


def test_power_fails_closed_after_sleep_expiry_and_service_restart(database_path: Path):
    async def run():
        session = uuid4()
        executor = FakeWindows()
        wall = [NOW]
        tick = [0.]
        journal = database_path.parent / "pending.json"
        engine = ActionEngine(executor, lambda: wall[0], journal, elapsed=lambda: tick[0],
                              unlocked=lambda: True, countdown=.05)
        engine.arm(session)

        async def propose():
            entry = ActionRequest(session_id=session, target="restart")
            result = await engine.propose(entry)
            return Confirmation(**entry.model_dump(), action_id=result.action.id, challenge=result.challenge)

        expired = await propose()
        wall[0] += timedelta(seconds=31)
        with pytest.raises(ActionError):
            await engine.confirm(expired)
        tick[0] += 4
        await engine.confirm(await propose())
        task = engine.power_task
        await asyncio.sleep(0)
        # Windows may advance wall time independently of the monotonic clock while asleep.
        wall[0] += timedelta(minutes=6)
        await task
        assert engine.records[-1].state == "cancelled"

        tick[0] += 4
        await engine.confirm(await propose())
        await engine.close()
        reopened = ActionEngine(executor, lambda: wall[0], journal, unlocked=lambda: True)
        assert reopened.records[-1].state == "cancelled"
        assert reopened.pending is None and not reopened.status(session).authorized
        assert executor.calls == []
        await reopened.close()

    asyncio.run(run())


def test_windows_executor_uses_fixed_non_forced_power_flags_and_registered_targets(monkeypatch, database_path):
    calls = []

    def popen(argv, **kwargs):
        assert not kwargs.get("shell")
        calls.append(argv)
        return SimpleNamespace(wait=lambda timeout: 0)

    monkeypatch.setattr(desktop_actions.subprocess, "Popen", popen)
    monkeypatch.setattr(desktop_actions.os, "startfile", lambda target: calls.append(target), raising=False)
    executor = WindowsActions(database_path.parent)
    system = str(database_path.parent)
    subprocess_path = str(Path(system) / "shutdown.exe")

    async def run():
        await executor.execute("shutdown", system)
        await executor.execute("restart", system)
        application = str(Path(system) / "calc.exe")
        await executor.execute("calculator", application)
        for target in ("python_site", "microsoft_site", "project"):
            approved = executor.resolve(target)
            assert approved is not None
            await executor.execute(target, approved)
        assert calls == [
            [subprocess_path, "/s", "/t", "0"],
            [subprocess_path, "/r", "/t", "0"],
            [application],
            "https://www.python.org/",
            "https://www.microsoft.com/",
            system,
        ]

    asyncio.run(run())
