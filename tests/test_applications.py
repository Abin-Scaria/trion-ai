"""Independent application task authorization and disposable native checks."""
import asyncio
import os
import time
from types import SimpleNamespace
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.api import Settings, create_app
from backend.applications import Applications, Control, Proposal, plan
from backend.application_windows import NativeAdapter
from backend.application_browser import BrowserAdapter
from backend.desktop_actions import WindowsActions
from backend.gateway_models import GatewayError
from backend.memory_access import key_path
from tests.test_desktop_voice import until
from tests.test_diagnostics import NOW, sample


def proposal(**changes):
    data = dict(session_id=uuid4(), request_id=uuid4(), app="calculator", operation="calculate", value="12 + 7")
    return Proposal(**{**data, **changes})


class FakeAdapter:
    def __init__(self):
        self.calls = []
        self.closed = False
        self.allow = asyncio.Event()
        self.verified = True

    async def launch(self):
        return {"title": "Temporary fixture"}

    async def perform(self, step):
        self.calls.append(step.operation)
        await self.allow.wait()
        return {"verified": self.verified, "result": step.result}

    async def close(self):
        self.closed = True


def test_plan_rejects_untrusted_inputs():
    for value in ("https://127.0.0.1/", "https://www.python.org@outside.invalid/", "file:///tmp",
                  "https://www.python.org/?q=secret", "https://www.python.org/#private"):
        with pytest.raises(GatewayError):
            plan(proposal(app="edge", operation="navigate", value=value))
    for value in ("10/2", "23*456", "12 + 2; open", "start", "5+5\nshutdown"):
        with pytest.raises(GatewayError):
            plan(proposal(value=value))
    with pytest.raises(ValidationError):
        proposal(hwnd=10)
    with pytest.raises(ValidationError):
        proposal(app="powershell")
    with pytest.raises(GatewayError):
        plan(proposal(app="notepad", operation="edit", value="key password"))
    assert plan(proposal(value="12+7"))[-1].result == "19"
    assert plan(proposal(value="3-9"))[-1].result == "-6"
    assert plan(proposal(value="8*12"))[-1].result == "96"


def test_focus_and_bounds_change_prevent_dispatch(monkeypatch):
    target = NativeAdapter("calculator", Path("calc.exe"))
    target.target = SimpleNamespace(dpi=120, x=5, y=5, width=500, height=600)
    for changed in ({"foreground": False}, {"dpi": 96}, {"width": 501}):
        window = SimpleNamespace(**{**vars(target.target), "foreground": True, **changed})
        monkeypatch.setattr(target, "current", lambda: window)
        with pytest.raises(PermissionError):
            asyncio.run(target.perform(plan(proposal())[0]))


@pytest.mark.parametrize("case", ["pause", "cancel", "expired", "unverified", "target_changed", "revoked"])
def test_task_lifecycle(case):
    async def run():
        entry = proposal()
        fixture = FakeAdapter()
        now = [0.]
        allowed = [True]
        service = Applications(lambda sid: allowed[0] and sid == entry.session_id, lambda: now[0], lambda *_: fixture)
        service.registry.resolve = lambda _: "calc.exe"
        task = service.create(entry)
        approve = Control(session_id=entry.session_id, task_id=task.id, operation="approve", confirmed=True)
        with pytest.raises(GatewayError):
            await service.control(approve.model_copy(update={"task_id": uuid4()}))
        with pytest.raises(GatewayError):
            await service.control(approve.model_copy(update={"confirmed": False}))
        assert not fixture.calls
        await service.control(approve)
        await until(lambda: fixture.calls)
        with pytest.raises(GatewayError):
            await service.control(approve)
        if case == "pause":
            await service.control(approve.model_copy(update={"operation": "pause"}))
            fixture.allow.set()
            await until(lambda: task.phase == "paused")
            assert task.index == 1 and not fixture.closed
            await service.control(approve.model_copy(update={"operation": "resume"}))
        elif case == "cancel":
            await service.cancel(entry.session_id)
        elif case == "expired":
            now[0] = 91
            await service.expire(entry.session_id)
        elif case == "unverified":
            fixture.verified = False
            fixture.allow.set()
        elif case == "revoked":
            allowed[0] = False
            fixture.allow.set()
        else:
            service.registry.resolve = lambda _: "changed.exe"
            fixture.allow.set()
        await until(lambda: task.worker is None)
        assert fixture.closed
        assert task.phase == ("completed" if case == "pause" else "cancelled" if case in ("cancel", "expired") else "failed")
        assert len(fixture.calls) == (4 if case == "pause" else 1)
        with pytest.raises(GatewayError):
            service.create(entry)
        await service.close(entry.session_id)
        assert service.status(entry.session_id) is None
    asyncio.run(run())


def test_live_application_owner_scope_and_emergency(database_path):
    app = create_app(Settings(database_path=database_path, disk_volume="C:\\"), collect=lambda: (sample(), []), clock=lambda: NOW)
    entry = proposal()
    base = "/api/v1/live/"
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        live = app.state.live
        live.desktop.actions.unlocked = lambda: True
        live.applications.registry.resolve = lambda _: "calc.exe"
        adapter = FakeAdapter()
        live.applications.factory = lambda *_: adapter
        key = {"X-TRION-Memory-Key": key_path(database_path).read_text().strip()}
        session = {"session_id": str(entry.session_id)}
        req = entry.model_dump(mode="json")
        url = base + "applications/plan"
        assert client.post(url, json=req).status_code == 403
        assert client.post(url, json=req, headers={**key, "Origin": "https://outside.invalid"}).status_code == 403
        assert client.post(base + "start", headers=key, json={**session, "speaker_muted": True}).status_code == 200
        preview = client.post(url, json=req, headers=key).json()
        assert preview["phase"] == "awaiting_authorization" and not adapter.calls
        assert client.post(base + "computer/prepare", headers=key, json={**session, "approved": True}).status_code == 409
        control = {**session, "task_id": preview["id"], "operation": "approve", "confirmed": True}
        companion = base + "companion"
        assert client.post(companion, headers=key, json={**session, "visible": True}).status_code == 200
        assert client.post(base + "applications/control", json=control, headers=key).status_code == 403
        assert client.post(companion, headers=key, json={**session, "visible": False}).status_code == 200
        assert client.post(base + "applications/control", json=control, headers=key).status_code == 200
        for _ in range(50):
            if adapter.calls:
                break
            time.sleep(.02)
        assert adapter.calls and not live.vision.grant
        result = client.post(base + "control", json={**session, "operation": "emergency"}, headers=key).json()
        assert result["phase"] == "ended" and result["application"] is None and adapter.closed


@pytest.mark.parametrize("app", ["calculator", "edge", "chrome"])
def test_disposable_application(app):
    if os.getenv("TRION_VERIFY_APPLICATIONS") != "1":
        pytest.skip("Opt-in Windows disposable applications")
    async def run():
        exe = Path(WindowsActions(Path.cwd()).resolve(app))
        target = NativeAdapter(app, exe) if app == "calculator" else BrowserAdapter(exe, fixture=True)
        entry = proposal() if app == "calculator" else proposal(
            app=app, operation="navigate", value="https://www.python.org/", inspect=True)
        start = time.perf_counter()
        try:
            identity = await target.launch()
            assert identity["executable"]
            results = [await target.perform(step) for step in plan(entry)]
            assert all(row["verified"] for row in results)
            assert results[-1]["result"] == ("19" if app == "calculator" else "Local browser fixture")
            print(app, identity["launch_ms"], round((time.perf_counter()-start)*1000), results)
        finally:
            await target.close()
    asyncio.run(run())
