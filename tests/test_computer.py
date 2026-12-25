import asyncio
import ctypes
import json
import os
import sqlite3
from contextlib import closing
from time import perf_counter
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.api import Settings, create_app
from backend.computer import ComputerUse
from backend.computer_models import Command, Kind, Permission, Prepare, plan
from backend.computer_windows import open_workspace
from backend.gateway_models import GatewayError
from backend.live_models import Start, Text
from backend.live_service import Live
from backend.memory_access import key_path
from backend.vision import Permission as VisionPermission, Selected
from tests.test_desktop_voice import make, until
from tests.test_diagnostics import NOW, sample
from tests.test_gateway import build


class FakeWorkspace:
    title = "Disposable Workbench"
    shortcut_active = False

    def __init__(self):
        self.open = True
        self.calls = []
        self.pending = None
        self.result = {"outcome": "completed", "discovery_ms": 2, "dispatch_ms": 4, "total_ms": 8, "submitted": True}

    def is_open(self):
        return self.open

    async def close(self):
        self.open = False

    async def perform(self, command):
        self.calls.append(command)
        if self.pending:
            await self.pending.wait()
        return self.result


def test_policy_rejects_commands_shortcuts_and_private_text():
    for value in ("Click that button", "Click Allow", "Click 50 15", "Ctrl+Shift+Enter", "Press Win+R",
                  "Open a new browser tab", "Invoke the payment button", "Run powershell", "Type API key: test",
                  "click Settings and click Settings"):
        assert plan(value) is None
    assert plan("Please click the Settings button.").kind == Kind.CLICK_ELEMENT
    assert plan("Type Fixture Note").value == "Fixture Note"


def test_scope_replay_exclusive_execution_and_emergency():
    async def run():
        session, capture = uuid4(), uuid4()
        tick = [0.]
        scope = [capture]
        desktop = [True]
        output = []
        window = FakeWorkspace()
        async def opener(_):
            return window
        system = ComputerUse(lambda: NOW, lambda: tick[0], lambda key: key == session and desktop[0],
                             lambda key: scope[0], lambda event, _: output.append(event), opener)
        await system.prepare(Prepare(session_id=session, approved=True))
        target = system.current.target_id
        permit = Permission(session_id=session, approved=True, target_id=target, capture_id=capture,
                            actions=[Kind.CLICK_ELEMENT, Kind.TYPE_TEXT], duration_seconds=25)
        click = Command(session_id=session, request_id=uuid4(), instruction="Click Settings")
        with pytest.raises(GatewayError, match="unavailable"):
            await system.command(click)
        with pytest.raises(GatewayError, match="Workbench again"):
            await system.authorize(permit.model_copy(update={"target_id": uuid4()}))
        await system.authorize(permit)
        action = await system.command(click)
        assert action.state == "completed"
        assert action.public()["risk"] == "low"
        with pytest.raises(GatewayError, match="already"):
            await system.command(click)
        with pytest.raises(GatewayError, match="unavailable"):
            await system.command(Command(session_id=session, request_id=uuid4(), instruction="Press Enter"))
        scope[0] = uuid4()
        await system.expire(session)
        assert system.status(session)["phase"] == "paused"
        with pytest.raises(GatewayError):
            await system.authorize(permit)
        await system.authorize(permit.model_copy(update={"capture_id": scope[0]}))
        tick[0] = 26
        with pytest.raises(GatewayError):
            await system.command(Command(session_id=session, request_id=uuid4(), instruction="Click Settings"))
        await system.authorize(permit.model_copy(update={"capture_id": scope[0]}))
        window.pending = asyncio.Event()
        next_click = click.model_copy(update={"request_id": uuid4()})
        task = asyncio.create_task(system.command(next_click))
        await until(lambda: len(window.calls) == 2)
        with pytest.raises(GatewayError, match="must finish"):
            await system.command(click.model_copy(update={"request_id": uuid4()}))
        await system.stop(session, "emergency")
        assert (await task).state == "interrupted" and not window.open
        assert system.status(session)["history"][0]["state"] == "interrupted"
        assert {"action_blocked", "action_validated", "outcome_verified", "control_revoked", "emergency_stop"} <= set(output)
    asyncio.run(run())


def test_workbench_http_owner_vision_and_sanitized_activity(database_path):
    app = create_app(Settings(database_path=database_path, disk_volume="C:\\"), collect=lambda: (sample(), []), clock=lambda: NOW)
    window = FakeWorkspace()
    async def opener(_):
        return window
    root = "/api/v1/live"
    computer = root + "/computer"
    vision = root + "/vision"
    session = {"session_id": str(uuid4())}
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        app.state.desktop.actions.unlocked = lambda: True
        app.state.live.computer.opener = opener
        owner = {"X-TRION-Memory-Key": key_path(database_path).read_text().strip()}
        assert client.post(computer + "/prepare", json={**session, "approved": True}).status_code == 403
        assert client.post(computer + "/prepare", headers={**owner, "Origin": "https://outside.invalid"},
                           json={**session, "approved": True}).status_code == 403
        assert client.post(root + "/start", headers=owner, json={**session, "speaker_muted": True}).status_code == 200
        assert client.post(computer + "/prepare", headers=owner, json=session).status_code == 422
        prepared = client.post(computer + "/prepare", headers=owner, json={**session, "approved": True}).json()
        grant = {**session, "approved": True, "target_id": prepared["target_id"], "capture_id": str(uuid4()),
                 "actions": ["type_text"]}
        assert client.post(computer + "/authorize", headers=owner, json=grant).status_code == 403
        cap = client.post(vision + "/authorize", headers=owner, json={**session, "approved": True, "surface": "window"}).json()
        assert client.post(vision + "/select", headers=owner, json={**session, "target_id": cap["target_id"],
                           "source": "fixture", "surface": "window"}).status_code == 422
        assert client.post(vision + "/select", headers=owner, json={**session, "target_id": cap["target_id"], "surface": "window",
                           "label": "Disposable fixture"}).status_code == 200
        grant["capture_id"] = cap["target_id"]
        assert client.post(computer + "/authorize", headers=owner, json=grant).status_code == 200
        command = {**session, "request_id": str(uuid4()), "instruction": "Type private-fixture-text",
                   "target_id": grant["target_id"], "capture_id": grant["capture_id"]}
        assert client.post(computer + "/command", headers=owner, json={**command, "x": 1, "y": 2}).status_code == 422
        assert client.post(computer + "/command", headers=owner, json=command).status_code == 202
        assert client.post(computer + "/command", headers=owner, json=command).status_code == 409
        assert client.post(vision + "/stop", headers=owner, json=session).status_code == 200
        assert client.post(computer + "/command", headers=owner, json={**command, "request_id": str(uuid4())}).status_code == 403
        assert client.post(computer + "/control", headers=owner, json={**session, "operation": "emergency"}).status_code == 200
        assert not window.open
        with closing(sqlite3.connect(database_path)) as data:
            activity = repr(data.execute("select * from activity_events where category = 'computer'").fetchall())
        assert "control_authorized" in activity and "emergency_stop" in activity and "private-fixture-text" not in activity


def test_live_recognized_workbench_command_stays_silent_and_visual_input_cannot_act(database_path):
    from tests.test_live import Audio, never_network

    async def run():
        desktop, _, assistant = make(database_path)
        live = Live(desktop, build(database_path, never_network), lambda: NOW)
        audio = live.speech = Audio()
        audio.play.set()
        workspace = FakeWorkspace()
        async def opener(_):
            return workspace
        live.computer.opener = opener
        identity = uuid4()
        try:
            await live.start(Start(session_id=identity, microphone=True, microphone_consent=True))
            await until(lambda: audio.capturing)
            await live.computer.prepare(Prepare(session_id=identity, approved=True))
            await live.vision.authorize(VisionPermission(session_id=identity, approved=True, surface="window"))
            cap = live.vision.grant.target_id
            await live.vision.select(Selected(session_id=identity, target_id=cap, surface="window", label="Disposable fixture"))
            await live.computer.authorize(Permission(session_id=identity, approved=True, target_id=live.computer.current.target_id,
                                                     capture_id=cap, actions=[Kind.CLICK_ELEMENT]))
            audio.input.put_nowait("Click Settings")
            await until(lambda: len(workspace.calls) == 1 and audio.capturing)
            assert audio.output.empty()
            await live.text(Text(session_id=identity, request_id=uuid4(), text="Click Settings", visual=True))
            await until(lambda: live.vision.grant.request)
            assert len(workspace.calls) == 1
        finally:
            await live.close()
            await desktop.close()
            await assistant.close()
    asyncio.run(run())


def test_native_workbench_with_window_scoped_messages():
    if os.name != "nt" or os.environ.get("TRION_VERIFY_COMPUTER_NATIVE") != "1":
        pytest.skip("Opt-in Windows test creates and interacts only with its own Workbench")
    async def run():
        workspace = await open_workspace("ctrl_shift_f11")
        measurements = {}
        try:
            for instruction in ("click settings", "wait for settings", "select details", "scroll down", "focus notes",
                                "type Fixture Note", "press enter", "click pointer test", "double click pointer test",
                                "right click pointer test"):
                start = perf_counter()
                result = await workspace.perform(plan(instruction))
                assert result["outcome"] == "completed", instruction
                measurements[instruction] = round((perf_counter() - start) * 1000, 1)
            # Targeted, disposable WM_HOTKEY. No global key injection or user input.
            user = ctypes.windll.user32
            user.PostMessageW.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t)
            start = perf_counter()
            assert user.PostMessageW(workspace.hwnd, 0x312, 23, 0)
            await until(lambda: not workspace.is_open())
            measurements["stop_message_ms"] = round((perf_counter() - start) * 1000, 1)
            print(json.dumps({"shortcut_registered": workspace.shortcut_active, "wall_ms": measurements}))
        finally:
            await workspace.close()
    asyncio.run(run())
