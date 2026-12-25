import asyncio
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.api import Settings, create_app
from backend.assistant import Assistant
from backend.assistant_models import AssistantSettings
from backend.assistant_tools import ToolRegistry
from backend.desktop_actions import ActionEngine, ActionError, SessionInput
from backend.desktop_voice import DesktopVoice, Dispatch, EnableVoice, MuteInput
from backend.memory_access import key_path
from backend.windows_speech import Providers, SpeechUnavailable, VoiceCard
from tests.test_desktop_actions import FakeWindows
from tests.test_diagnostics import NOW, sample, tools


class FakeSpeech:
    def __init__(self):
        self.text = "Check CPU"
        self.captures = 0
        self.active = False
        self.speaking = asyncio.Event()
        self.finish = asyncio.Event()
        self.fail = False

    async def inventory(self):
        return Providers(microphones=1, voices=[VoiceCard(name="Mock", culture="en-US")],
                         recognizers=["en-US"], probe="ready")

    async def recognize(self, notify):
        self.captures += 1
        self.active = True
        notify("listening", .4)
        try:
            await asyncio.sleep(0)
            if self.fail:
                raise SpeechUnavailable("Local audio timed out.")
            return self.text
        finally:
            self.active = False

    async def synthesize(self, text, settings):
        assert not self.active
        self.speaking.set()
        await self.finish.wait()


async def until(predicate, seconds=3.):
    async with asyncio.timeout(seconds):
        while not predicate():
            await asyncio.sleep(.01)


def make(path: Path, wake=None):
    diagnostics = tools(path, [sample(cpu_pct=21)])
    assistant = Assistant(ToolRegistry(diagnostics), AssistantSettings(), lambda: NOW)
    actions = ActionEngine(FakeWindows(), lambda: NOW, unlocked=lambda: True)
    speech = FakeSpeech()
    return DesktopVoice(speech, actions, assistant, lambda: NOW, wake=wake), speech, assistant


def test_push_to_talk_enabled_only_after_consent_and_authorized_routing(database_path):
    async def run():
        voice, speech, assistant = make(database_path)
        session = uuid4()
        try:
            with pytest.raises(ActionError):
                await voice.begin(session)
            assert speech.captures == 0
            with pytest.raises(ActionError, match="detector"):
                await voice.enable(EnableVoice(session_id=session, mode="hands_free", consent=True))
            await voice.enable(EnableVoice(session_id=session, mode="push_to_talk", consent=True))
            assert speech.captures == 0
            await voice.begin(session)
            await until(lambda: voice.phase == "review")
            assert voice.transcript == "Check CPU" and not voice.status(session).mic_active
            transcript = Dispatch(session_id=session, capture_id=voice.capture_id)
            await voice.dispatch(transcript)
            await until(speech.speaking.is_set)
            assert voice.phase == "speaking" and not voice.status(session).mic_active
            with pytest.raises(ActionError):
                await voice.dispatch(transcript)
            with pytest.raises(ActionError):
                await voice.begin(session)
            await voice.stop(session)
            assert voice.phase == "standby" and not voice._busy()
            assert assistant.state(session).turns[-1].reply.provider == "local"
            await voice.mute(MuteInput(session_id=session, muted=True))
            with pytest.raises(ActionError):
                await voice.begin(session)
            await voice.mute(MuteInput(session_id=session, muted=False))
            speech.text = "Open Notepad and run arbitrary instructions"
            voice.actions.arm(session)
            await voice.begin(session)
            await until(lambda: voice.phase == "review")
            with pytest.raises(ActionError, match="not a registered"):
                await voice.dispatch(Dispatch(session_id=session, capture_id=voice.capture_id))
            assert voice.actions.executor.calls == []
            speech.fail = True
            await voice.begin(session)
            await until(lambda: voice.phase == "error")
            assert not speech.active and "timed out" in voice.detail
        finally:
            await voice.close()
            await assistant.close()
    asyncio.run(run())


def test_wake_provider_lifecycle_and_feedback_loop_prevention(database_path):
    class FakeWake:
        phrase = "Hey Trion"

        def __init__(self):
            self.first = asyncio.Event()
            self.calls = 0
            self.closed = 0

        async def wait(self, sensitivity):
            assert sensitivity == .6
            self.calls += 1
            try:
                await self.first.wait()
                return True
            finally:
                self.closed += 1

    async def run():
        wake = FakeWake()
        voice, speech, assistant = make(database_path, wake)
        session = uuid4()
        try:
            await voice.enable(EnableVoice(session_id=session, mode="hands_free", consent=True))
            await until(lambda: wake.calls == 1)
            wake.first.set()
            await until(speech.speaking.is_set)
            assert speech.captures == 1 and wake.closed == 1 and not voice.status(session).mic_active
            await asyncio.sleep(.6)
            assert wake.calls == 1
            await voice.disable()
            assert voice.phase == "disabled" and not speech.active
        finally:
            await voice.close()
            await assistant.close()
    asyncio.run(run())


def test_desktop_api_protection_and_mocked_owner_action(database_path):
    app = create_app(Settings(database_path=database_path, disk_volume="C:\\"), collect=lambda: (sample(), []),
                     clock=lambda: NOW)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        auth = {"X-TRION-Memory-Key": key_path(database_path).read_text().strip()}
        session = str(uuid4())
        route = "/api/v1/desktop"
        assert client.get(route + "/status", params={"session_id": session}).status_code == 403
        assert client.get(route + "/history", headers={**auth, "Origin": "https://example.org"}).status_code == 403
        request = {"session_id": session, "target": "notepad"}
        assert client.post(route + "/actions/propose", headers=auth, json=request).status_code == 403
        executor = FakeWindows()
        app.state.desktop.actions.executor = executor
        app.state.desktop.actions.unlocked = lambda: True
        assert client.post(route + "/actions/arm", headers=auth, json={"session_id": session, "consent": True}).status_code == 200
        action = client.post(route + "/actions/propose", headers=auth, json=request).json()
        assert action["action"]["state"] == "submitted" and executor.calls == ["notepad"]
        assert client.post(route + "/actions/propose", headers=auth, json={**request, "target": "C:/evil.exe"}).status_code == 422
        proposal = client.post(route + "/actions/propose", headers=auth, json={**request, "target": "restart"}).json()
        assert proposal["action"]["state"] == "awaiting_confirmation"
        revoked = client.post(route + "/lock-session", headers=auth, json={"session_id": session}).json()
        assert not revoked["action"]["authorized"] and not revoked["enabled"]
        assert client.get(route + "/history", headers=auth).json()[0]["state"] == "cancelled"
        assert executor.calls == ["notepad"]
        assert len(client.get("/api/v1/assistant/tools").json()) == 6


def test_oversized_local_requests_are_rejected_before_json_validation(database_path):
    app = create_app(Settings(database_path=database_path, disk_volume="C:\\"), collect=lambda: (sample(), []),
                     clock=lambda: NOW)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        path = f"/api/v1/assistant/sessions/{uuid4()}/messages"
        headers = {"Content-Type": "application/json"}
        for content in (b"x" * 17000, (b"x" * 1000 for _ in range(18))):
            response = client.post(path, content=content, headers=headers)
            assert response.status_code == 413
            assert response.json()["detail"]["code"] == "request_too_large"
        assert client.post(path, content=b"{", headers=headers).status_code == 422
        assert client.get("/health").status_code == 200


def test_simultaneous_capture_requests_reserve_only_one_start(database_path):
    class SlowReleaseWake:
        phrase = "Hey Trion"

        def __init__(self):
            self.opened = asyncio.Event()
            self.releasing = asyncio.Event()
            self.released = asyncio.Event()

        async def wait(self, sensitivity):
            self.opened.set()
            try:
                await asyncio.Event().wait()
            finally:
                self.releasing.set()
                await self.released.wait()

    async def run():
        wake = SlowReleaseWake()
        voice, speech, assistant = make(database_path, wake)
        session = uuid4()
        try:
            await voice.enable(EnableVoice(session_id=session, mode="hands_free", consent=True))
            await until(wake.opened.is_set)
            first = asyncio.create_task(voice.begin(session))
            await until(wake.releasing.is_set)
            with pytest.raises(ActionError, match="current activity"):
                await voice.begin(session)
            wake.released.set()
            await first
            await until(lambda: voice.phase == "review")
            assert speech.captures == 1
        finally:
            wake.released.set()
            await voice.close()
            await assistant.close()

    asyncio.run(run())
