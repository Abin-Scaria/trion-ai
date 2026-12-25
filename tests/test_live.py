import asyncio
import json
import sqlite3
from contextlib import asynccontextmanager, closing
from time import perf_counter
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from backend.api import Settings, create_app
from backend.gateway_models import GatewayError, Policy, Target
from backend.gateway_transport import Upstream
from backend.live_models import Confirm, Control, Preferences, Start, Text
from backend.live_service import Live, intent
from backend.live_providers import DiagnosticProvider, OllamaProvider
from backend.assistant_models import Reply
from backend.memory_access import key_path
from backend.windows_speech import (
    RECOGNIZE, Providers, SpeechSettings, SpeechUnavailable, VoiceCard, WindowsSpeech, accepted_transcript,
)
from tests.test_desktop_voice import make, until
from tests.test_diagnostics import NOW, sample
from tests.test_gateway import CATALOG, DETAIL, MODEL, build, chunks, frame, json_reply


class Audio:
    def __init__(self):
        self.input = asyncio.Queue()
        self.output = asyncio.Queue()
        self.play = asyncio.Event()
        self.capturing = self.playing = False
        self.count = 0

    async def inventory(self):
        return Providers(microphones=1, microphone_names=["Mock Windows input"],
                         voices=[VoiceCard(name="Mock Windows voice", culture="en-US")],
                         recognizers=["en-US"], probe="ready")

    async def recognize(self, notify):
        assert not self.playing
        self.count += 1
        self.capturing = True
        notify("listening", .2)
        try:
            value = await self.input.get()
            if isinstance(value, Exception):
                raise value
            notify("transcribing", 0)
            return value
        finally:
            self.capturing = False

    async def speak_live(self, text, settings, started):
        assert not self.capturing
        self.playing = True
        started()
        self.output.put_nowait(text)
        try:
            await self.play.wait()
        finally:
            self.playing = False


async def never_network(*args, **kwargs):
    pytest.fail("Live local diagnostics attempted a network request")


def test_windows_dictation_rejects_fragments_and_low_confidence():
    assert accepted_transcript("When", .99) is None
    assert accepted_transcript("Stop!", .95) == "Stop!"
    assert accepted_transcript("Stop!", .25) is None
    assert accepted_transcript("Restart", .99) is None
    assert accepted_transcript("Check my C. P. U.", .9) == "Check my CPU."
    assert accepted_transcript("What is my R A M usage?", .9) == "What is my RAM usage?"
    assert accepted_transcript("What is my CPU usage?", .45) is None
    assert accepted_transcript("Open Calculator", float("nan")) is None
    assert accepted_transcript("  How much RAM is available?  ", .8) == "How much RAM is available?"


@pytest.mark.parametrize("received", [None, "Check my CBO", "Tell me why currency du usage"])
def test_live_rejected_capture_requests_clarification_without_routing(database_path, received):
    class RejectedAudio(Audio):
        async def recognize(self, notify):
            result = await super().recognize(notify)
            if result is None:
                notify("rejected", 0)
            return result

    async def run():
        voice, _, _ = make(database_path)
        live = Live(voice, build(database_path, never_network), lambda: NOW)
        audio = live.speech = RejectedAudio()
        identity = uuid4()
        try:
            await live.start(Start(session_id=identity, microphone=True, microphone_consent=True, transcript=True))
            await until(lambda: audio.capturing)
            audio.input.put_nowait(received)
            await until(lambda: "Please repeat" in live.status(identity)["response"])
            state = live.status(identity)
            assert state["reasoning_provider"] is None and state["transcript"] is None
            assert audio.output.empty() and not live.current.context
            assert not voice.actions.executor.calls
        finally:
            await live.close()
        assert not audio.capturing

    asyncio.run(run())


def test_brief_answers_require_typed_current_readings():
    reply = Reply(provider="local", summary="Report", save_scope="cpu")
    assert DiagnosticProvider.format_answer("Check CPU", reply) == "Your current CPU usage is unavailable."
    reply.live_readings["cpu"] = "0.0%"
    assert DiagnosticProvider.format_answer("What is my current CPU usage?", reply) == "Your current CPU usage is 0.0%."
    assert DiagnosticProvider.format_answer("Explain CPU pressure", reply) == "Report"
    assert "live_readings" not in reply.model_dump()


def test_live_history_is_bounded_and_cleared(database_path):
    async def run():
        voice, _, assistant = make(database_path)
        live = Live(voice, build(database_path, never_network), lambda: NOW)
        live.speech = Audio()
        session = uuid4()
        try:
            await live.start(Start(session_id=session, speaker_muted=True))
            await until(lambda: live.current.phase == "ready")
            for _ in range(15):
                question = Text(session_id=session, request_id=uuid4(), text="What is my current CPU usage?")
                await live.text(question)
                await until(lambda: live.current.task.done())
                await live.text(question)
            history = live.status(session)["history"]
            assert [row["id"] for row in history] == list(range(3, 16))
            assert all(row["answer"] == "Your current CPU usage is 21.0%." for row in history)
            assert live.status(session)["transcript"] is None
            await live.text(Text(session_id=session, request_id=uuid4(), text="Inspect private screen", visual=True))
            await until(lambda: live.current.task.done())
            assert "Inspect private screen" not in repr(live.status(session)["history"])
            await live.control(Control(session_id=session, operation="end"))
            assert not live.status(session)["history"]
        finally:
            await live.close()
            await voice.close()
            await assistant.close()
    asyncio.run(run())


def test_local_recognizer_injection_and_cancellation():
    class Recorder:
        active = False

        async def recognize(self, notify):
            self.active = True
            try:
                notify("listening", .3)
                await asyncio.Event().wait()
            finally:
                self.active = False

    async def run():
        provider = Recorder()
        windows = WindowsSpeech(provider)
        capture = asyncio.create_task(windows.recognize(lambda phase, level: None))
        await until(lambda: provider.active)
        capture.cancel()
        with pytest.raises(asyncio.CancelledError):
            await capture
        assert not provider.active
        assert WindowsSpeech().recognizer is None
    asyncio.run(run())


def test_emergency_revokes_live_before_async_cleanup(database_path, monkeypatch):
    async def run():
        voice, _, _ = make(database_path)
        live = Live(voice, build(database_path, never_network), lambda: NOW)
        live.speech = Audio()
        identity = uuid4()
        await live.start(Start(session_id=identity))
        await until(lambda: live.status(identity)["phase"] == "ready")
        cleanup_started, release_cleanup = asyncio.Event(), asyncio.Event()
        original_stop = live.vision.stop

        async def delayed_stop(*args, **kwargs):
            cleanup_started.set()
            await release_cleanup.wait()
            await original_stop(*args, **kwargs)

        monkeypatch.setattr(live.vision, "stop", delayed_stop)
        assert live.computer_session(identity)
        stop = asyncio.create_task(live.control(Control(session_id=identity, operation="emergency")))
        try:
            await asyncio.wait_for(cleanup_started.wait(), 2)
            assert not live.computer_session(identity)
            with pytest.raises(GatewayError, match="Start a new Live session"):
                live.require(identity)
        finally:
            release_cleanup.set()
            await stop
        assert live.status(identity)["phase"] == "ended"

    asyncio.run(run())


def test_live_automatic_turns_interrupt_mute_and_privacy_expiry(database_path):
    async def run():
        voice, _, assistant = make(database_path)
        gateway = build(database_path, never_network)
        tick = [0.]
        live = Live(voice, gateway, lambda: NOW, lambda: tick[0])
        audio = live.speech = Audio()
        session = uuid4()
        def status():
            return live.status(session)
        def control(op, consent=False):
            return live.control(Control(session_id=session, operation=op, microphone_consent=consent))
        timings = {}
        try:
            with pytest.raises(GatewayError, match="Authorize microphone"):
                await live.start(Start(session_id=session, microphone=True))
            assert audio.count == 0
            start = perf_counter()
            await live.start(Start(session_id=session, microphone=True, microphone_consent=True, transcript=True))
            await until(lambda: status()["mic_active"])
            timings["start_ms"] = round((perf_counter() - start) * 1000, 2)
            audio.input.put_nowait(None)
            await until(lambda: audio.count == 2)
            start = perf_counter()
            audio.input.put_nowait("Check my CPU")
            spoken = await asyncio.wait_for(audio.output.get(), 5)
            timings["mock_turn_to_audio_start_ms"] = round((perf_counter() - start) * 1000, 2)
            assert spoken and "Your current CPU usage is 21.0%." == status()["response"]
            assert status()["transcript"] == "Check my CPU"
            assert not assistant.state(session).turns
            assert status()["phase"] == "speaking" and not audio.capturing
            start = perf_counter()
            await control("interrupt")
            timings["interrupt_ms"] = round((perf_counter() - start) * 1000, 2)
            assert not audio.playing
            deadline = live.current.capture_after
            assert deadline > asyncio.get_running_loop().time()
            await until(lambda: status()["mic_active"])
            assert asyncio.get_running_loop().time() >= deadline
            await control("mute")
            assert not audio.capturing and status()["muted"]
            with pytest.raises(GatewayError, match="Authorize microphone"):
                await control("unmute")
            await control("unmute", True)
            await until(lambda: audio.capturing)
            tick[0] = 7
            await until(lambda: status()["phase"] == "ended")
            assert not audio.capturing and status()["transcript"] is None and not voice.live_active
            print(json.dumps(timings))
        finally:
            await live.close()
            await voice.close()
            await assistant.close()
    asyncio.run(run())


def test_live_silent_and_mixed_actions_confirmations_and_activity(database_path):
    async def run():
        voice, _, assistant = make(database_path)
        live = Live(voice, build(database_path, never_network), lambda: NOW)
        audio = live.speech = Audio()
        audio.play.set()
        session = uuid4()
        inputs = voice.actions.executor.calls
        async def send(text, request_id=None):
            await live.text(Text(session_id=session, request_id=request_id or uuid4(), text=text))
            await until(lambda: bool(live.current.task and live.current.task.done()))
        try:
            await live.start(Start(session_id=session, actions_consent=True))
            await until(lambda: live.current.phase == "ready")
            identity = uuid4()
            await send("Please open Calculator", identity)
            await send("Open Notepad", identity)
            assert inputs == ["calculator"] and audio.output.empty()
            await send("Open Notepad and tell me my CPU usage")
            spoken = []
            while not audio.output.empty():
                spoken.append(audio.output.get_nowait())
            assert inputs == ["calculator", "notepad"] and "CPU usage is 21.0%" in " ".join(spoken)
            assert intent("Open Calculator && notepad") == (None, "Open Calculator && notepad", True)
            await live.configure(Preferences(session_id=session, mode="silent"))
            await send("Restart")
            item = live.status(session)["pending_action"]
            assert item["state"] == "awaiting_confirmation" and inputs == ["calculator", "notepad"]
            assert "challenge" not in live.status(session)
            with pytest.raises(GatewayError):
                await live.confirm(Confirm(session_id=session, action_id=uuid4(), approved=True))
            confirmation = Confirm(session_id=session, action_id=UUID(item["id"]), approved=True)
            await live.confirm(confirmation)
            with pytest.raises(GatewayError):
                await live.confirm(confirmation)
            await until(lambda: live.current.task and live.current.task.done())
            assert live.status(session)["pending_action"]["state"] == "countdown"
            await send("Cancel restart")
            assert live.status(session)["pending_action"] is None and inputs == ["calculator", "notepad"]
            await send("custom-sensitive-fixture-text")
            await live.control(Control(session_id=session, operation="emergency"))
            assert live.status(session)["response"] == "" and voice.actions.session is None
            with closing(sqlite3.connect(database_path)) as connection:
                rows = connection.execute("SELECT * FROM activity_events WHERE category = 'live'").fetchall()
            assert "custom-sensitive-fixture-text" not in repr(rows)
            for event in ("session_started", "authorized_action_executed", "emergency_stop", "session_ended"):
                assert event in repr(rows)
        finally:
            await live.close()
            await voice.close()
            await assistant.close()
    asyncio.run(run())


def test_live_provider_failure_and_windows_lock(database_path):
    async def run():
        voice, _, assistant = make(database_path)
        live = Live(voice, build(database_path, never_network), lambda: NOW)
        audio = live.speech = Audio()
        session = uuid4()
        try:
            await live.start(Start(session_id=session, microphone=True, microphone_consent=True))
            await until(lambda: audio.capturing)
            audio.input.put_nowait(SpeechUnavailable("Fixture device disconnected"))
            await until(lambda: live.status(session)["phase"] == "error")
            assert not audio.capturing and not live.status(session)["mic_enabled"]
            audio.play.set()
            await live.text(Text(session_id=session, request_id=uuid4(), text="Check my CPU"))
            await until(lambda: live.current.task.done())
            assert live.status(session)["response"] == "Your current CPU usage is 21.0%."
            voice.actions.unlocked = lambda: False
            await until(lambda: live.status(session)["phase"] == "ended")
            with pytest.raises(GatewayError, match="Unlock Windows"):
                await live.start(Start(session_id=uuid4()))
        finally:
            await live.close()
            await voice.close()
            await assistant.close()
    asyncio.run(run())


def test_live_api_owner_origin_provider_and_text_only(database_path):
    app = create_app(Settings(database_path=database_path, disk_volume="C:\\"), collect=lambda: (sample(), []), clock=lambda: NOW)
    session = str(uuid4())
    base = "/api/v1/live"
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        app.state.desktop.actions.unlocked = lambda: True
        app.state.live.speech = Audio()
        headers = {"X-TRION-Memory-Key": key_path(database_path).read_text().strip()}
        status = f"{base}/status?session_id={session}"
        assert client.get(status).status_code == 403
        assert client.get(status, headers={**headers, "Origin": "https://outside.invalid"}).status_code == 403
        assert client.get(status, headers=headers).headers["cache-control"] == "no-store"
        body = {"session_id": session}
        for provider in ("gemini_live", "openai_realtime", "nvidia"):
            for consent in (False, True):
                result = client.post(base + "/start", headers=headers,
                    json={**body, "provider": provider, "cloud_audio_consent": consent})
                assert result.status_code == 403 and app.state.live.current is None
        assert client.post(base + "/start", headers=headers, json={**body, "language": "ml-IN"}).status_code == 422
        assert client.post(base + "/start", headers=headers, json=body).status_code == 200
        state = client.post(base + "/heartbeat", headers=headers, json=body)
        assert state.status_code == 200 and state.json()["mic_enabled"] is False
        assert client.post(base + "/start", headers=headers, json={"session_id": str(uuid4())}).status_code == 409
        assert client.post(base + "/control", headers=headers, json={**body, "operation": "emergency"}).json()["phase"] == "ended"
        assert client.post(base + "/start", headers=headers, json=body).status_code == 409


def test_ollama_stream_context_budget_and_route_removal(database_path):
    requests = []
    rejecting = False

    @asynccontextmanager
    async def transport(host, port, local, path, method, payload, secret, *, streaming):
        assert (host, port, local, secret) == ("127.0.0.1", 11434, True, None)
        if path == "/api/tags":
            yield json_reply(CATALOG)
        elif path == "/api/show":
            assert payload == {"model": MODEL}
            yield json_reply(DETAIL)
        else:
            requests.append(payload)
            assert payload["model"] == MODEL and streaming
            if rejecting:
                yield json_reply({"error": {"message": "rate limit fixture"}}, 429, **{"retry-after": "60"})
                return
            yield Upstream(200, {"content-type": "text/event-stream"}, chunks(
                frame(choices=[{"delta": {"content": "First "}}]),
                frame(choices=[{"delta": {"content": "second"}, "finish_reason": "stop"}]),
                b"data: [DONE]\n\n",
            ))

    async def run():
        nonlocal rejecting
        gateway = build(database_path, transport)
        gateway.store.update(Policy(targets=[Target(provider="ollama", model=MODEL, day_requests=1)]))
        provider = OllamaProvider(gateway)
        context = [{"role": "assistant", "content": "Previous fixture answer"}]
        async def answer():
            return [part async for part in provider.answer(uuid4(), "Follow up", context)]
        assert await answer() == ["First ", "second"]
        assert requests[0]["messages"] == [*context, {"role": "user", "content": "Follow up"}]
        with pytest.raises(GatewayError, match="configured request"):
            await answer()
        gateway.store.update(Policy(targets=[]))
        with pytest.raises(GatewayError, match="Configure a local"):
            await answer()
        assert len(requests) == 1
        gateway.store.update(Policy(targets=[Target(provider="ollama", model=MODEL, day_requests=3)]))
        rejecting = True
        with pytest.raises(GatewayError):
            await answer()
        with pytest.raises(GatewayError, match="cooldown"):
            await answer()
        assert len(requests) == 2
    asyncio.run(run())


def test_live_retries_reasoning_without_resubmitting_an_action(database_path):
    class FailingOnce:
        attempts = []

        async def answer(self, session, text, context):
            self.attempts.append(text)
            if len(self.attempts) == 1:
                raise GatewayError("provider_connection", "Fixture provider unavailable")
            yield "Recovered fixture answer."

    async def run():
        voice, _, assistant = make(database_path)
        live = Live(voice, build(database_path, never_network), lambda: NOW)
        live.speech = Audio()
        local = live.local = FailingOnce()
        session = uuid4()
        try:
            await live.start(Start(session_id=session, actions_consent=True, speaker_muted=True))
            await until(lambda: live.current.phase == "ready")
            await live.text(Text(session_id=session, request_id=uuid4(), text="Open Calculator and tell me about CPU"))
            await until(lambda: live.status(session)["retry_available"])
            await live.control(Control(session_id=session, operation="retry"))
            await until(lambda: live.current.phase == "ready")
            assert local.attempts == ["tell me about CPU"] * 2
            history = live.status(session)["history"]
            assert len(history) == 1 and history[0]["answer"] == "Recovered fixture answer."
            assert voice.actions.executor.calls == ["calculator"]
            assert live.status(session)["reasoning_provider"] == "local"
        finally:
            await live.close()
            await voice.close()
            await assistant.close()
    asyncio.run(run())


def test_windows_live_synthesis_device_free():
    import os
    import sys
    if sys.platform != "win32" or os.environ.get("TRION_VERIFY_LIVE_SPEECH") != "1":
        pytest.skip("Opt-in device-free test for installed Windows System.Speech")
    async def run():
        speech = WindowsSpeech()
        if not (await speech.inventory()).voices:
            pytest.skip("No Windows synthesis voice is installed")
        calls = []
        start = perf_counter()
        await speech.speak_live("TRION diagnostic response.", SpeechSettings(), lambda: calls.append(perf_counter()),
                                output_null=True)
        assert len(calls) == 1
        print(json.dumps({"sapi_null_start_ms": round((calls[0] - start) * 1000, 2),
                          "sapi_null_complete_ms": round((perf_counter() - start) * 1000, 2)}))
    asyncio.run(run())


@pytest.mark.parametrize(("prompt", "keyword"), [
    ("Check my CPU", "cpu"),
    ("Check my RAM", "ram"),
    ("What is my CPU usage?", "cpu"),
    ("How much RAM is available?", "ram"),
    ("How much storage is available?", "storage"),
])
def test_windows_live_recognition_from_memory_wave(database_path, prompt, keyword):
    import os
    if os.environ.get("TRION_VERIFY_LIVE_SPEECH") != "1":
        pytest.skip("Opt-in device-free test for installed Windows System.Speech")

    class MemorySpeech(WindowsSpeech):
        def _start(self, script, *, capture=True):
            if script == RECOGNIZE:
                assert script.count("$engine.SetInputToDefaultAudioDevice()") == 1
                script = script.replace("$engine.SetInputToDefaultAudioDevice()", """
                    $wave = [IO.MemoryStream]::new()
                    $fixture = [System.Speech.Synthesis.SpeechSynthesizer]::new()
                    $fixture.SetOutputToWaveStream($wave)
                    $fixture.Speak('__FIXTURE_PHRASE__')
                    $fixture.Dispose()
                    $fixtureAudio = [IO.MemoryStream]::new($wave.ToArray())
                    $engine.SetInputToWaveStream($fixtureAudio)
                """.replace("__FIXTURE_PHRASE__", prompt))
            assert "SetInputToDefaultAudioDevice" not in script
            return super()._start(script, capture=capture)

    async def run():
        speech = MemorySpeech()
        if "en-US" not in (await speech.inventory()).recognizers:
            pytest.skip("No installed en-US recognizer")
        events = []
        start = perf_counter()
        text = await speech.recognize(lambda state, level: events.append(state))
        assert text and keyword in "".join(c for c in text.lower() if c.isalpha())
        assert "listening" in events and "transcribing" in events
        print(json.dumps({"sapi_memory_recognition_ms": round((perf_counter() - start) * 1000, 2)}))
        # Feed the actual recognized text through Live and deterministic fixture diagnostics.
        voice, _, assistant = make(database_path)
        live = Live(voice, build(database_path, never_network), lambda: NOW)
        audio = live.speech = Audio()
        session = uuid4()
        try:
            await live.start(Start(session_id=session, microphone=True, microphone_consent=True))
            audio.input.put_nowait(text)
            reply = await asyncio.wait_for(audio.output.get(), 5)
            expected = {"cpu": "CPU usage is 21.0%", "ram": "RAM usage is 45.0%", "storage": "25.0 GiB"}
            if prompt == "How much RAM is available?":
                expected["ram"] = "9.0 GiB of RAM available"
            assert expected[keyword] in reply and not voice.actions.executor.calls
        finally:
            await live.close()
            await voice.close()
            await assistant.close()
    asyncio.run(run())
