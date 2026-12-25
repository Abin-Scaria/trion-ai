"""Opt-in desktop voice lifecycle and deterministic dispatch. Audio is never retained."""
import asyncio
import re
from collections.abc import Callable
from datetime import datetime, timedelta
from time import monotonic
from typing import Literal, Protocol
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, Field

from backend.assistant import Assistant, AssistantBusy
from backend.assistant_models import UserMessage
from backend.desktop_actions import (
    ActionEngine, ActionError, ActionRequest, ActionStatus, Cancellation, Proposal, SessionInput, Target,
)
from backend.windows_speech import Providers, SpeechSettings, SpeechUnavailable, WindowsSpeech

PHRASE = "Hey Trion"
VOICE_SECONDS = 600
REVIEW_SECONDS = 60
WAKE_COOLDOWN = 3
Phase = Literal["disabled", "standby", "wake_detected", "preparing", "listening", "transcribing", "review",
                "thinking", "calling_tool", "speaking", "awaiting_confirmation", "executing", "completed", "error"]
COMMANDS: dict[str, Target] = {
    "open chrome": "chrome", "open google chrome": "chrome", "launch chrome": "chrome",
    "open edge": "edge", "open microsoft edge": "edge", "launch edge": "edge",
    "open visual studio code": "vscode", "open vs code": "vscode", "launch visual studio code": "vscode",
    "open calculator": "calculator", "launch calculator": "calculator", "open notepad": "notepad",
    "launch notepad": "notepad", "open spotify": "spotify", "open whatsapp": "whatsapp",
    "open python website": "python_site", "open microsoft website": "microsoft_site",
    "open documents": "documents", "open documents folder": "documents", "open the trion project": "project",
    "open trion project": "project", "lock windows": "lock", "lock my computer": "lock",
    "shut down": "shutdown", "shut down windows": "shutdown", "shut down my computer": "shutdown",
    "shutdown": "shutdown", "schedule shutdown": "shutdown",
    "restart": "restart", "restart windows": "restart", "restart my computer": "restart", "schedule restart": "restart",
}
CANCEL_COMMANDS = {"cancel pending action", "cancel shutdown", "cancel restart", "cancel power action"}


class WakeDetector(Protocol):
    phrase: str

    async def wait(self, sensitivity: float) -> bool:
        """Wait for this phrase. Release microphone access on return or cancellation."""
        ...


class EnableVoice(SessionInput):
    mode: Literal["push_to_talk", "hands_free"]
    consent: Literal[True]


class SetSpeech(SessionInput):
    settings: SpeechSettings


class MuteInput(SessionInput):
    muted: bool = Field(strict=True)


class Dispatch(SessionInput):
    capture_id: UUID


class VoiceStatus(BaseModel):
    phase: Phase
    enabled: bool
    mode: Literal["push_to_talk", "hands_free"] | None
    expires_utc: AwareDatetime | None
    muted: bool
    mic_active: bool
    level: float
    providers: Providers
    wake_phrase: str = PHRASE
    wake_available: bool
    settings: SpeechSettings
    captured_text: str | None
    capture_id: UUID | None
    detail: str
    result: str | None
    action: ActionStatus


class DesktopVoice:
    def __init__(self, speech: WindowsSpeech, actions: ActionEngine, assistant: Assistant,
                 clock: Callable[[], datetime], *, wake: WakeDetector | None = None,
                 elapsed: Callable[[], float] = monotonic) -> None:
        self.speech, self.actions, self.assistant, self.clock, self.elapsed = speech, actions, assistant, clock, elapsed
        self.live_active = False
        self.wake = wake if wake and wake.phrase.casefold() == PHRASE.casefold() else None
        self.providers = Providers()
        self.settings = SpeechSettings()
        self.phase: Phase = "disabled"
        self.session: UUID | None = None
        self.mode: Literal["push_to_talk", "hands_free"] | None = None
        self.expires = 0.
        self.expiry_utc: datetime | None = None
        self.muted = False
        self.detail = "Voice is disabled. The microphone has not been opened."
        self.level = 0.
        self.capture_id: UUID | None = None
        self.transcript: str | None = None
        self.review_until = 0.
        self.result: str | None = None
        self.job: asyncio.Task | None = None
        self.routing = False
        self.starting_capture = False
        self.wake_job: asyncio.Task | None = None
        self.probe_job: asyncio.Task | None = None
        self.probed_at = float("-inf")
        self.last_audio = float("-inf")
        self.last_wake = float("-inf")
        self.monitor = asyncio.create_task(self._monitor())

    def refresh(self) -> None:
        if (self.probe_job is None or self.probe_job.done()) and self.elapsed() - self.probed_at >= 15:
            self.probe_job = asyncio.create_task(self._inventory())

    async def _inventory(self) -> None:
        self.probed_at = self.elapsed()
        try:
            self.providers = await self.speech.inventory()
            self.actions.executor.packages = set(self.providers.packages)
        except (SpeechUnavailable, OSError):
            self.providers = Providers(probe="unavailable")

    def status(self, session: UUID) -> VoiceStatus:
        owns = self.valid(session)
        return VoiceStatus(
            phase=self.phase if owns else "disabled", enabled=owns, mode=self.mode if owns else None,
            expires_utc=self.expiry_utc if owns else None, muted=self.muted if owns else False,
            mic_active=owns and not self.muted and (self.phase == "listening" or bool(self.wake_job)),
            level=self.level if owns and self.phase == "listening" else 0,
            providers=self.providers, wake_available=self.wake is not None,
            settings=self.settings if owns else SpeechSettings(), captured_text=self.transcript if owns else None,
            capture_id=self.capture_id if owns else None,
            detail=self.detail if owns else "Voice is disabled in this owner session.",
            result=self.result if owns else None, action=self.actions.status(session),
        )

    def valid(self, session: UUID) -> bool:
        return self.session == session and self.elapsed() < self.expires and self.actions.unlocked()

    def require(self, session: UUID) -> None:
        if not self.valid(session):
            raise ActionError("voice_disarmed", "Enable voice in an unlocked owner session first.", 403)

    async def enable(self, request: EnableVoice) -> None:
        if self.live_active:
            raise ActionError("voice_busy", "End TRION Live before enabling desktop voice.")
        if not self.actions.unlocked():
            raise ActionError("desktop_locked", "An unlocked local Windows desktop is required.", 403)
        if request.mode == "hands_free" and not self.wake:
            raise ActionError("wake_unavailable", "A verified Hey Trion detector is unavailable. Use push-to-talk.")
        if self.session and self.valid(self.session) and self.session != request.session_id:
            raise ActionError("voice_busy", "Voice is already enabled in another owner session.")
        if self.providers.probe != "ready":
            self.refresh()
            if self.probe_job:
                await asyncio.shield(self.probe_job)
        if not self.providers.microphones or "en-US" not in self.providers.recognizers:
            raise ActionError("speech_unavailable", "A microphone and an installed en-US desktop recognizer are required.")
        await self.disable()
        if self.live_active:
            raise ActionError("voice_busy", "End TRION Live before enabling desktop voice.")
        self.session, self.mode, self.phase = request.session_id, request.mode, "standby"
        self.expires, self.expiry_utc = self.elapsed() + VOICE_SECONDS, self.clock() + timedelta(seconds=VOICE_SECONDS)
        self.muted = False
        self.detail = "Push-to-talk is available. Microphone opens only on capture." if not self.wake or self.mode == "push_to_talk" else "Waiting for Hey Trion."

    def _clear_capture(self) -> None:
        self.capture_id = self.transcript = None
        self.level = 0.

    async def _cancel(self, name: str) -> None:
        task = getattr(self, name)
        if task and task is not asyncio.current_task() and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if getattr(self, name) is task:
            setattr(self, name, None)

    async def disable(self) -> None:
        self.session, self.mode, self.expiry_utc, self.expires = None, None, None, 0
        await self._cancel("wake_job")
        await self._cancel("job")
        self._clear_capture()
        self.result = None
        self.phase = "disabled"
        self.detail = "Voice is disabled. Microphone resources were released."

    async def mute(self, request: MuteInput) -> None:
        self.require(request.session_id)
        self.muted = request.muted
        if request.muted:
            await self._cancel("wake_job")
            if self.phase in ("preparing", "listening", "transcribing", "review", "wake_detected"):
                await self._cancel("job")
                self._clear_capture()
                self.phase = "standby"
            self.detail = "Microphone muted." if self.phase != "speaking" else "Microphone muted while speaking."
        else:
            self.detail = "Microphone unmuted. Capture follows the selected voice mode."

    async def set_speech(self, entry: SetSpeech) -> None:
        self.require(entry.session_id)
        if entry.settings.voice and entry.settings.voice not in {item.name for item in self.providers.voices}:
            raise ActionError("voice_unavailable", "Choose an installed Windows voice.", 422)
        self.settings = entry.settings
        if not self.settings.speak and self.phase == "speaking":
            await self.stop(entry.session_id)

    async def stop(self, session: UUID) -> None:
        self.require(session)
        await self._cancel("job")
        await self._cancel("wake_job")
        self._clear_capture()
        self.last_audio = self.elapsed()
        self.phase, self.detail = "standby", "Voice activity stopped."

    def _busy(self) -> bool:
        return self.routing or self.starting_capture or bool(self.job and not self.job.done())

    async def begin(self, session: UUID, *, triggered: bool = False) -> None:
        self.require(session)
        if self.muted or self._busy():
            raise ActionError("voice_busy", "Stop the current activity or unmute the microphone first.")
        self.starting_capture = True
        try:
            await self._cancel("wake_job")
            self.require(session)
            if self.muted:
                raise ActionError("voice_busy", "Unmute the microphone before capturing.")
            self._clear_capture()
            self.result = None
            self.phase = "wake_detected" if triggered else "preparing"
            self.detail = "Hey Trion detected." if triggered else "Opening the default microphone."
            self.job = asyncio.create_task(self._capture(session, triggered))
        finally:
            self.starting_capture = False

    async def _capture(self, session: UUID, triggered: bool) -> None:
        def notify(event: str, level: float) -> None:
            if self.valid(session) and not self.muted:
                self.phase = "listening" if event == "listening" else "transcribing"
                self.detail = "Listening locally." if event == "listening" else "Finalizing local speech recognition."
                self.level = level

        try:
            text = await self.speech.recognize(notify)
            if not self.valid(session) or self.muted:
                return
            if not text:
                self.phase, self.detail = "standby", "No confident command was recognized."
            else:
                self.transcript, self.capture_id = text[:500], uuid4()
                self.review_until = self.elapsed() + REVIEW_SECONDS
                self.phase, self.detail = "review", "Review the recognized text before sending."
                phrase = " ".join(text.casefold().strip(" .?!").split())
                if triggered and phrase not in COMMANDS:
                    await self._route(session, text)
        except (SpeechUnavailable, ActionError) as error:
            self.phase, self.detail = "error", error.detail if isinstance(error, ActionError) else str(error)
        finally:
            self.level = 0
            self.last_audio = self.elapsed()

    async def dispatch(self, request: Dispatch) -> Proposal | None:
        self.require(request.session_id)
        if (self._busy() or self.muted or request.capture_id != self.capture_id or not self.transcript
                or self.elapsed() >= self.review_until):
            raise ActionError("capture_unavailable", "Capture a fresh, reviewed command first.", 422)
        self.routing = True
        try:
            return await self._route(request.session_id, self.transcript)
        finally:
            self.routing = False

    async def _route(self, session: UUID, text: str) -> Proposal | None:
        self._clear_capture()
        phrase = " ".join(text.casefold().strip(" .?!").split())
        if phrase in CANCEL_COMMANDS:
            pending = self.actions.pending
            if not pending:
                raise ActionError("not_cancellable", "No pending TRION action can still be cancelled.")
            result = self.actions.cancel(Cancellation(session_id=session, action_id=pending.id))
            self._speak_job(result.detail, session)
            return None
        if phrase in COMMANDS:
            self.phase, self.detail = "executing", "Checking owner authorization for the registered action."
            try:
                result = await self.actions.propose(ActionRequest(session_id=session, target=COMMANDS[phrase]))
            except ActionError as error:
                self.phase, self.detail = "error", error.detail
                raise
            if result.challenge:
                self.phase = "awaiting_confirmation"
                self.detail = result.action.label + ". Save unsaved work. Confirm this exact action in the HUD."
                self._speak_job(self.detail, session, after="awaiting_confirmation")
            else:
                self._speak_job(result.action.detail, session)
            return result
        if re.match(r"^(open|launch|execute|run|confirm|cancel|lock|restart|shutdown|shut down)\b", phrase):
            self.phase, self.detail = "error", "This is not a registered voice action."
            raise ActionError("unknown_voice_action", self.detail, 422)
        self.phase, self.detail = "thinking", "Submitting the command to the local diagnostic assistant."
        request = UserMessage(request_id=uuid4(), message=text[:500], allow_gemini=False)
        try:
            self.assistant.submit(session, request, memory_authorized=True)
        except AssistantBusy:
            self.phase, self.detail = "error", "The local assistant is busy."
            raise ActionError("assistant_busy", self.detail) from None
        self.job = asyncio.create_task(self._answer(session, request.request_id))
        return None

    async def _answer(self, session: UUID, identifier: UUID) -> None:
        try:
            async with asyncio.timeout(23):
                while self.valid(session):
                    state = self.assistant.state(session)
                    turn = next((item for item in state.turns if item.request_id == identifier), None)
                    if turn and state.active_request != identifier:
                        if turn.reply:
                            summary = " ".join([turn.reply.summary, *(item.text for item in turn.reply.observations[:2])])
                            await self._speak(summary, session)
                        else:
                            self.phase, self.detail = "error", "The local assistant did not complete the diagnostic."
                        return
                    self.phase = "calling_tool" if turn and turn.events[-1].state == "calling_tool" else "thinking"
                    await asyncio.sleep(.2)
        except TimeoutError:
            self.phase, self.detail = "error", "The diagnostic response timed out."
        finally:
            if self.assistant.state(session).active_request == identifier:
                self.assistant.cancel(session, identifier)

    def _speak_job(self, text: str, session: UUID, *, after: Phase = "completed") -> None:
        self.job = asyncio.create_task(self._speak(text, session, after))

    async def _speak(self, text: str, session: UUID, after: Phase = "completed") -> None:
        self.result = text[:450]
        try:
            if self.valid(session) and self.settings.speak and self.settings.volume and self.providers.voices:
                await self._cancel("wake_job")
                self.phase, self.detail = "speaking", "Windows is synthesizing the response locally."
                await self.speech.synthesize(self.result, self.settings)
            self.phase, self.detail = after, self.result
        except SpeechUnavailable as error:
            self.phase, self.detail = "error", str(error)
        finally:
            self.last_audio = self.elapsed()

    async def _await_wake(self, session: UUID) -> None:
        try:
            if self.wake and await self.wake.wait(self.settings.sensitivity):
                if self.valid(session) and not self.muted and self.elapsed() - self.last_wake >= WAKE_COOLDOWN:
                    self.last_wake = self.elapsed()
                    self.wake_job = None
                    await self.begin(session, triggered=True)
        except SpeechUnavailable as error:
            self.mode, self.phase, self.detail = "push_to_talk", "error", str(error)
        finally:
            if self.wake_job is asyncio.current_task():
                self.wake_job = None

    async def _monitor(self) -> None:
        previous = self.elapsed()
        prior_utc = self.clock()
        while True:
            await asyncio.sleep(.5)
            now = self.elapsed()
            wall = self.clock()
            if now - previous > 3 or not 0 <= (wall - prior_utc).total_seconds() <= 3:
                self.actions.disarm()
                if self.session:
                    await self.disable()
            previous = now
            prior_utc = wall
            self.actions.expire()
            session = self.session
            if not session:
                continue
            if not self.valid(session):
                await self.disable()
                continue
            if self.capture_id and now >= self.review_until:
                self._clear_capture()
                self.phase, self.detail = "standby", "The voice review expired."
            if (self.wake and self.mode == "hands_free" and not self.wake_job and not self._busy() and not self.muted
                    and not self.capture_id and not self.actions.pending and now - self.last_audio >= WAKE_COOLDOWN):
                self.wake_job = asyncio.create_task(self._await_wake(session))

    async def close(self) -> None:
        self.monitor.cancel()
        await asyncio.gather(self.monitor, return_exceptions=True)
        await self.disable()
        await self._cancel("probe_job")
        await self.actions.close()
