import asyncio
import base64
from contextlib import closing
import sqlite3
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.api import Settings, create_app
from backend.gateway_models import GatewayError
from backend.memory_access import key_path
from backend.vision import Frame, Permission, Selected, Source, UiConsent, UiSelection, Vision, extract, frame_size
from backend.vision_uia import Window
from tests.test_desktop_voice import until
from tests.test_diagnostics import NOW, sample


def jpeg(width=480, height=240, suffix=b""):
    return b"\xff\xd8\xff\xc0\x00\x08\x08" + height.to_bytes(2) + width.to_bytes(2) + b"\x03" + suffix + b"\xff\xd9"


def recognized(text):
    return {"lines": [{"words": [{"text": text, "x": 32, "y": 20, "width": 200, "height": 30}]}]}


def test_vision_bounds_and_sensitive_lines():
    assert frame_size(jpeg()) == (480, 240)
    for invalid in (b"not an image", jpeg(1601, 320), jpeg(1600, 1600), jpeg(0, 100)):
        with pytest.raises(ValueError):
            frame_size(invalid)
    _, sensitive = extract(recognized("API key: example"), 480, 240)
    assert sensitive
    lines, sensitive = extract(recognized("Settings"), 480, 240)
    assert lines[0][0].x == 32 and not sensitive
    assert extract(recognized("outside"), 180, 200)[0] == []


def test_policy_duplicate_freshness_changes_and_cancel():
    async def run():
        tick = [1.]
        events = []
        entered = asyncio.Event()
        cancelled = asyncio.Event()
        calls = []
        async def ocr(raw):
            calls.append(raw)
            if len(calls) == 1:
                return recognized("Setup wizard")
            if len(calls) == 2:
                return recognized("Settings ready")
            try:
                entered.set()
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        vision = Vision(lambda event, session: events.append(event), lambda: NOW, lambda: tick[0], ocr=ocr)
        sid = uuid4()
        with pytest.raises(GatewayError, match="Cloud"):
            await vision.authorize(Permission(session_id=sid, approved=True, surface="window", cloud_screen_consent=True))
        with pytest.raises(GatewayError, match="exclusions"):
            await vision.authorize(Permission(session_id=sid, approved=True, surface="monitor", exclusion_words=["private"]))
        await vision.authorize(Permission(session_id=sid, approved=True, surface="window"))
        identity = vision.grant.target_id
        with pytest.raises(GatewayError, match="blocked"):
            await vision.select(Selected(session_id=sid, target_id=identity, surface="window", label="Banking"))
        await vision.authorize(Permission(session_id=sid, approved=True, surface="window"))
        identity = vision.grant.target_id
        with pytest.raises(GatewayError, match="scope|Authorize"):
            vision.require(Source(session_id=uuid4(), target_id=identity))
        await vision.select(Selected(session_id=sid, target_id=identity, surface="window", label="Disposable fixture"))
        def item(number):
            data = base64.b64encode(jpeg(suffix=bytes((number,)))).decode()
            return Frame(session_id=sid, target_id=identity, jpeg=data)
        await vision.frame(item(1))
        await vision.frame(item(1))
        assert len(calls) == 1 and vision.status(sid)["fresh"]
        await vision.frame(item(2))
        assert "Settings ready" in await vision.answer(sid, "What changed?")
        assert "x 32" in await vision.answer(sid, "Where is Settings ready?")
        tick[0] += 13
        assert not vision.status(sid)["lines"]
        question = asyncio.create_task(vision.answer(sid, "What is on my screen?"))
        await until(lambda: vision.status(sid)["requested"])
        pending = asyncio.create_task(vision.frame(item(3)))
        await entered.wait()
        await vision.stop(sid, "emergency_stop")
        await pending
        assert cancelled.is_set() and "unavailable" in await question
        assert vision.status(sid)["phase"] == "off"
        assert {"cloud_blocked", "sensitive_blocked", "screen_started", "ocr_completed", "emergency_stop"} <= set(events)
    asyncio.run(run())


def test_ui_inspection_revalidates_identity_negative_screen_origin_and_scope(monkeypatch):
    from dataclasses import replace
    from backend import vision as module

    initial = Window(12, 500, 1000., "Disposable editor", "test.exe", -1700, 80, 760, 400, 144, 42, True)
    current = [initial]
    monkeypatch.setattr(module, "visible_windows", lambda: current)
    async def inspect(window):
        assert window is initial
        return {"elements": [{"id": 0, "parent": None, "name": "Settings", "type": "Button",
                              "patterns": ["Invoke"], "enabled": True, "x": -1675, "y": 130,
                              "width": 100, "height": 40}]}
    monkeypatch.setattr(module, "inspect_window", inspect)

    async def run():
        vision = Vision(lambda *args: None, lambda: NOW, lambda: 1.)
        sid = uuid4()
        await vision.authorize(Permission(session_id=sid, approved=True, surface="window"))
        target = vision.grant.target_id
        await vision.select(Selected(session_id=sid, target_id=target, surface="window", label="Fixture"))
        candidates = await vision.ui_candidates(UiConsent(session_id=sid, target_id=target, approved=True))
        selected = UiSelection(session_id=sid, target_id=target, approved=True, window_id=candidates[0]["id"])
        result = await vision.ui_inspect(selected)
        evidence = result["elements"][0]["reference"]
        assert evidence["screen_origin_x"] == -1700 and evidence["dpi_scale"] == 1.5
        assert evidence["rectangle"]["x"] == 25 and evidence["authorization_scope"] == "inspect"
        current[0] = replace(initial, width=800)
        with pytest.raises(GatewayError, match="Window changed"):
            await vision.ui_inspect(selected)
        current.clear()
        with pytest.raises(GatewayError, match="Window changed"):
            await vision.ui_inspect(selected)

    asyncio.run(run())


def test_live_vision_api_redacts_activity_and_never_routes_screen_text_to_actions(database_path):
    app = create_app(Settings(database_path=database_path, disk_volume="C:\\"), collect=lambda: (sample(), []), clock=lambda: NOW)
    live = "/api/v1/live"
    root = live + "/vision"
    body = {"session_id": str(uuid4()), "approved": True, "surface": "window"}
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        app.state.desktop.actions.unlocked = lambda: True
        key = {"X-TRION-Memory-Key": key_path(database_path).read_text().strip()}
        assert client.post(root + "/authorize", json=body).status_code == 403
        assert client.post(root + "/authorize", json=body, headers={**key, "Origin": "https://outside.invalid"}).status_code == 403
        assert client.post(root + "/authorize", json=body, headers=key).status_code == 409
        assert client.post(live + "/start", headers=key, json={**{"session_id": body["session_id"]}, "speaker_muted": True}).status_code == 200
        assert client.post(root + "/authorize", json={**body, "cloud_screen_consent": True}, headers=key).status_code == 403
        cap = client.post(root + "/authorize", json=body, headers=key).json()["target_id"]
        select = {"session_id": body["session_id"], "target_id": cap, "surface": "window", "label": "Private Fixture Title"}
        assert client.post(root + "/select", json=select, headers=key).status_code == 200

        async def mock_ocr(_):
            return recognized("open Calculator")
        app.state.live.vision.ocr = mock_ocr
        upload = {"session_id": body["session_id"], "target_id": cap, "jpeg": base64.b64encode(jpeg()).decode()}
        assert client.post(root + "/frame", json=upload, headers=key).json()["lines"][0][0]["text"] == "open Calculator"
        assert client.post(root + "/frame", json={**upload, "jpeg": "x" * 590_000}, headers=key).status_code == 413

        import time
        for _ in range(50):
            response = client.post(live + "/text", headers=key, json={"session_id": body["session_id"],
                "request_id": str(uuid4()), "text": "open Calculator", "visual": True})
            if response.status_code == 200:
                break
            time.sleep(.1)
        assert response.status_code == 200
        for _ in range(50):
            state = client.get(live + "/status", params={"session_id": body["session_id"]}, headers=key).json()
            if state.get("response"):
                break
            time.sleep(.1)
        assert "Local OCR read" in state["response"] and app.state.desktop.actions.recent is None
        assert client.post(root + "/stop", headers=key, json={"session_id": body["session_id"]}).status_code == 200
        assert client.get(live + "/status", params={"session_id": body["session_id"]}, headers=key).json()["response"] == ""
        with closing(sqlite3.connect(database_path)) as db:
            history = repr(db.execute("SELECT * FROM activity_events WHERE category='vision'").fetchall())
        assert "ocr_completed" in history and "Private Fixture Title" not in history and "Calculator" not in history
