"""Single owner Live session with bounded local audio and deterministic action routing."""
import asyncio
import math
import re
from collections import deque
from collections.abc import Callable
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import datetime
from time import monotonic
from uuid import UUID, uuid4

from backend.activity_events import publish
from backend.assistant import AssistantBusy
from backend.assistant_tools import classify
from backend.computer import ComputerUse
from backend.automation import Automation
from backend.applications import Applications
from backend.computer_models import CONTROL_PHRASE, Command
from backend.desktop_actions import ActionError, ActionRequest, Cancellation, Confirmation, Proposal
from backend.desktop_voice import CANCEL_COMMANDS, COMMANDS, DesktopVoice
from backend.gateway_models import GatewayError
from backend.gateway_service import Gateway
from backend.live_models import Confirm, Control, Phase, Preferences, Start, Text
from backend.live_providers import DiagnosticProvider, OllamaProvider
from backend.vision import VISUAL_QUESTION, Vision
from backend.windows_speech import Providers, SpeechSettings, SpeechUnavailable

HEARTBEAT_SECONDS = 6
MAX_TEXT = 1600
SPEAKER_SETTLE_SECONDS = .35
SPEECH_RETRY = "I didn't catch that. Please repeat your question or type it."
SENSITIVE = {"lock", "restart", "shutdown"}
ACTION = re.compile(r"^(?:(?:can|could|would) you |please )?(open|launch|run|execute|lock|restart|shutdown|shut down|confirm|cancel)\b")
MIXED = re.compile(r"\s+and\s+(?=(?:tell|explain|show|what|why|how|check|give)\b)")


def intent(text: str) -> tuple[str | None, str, bool]:
    first, *rest = MIXED.split(" ".join(text.strip().split()), maxsplit=1)
    phrase = first.casefold().strip(".?!, ")
    phrase = re.sub(r"^(?:(?:can|could|would) you |please )+", "", phrase)
    phrase = phrase.removesuffix(" please").strip()
    if phrase in CANCEL_COMMANDS and not rest:
        return "cancel_action", "", False
    target = COMMANDS.get(phrase)
    return (target, rest[0] if rest else "", False) if target else (None, text, bool(ACTION.match(phrase)))


@dataclass
class Session:
    config: Start
    opened: float
    heartbeat: float
    preferences: Preferences
    phase: Phase = "connecting"
    detail: str = "Checking local speech providers."
    providers: Providers = field(default_factory=Providers)
    mic_enabled: bool = False
    muted: bool = False
    paused: bool = False
    mic_active: bool = False
    capturing: bool = False
    speaker_active: bool = False
    capture_after: float = 0.
    level: float = 0.0
    heard: str | None = None
    response: str = ""
    history: deque[dict] = field(default_factory=lambda: deque(maxlen=12))
    turn_id: int = 0
    display_input: str = ""
    spoken_input: bool = False
    private_turn: bool = False
    pending: Proposal | None = None
    context: list[dict] = field(default_factory=list)
    retry_question: str | None = None
    reasoning_provider: str | None = None
    visual_target: UUID | None = None
    companion: bool = False
    ending: bool = False
    seen: set[UUID] = field(default_factory=set)
    task: asyncio.Task | None = None

    @property
    def id(self) -> UUID:
        return self.config.session_id


class Live:
    def __init__(self, desktop: DesktopVoice, gateway: Gateway, clock: Callable[[], datetime],
                 elapsed: Callable[[], float] = monotonic) -> None:
        self.desktop, self.gateway, self.clock, self.elapsed = desktop, gateway, clock, elapsed
        self.speech = desktop.speech
        self.local = DiagnosticProvider(desktop.assistant)
        self.ollama = OllamaProvider(gateway)
        self.vision = Vision(lambda event, identity: publish(gateway.store.repository, clock(), "vision", event,
                                                           request_id=str(identity)), clock, elapsed)
        self.computer = ComputerUse(clock, elapsed, self.computer_session, self.computer_scope,
            lambda event, identity: publish(gateway.store.repository, clock(), "computer", event, request_id=str(identity)))
        self.automation = Automation(self.computer, elapsed,
            lambda event, identity: publish(gateway.store.repository, clock(), "automation", event, request_id=str(identity)))
        self.current: Session | None = None
        self.applications = Applications(self.computer_session, elapsed)
        self.started: deque[UUID] = deque(maxlen=64)
        self.lock = asyncio.Lock()
        self.monitor: asyncio.Task | None = None

    def event(self, kind: str, session: Session | None = None) -> None:
        publish(self.gateway.store.repository, self.clock(), "live", kind,
                request_id=str(session.id) if session else None)

    def computer_session(self, identity: UUID) -> bool:
        session = self.current
        return bool(session and session.id == identity and session.phase != "ended" and not session.paused
                    and self.valid(session))

    def computer_scope(self, identity: UUID) -> UUID | None:
        grant = self.vision.grant
        if grant and grant.session_id == identity and grant.phase == "active" and grant.surface == "window":
            return grant.target_id
        return None

    def require(self, identity: UUID) -> Session:
        session = self.current
        if not session or session.id != identity or session.ending or session.phase == "ended":
            raise GatewayError("live_session_unavailable", "Start a new Live session.", 409)
        return session

    def status(self, identity: UUID) -> dict:
        session = self.current
        capabilities = {"local": "Windows speech with local diagnostics", "ollama": "Local text streaming with Windows speech",
                        "gemini_live": "Native audio candidate. Cloud transport and trusted billing unavailable.",
                        "openai_realtime": "Native audio candidate. Adapter unavailable.",
                        "nvidia": "No Live audio adapter."}
        if not session or session.id != identity:
            return {"phase": "inactive", "capabilities": capabilities}
        pending = session.pending
        action = self.desktop.actions.pending
        matching = action and self.desktop.actions.session == session.id
        confirmable = matching and pending and action.id == pending.action.id and session.phase == "awaiting_confirmation"
        cancellable = matching and action.state == "countdown"
        vision = self.vision.status(identity, pending=True)
        approved_response = not session.visual_target or (
            vision.get("target_id") == str(session.visual_target) and vision.get("fresh"))
        return {"phase": session.phase, "detail": session.detail, "capabilities": capabilities,
                "provider": session.config.provider, "language": session.config.language,
                "vision": vision,
                "computer": self.computer.status(identity),
                "automation": self.automation.status(identity),
                "application": self.applications.status(identity),
                "applications": self.applications.discover(),
                "reasoning_provider": session.reasoning_provider, "retry_available": bool(session.retry_question),
                "elapsed_seconds": min(session.config.max_seconds, int(self.elapsed() - session.opened)),
                "mic_enabled": session.mic_enabled, "mic_active": session.mic_active, "speaker_active": session.speaker_active,
                "speaker_muted": session.config.speaker_muted,
                "muted": session.muted, "paused": session.paused, "level": session.level,
                "response": session.response if approved_response else "",
                "history": [*session.history, *self._current_turn(session)],
                "transcript": session.heard if session.config.transcript and approved_response else None,
                "voices": [voice.model_dump() for voice in session.providers.voices],
                "microphones": session.providers.microphone_names,
                "pending_action": {"id": str(action.id), "label": action.label, "state": action.state}
                if confirmable or cancellable else None,
                "preferences": session.preferences.model_dump(mode="json", exclude={"session_id"})}

    @staticmethod
    def _current_turn(session: Session) -> list[dict]:
        if not session.turn_id or session.private_turn:
            return []
        return [{"id": session.turn_id, "input": session.display_input, "speech": session.spoken_input,
                 "answer": session.response}]

    async def start(self, options: Start) -> None:
        async with self.lock:
            current = self.current
            if current and current.phase != "ended":
                raise GatewayError("live_busy", "End the active Live session first.", 409)
            if options.session_id in self.started:
                raise GatewayError("live_session_reused", "Use a fresh session to grant Live permissions.", 409)
            if not self.desktop.actions.unlocked():
                raise GatewayError("live_desktop_locked", "Unlock Windows before starting Live.", 403)
            if options.microphone and not options.microphone_consent:
                raise GatewayError("live_mic_consent", "Authorize microphone use for this session.", 403)
            if options.provider not in ("local", "ollama"):
                self.event("provider_unavailable")
                if not options.cloud_audio_consent:
                    raise GatewayError("live_cloud_consent", "Cloud audio requires separate owner consent.", 403)
                raise GatewayError("billing_unverified", "No eligible cloud audio adapter or verified billing bound.", 403)
            if options.language != "en-US":
                raise GatewayError("live_language_unavailable", "This build verifies only the en-US Windows speech path.", 422)
            actions = self.desktop.actions
            if options.actions_consent and (actions.session is not None or actions.pending is not None):
                raise GatewayError("live_actions_busy", "End the existing desktop action lease first.", 409)
            now = self.elapsed()
            session = Session(options, now, now, Preferences(session_id=options.session_id),
                              mic_enabled=options.microphone)
            self.current = session
            self.desktop.live_active = True
            try:
                await self.desktop.disable()
                if options.actions_consent:
                    actions.arm(session.id)
            except BaseException:
                self.desktop.live_active = False
                self.current = None
                raise
            self.started.append(session.id)
            self.event("session_started", session)
            if options.microphone:
                self.event("microphone_permission_changed", session)
            session.task = asyncio.create_task(self._cycle(session, initialize=True))
            if self.monitor:
                self.monitor.cancel()
            self.monitor = asyncio.create_task(self._watch(session))

    async def heartbeat(self, identity: UUID) -> None:
        async with self.lock:
            session = self.require(identity)
            if not self.valid(session):
                await self._end(session, "Live expired or Windows became unavailable.")
                return
            session.heartbeat = self.elapsed()
            self._sync_pending(session)

    def valid(self, session: Session) -> bool:
        now = self.elapsed()
        return (not session.ending and self.desktop.actions.unlocked() and now - session.heartbeat < HEARTBEAT_SECONDS
                and now - session.opened < session.config.max_seconds)

    async def _watch(self, session: Session) -> None:
        previous = self.clock()
        while True:
            await asyncio.sleep(.4)
            now = self.clock()
            async with self.lock:
                if self.current is not session or session.phase == "ended":
                    return
                if not self.valid(session) or not 0 <= (now - previous).total_seconds() <= HEARTBEAT_SECONDS:
                    await self._end(session, "Live stopped after a privacy timeout or Windows lock/suspend.")
                    return
                self._sync_pending(session)
                await self.applications.expire(session.id)
                await self.computer.expire(session.id)
            previous = now

    def _sync_pending(self, session: Session) -> None:
        if session.pending:
            actions = self.desktop.actions
            actions.expire()
            pending = actions.pending
            if not pending or pending.id != session.pending.action.id:
                session.pending = None
                session.detail = "The confirmation expired."
                session.phase = "ready"
                self._launch(session)

    def _launch(self, session: Session, text: str | None = None, *, reasoning_only: bool = False, visual: bool = False) -> None:
        if not session.task or session.task.done():
            session.task = asyncio.create_task(self._cycle(session, text=text, reasoning_only=reasoning_only, visual=visual))

    async def _cancel(self, session: Session) -> None:
        task = session.task
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        session.task = None
        session.mic_active = session.speaker_active = False
        session.level = 0.

    async def _end(self, session: Session, detail: str, *, emergency: bool = False) -> None:
        session.ending = True
        if self.desktop.actions.session == session.id:
            self.desktop.actions.disarm()
        if emergency:
            self.event("emergency_stop", session)
        if session.companion:
            session.companion = False
            self.event("companion_closed", session)
        await self.applications.close(session.id)
        await self.automation.close(session.id)
        await self.computer.stop(session.id, "emergency" if emergency else "disable")
        await self._cancel(session)
        if emergency:
            await self.vision.stop(session.id, "emergency_stop")
        else:
            await self.vision.stop(session.id)
        session.phase = "ended"
        self.desktop.live_active = False
        session.pending = None
        session.context.clear()
        session.history.clear()
        session.turn_id = 0
        session.display_input = ""
        session.retry_question = session.reasoning_provider = None
        session.seen.clear()
        session.heard = None
        session.response = ""
        session.mic_enabled = False
        session.detail = detail
        self.event("session_ended", session)

    async def control(self, entry: Control) -> None:
        async with self.lock:
            session = self.require(entry.session_id)
            op = entry.operation
            if op in ("end", "emergency"):
                await self._end(session, "Live ended. Audio and conversation resources were released.",
                                emergency=op == "emergency")
                return
            if not self.valid(session):
                await self._end(session, "Live expired or Windows became unavailable.")
                raise GatewayError("live_expired", "Start a new Live session.", 409)
            if session.phase in ("connecting", "executing") and op != "mute":
                raise GatewayError("live_busy", "Wait for the current operation or use emergency stop.", 409)
            if op in ("resume", "unmute") and session.config.microphone and not entry.microphone_consent:
                raise GatewayError("live_mic_consent", "Authorize microphone use before resuming.", 403)
            if op == "retry":
                if not session.retry_question:
                    raise GatewayError("live_no_retry", "There is no failed provider turn to retry.", 409)
                if session.mic_enabled and not entry.microphone_consent:
                    raise GatewayError("live_mic_consent", "Authorize microphone use before retrying.", 403)
                question = session.retry_question
                session.retry_question = None
                session.paused = False
                session.phase, session.detail = "reconnecting", "Retrying the previous question with the same provider."
                self._launch(session, question, reasoning_only=True)
                return
            if op == "cancel_action":
                self._cancel_action(session)
                await self._cancel(session)
                session.phase = "ready"
                self._launch(session)
                return
            if op in ("pause", "interrupt") or (op == "mute" and session.capturing):
                await self._cancel(session)
            if op == "pause":
                await self.applications.cancel(session.id)
                await self.automation.cancel(session.id)
                await self.computer.stop(session.id, "pause")
                await self.vision.stop(session.id, "screen_paused")
                session.paused = True
                if self.desktop.actions.session == session.id:
                    self.desktop.actions.disarm()
                session.pending = None
                session.phase, session.detail = "paused", "Live paused. Use Resume to continue."
                return
            if op in ("mute", "unmute"):
                session.muted = op == "mute"
                self.event("microphone_permission_changed", session)
                if session.task and not session.task.done():
                    return
            if op == "resume":
                session.paused = False
            if op == "interrupt":
                session.phase, session.detail = ("awaiting_confirmation" if session.pending else "interrupted",
                                                 "Response interrupted.")
                self.event("response_interrupted", session)
            elif not session.pending:
                session.phase, session.detail = "ready", "Live ready."
            if not session.paused and not session.pending:
                self._launch(session)

    async def configure(self, prefs: Preferences) -> None:
        async with self.lock:
            session = self.require(prefs.session_id)
            if prefs.voice and prefs.voice not in {item.name for item in session.providers.voices}:
                raise GatewayError("live_voice_unknown", "Choose an installed Windows voice.", 422)
            session.preferences = prefs
            if (prefs.mode == "silent" or prefs.volume == 0) and session.speaker_active:
                await self._cancel(session)
                session.phase = "ready"
                self.event("response_interrupted", session)
                self._launch(session)

    async def text(self, entry: Text) -> None:
        async with self.lock:
            session = self.require(entry.session_id)
            if entry.request_id in session.seen:
                return
            if not self.valid(session):
                await self._end(session, "Live expired or Windows became unavailable.")
                raise GatewayError("live_expired", "Start a new Live session.", 409)
            if session.paused or session.pending or session.phase in ("connecting", "executing"):
                raise GatewayError("live_busy", "Resume Live or finish the current action first.", 409)
            if len(session.seen) >= 200:
                raise GatewayError("live_turn_limit", "Text turn limit reached. Start a new session.", 429)
            session.seen.add(entry.request_id)
            if session.task and not session.task.done():
                await self._cancel(session)
            self._launch(session, entry.text, visual=entry.visual)

    async def confirm(self, entry: Confirm) -> None:
        async with self.lock:
            session = self.require(entry.session_id)
            pending = session.pending
            if not self.valid(session):
                await self._end(session, "Live expired or Windows became unavailable.")
                raise GatewayError("live_expired", "Start a new Live session.", 409)
            if (not pending or pending.action.id != entry.action_id or not pending.challenge
                    or session.phase != "awaiting_confirmation"):
                raise GatewayError("live_no_confirmation", "There is no matching action to confirm.", 409)
            record = await self.desktop.actions.confirm(Confirmation(session_id=session.id, action_id=entry.action_id,
                target=pending.action.target, challenge=pending.challenge))
            session.pending = None
            session.phase, session.detail = "ready", record.detail
            self._launch(session)

    def _listening(self, session: Session, event: str, level: float) -> None:
        session.mic_active = event == "listening" and not session.muted
        session.level = level if session.mic_active and math.isfinite(level) else 0.
        session.phase = "listening" if event == "listening" else "understanding"
        if event == "rejected":
            session.history.extend(self._current_turn(session))
            session.turn_id += 1
            session.display_input = ""
            session.spoken_input = True
            session.private_turn = False
            session.heard = None
            session.detail = session.response = SPEECH_RETRY
            session.reasoning_provider = None
            session.retry_question = None
            session.visual_target = None

    def _understood(self, session: Session, text: str) -> bool:
        """Do not speak the generic help response for unrecognized local dictation."""
        if text.casefold().strip(" .!") == "stop":
            return self.computer.current is not None
        if session.config.provider != "local" or VISUAL_QUESTION.search(text) or CONTROL_PHRASE.match(text):
            return True
        target, _, invalid = intent(text)
        return bool(target or invalid or classify(text, None))

    def _cancel_action(self, session: Session) -> None:
        action = self.desktop.actions.pending
        if not action or self.desktop.actions.session != session.id:
            raise ActionError("live_no_pending_action", "No pending Live action can be cancelled.")
        record = self.desktop.actions.cancel(Cancellation(session_id=session.id, action_id=action.id))
        session.pending = None
        session.detail = record.detail

    async def _cycle(self, session: Session, text: str | None = None, *, initialize: bool = False,
                     reasoning_only: bool = False, visual: bool = False) -> None:
        try:
            if initialize:
                try:
                    session.providers = await self.speech.inventory()
                except SpeechUnavailable:
                    session.providers = Providers(probe="unavailable")
                if session.config.microphone and (not session.providers.microphones or "en-US" not in session.providers.recognizers):
                    session.mic_enabled = False
                    session.detail = "Microphone or en-US recognizer unavailable. Text input remains enabled."
                    self.event("provider_unavailable", session)
                else:
                    session.detail = "Live ready."
                session.phase = "ready"
                if session.config.provider == "local":
                    self.event("provider_connected", session)
            from_speech = False
            while self.valid(session) and not session.paused and not session.pending:
                if text is not None:
                    if not reasoning_only:
                        session.history.extend(self._current_turn(session))
                        session.turn_id += 1
                        session.spoken_input = from_speech
                        session.display_input = text if not from_speech or session.config.transcript else ""
                        session.private_turn = visual or bool(VISUAL_QUESTION.search(text))
                    await self._turn(session, text, reasoning_only=reasoning_only, visual=visual)
                    text = None
                    reasoning_only = False
                    visual = False
                    continue
                if not session.mic_enabled or session.muted:
                    return
                if session.phase == "interrupted":
                    await asyncio.sleep(.15)
                delay = session.capture_after - asyncio.get_running_loop().time()
                if delay > 0:
                    await asyncio.sleep(delay)
                    continue
                session.capturing = True
                try:
                    found = await self.speech.recognize(lambda event, level: self._listening(session, event, level))
                finally:
                    session.capturing = False
                session.mic_active, session.level = False, 0.
                if found and self._understood(session, found):
                    from_speech = True
                    text = found
                else:
                    if found:
                        self._listening(session, "rejected", 0)
                    session.phase = "ready"
                    await asyncio.sleep(.15)
        except (SpeechUnavailable, TimeoutError):
            session.phase, session.detail = "error", "Windows audio failed. Microphone is disabled. Use text input."
            session.mic_enabled = False
            self.event("provider_unavailable", session)
            self.event("session_error", session)
        finally:
            session.mic_active = session.speaker_active = False
            session.level = 0.

    async def _turn(self, session: Session, text: str, *, reasoning_only: bool = False, visual: bool = False) -> None:
        session.phase = "understanding"
        session.heard = text
        session.response = ""
        session.retry_question = None
        session.reasoning_provider = None
        session.visual_target = None
        if visual or (not reasoning_only and VISUAL_QUESTION.search(text)):
            session.phase = "thinking"
            grant = self.vision.grant
            session.response = await self.vision.answer(session.id, text)
            if grant is not None and self.vision.grant is grant and grant.frame_utc:
                session.visual_target = grant.target_id
            await self._speak(session, "Screen observation is ready in the Live panel." if session.visual_target
                              else session.response)
            session.phase = "ready"
            return
        if not reasoning_only and (CONTROL_PHRASE.match(text) or
                (text.strip().casefold().rstrip(".!") == "stop" and self.computer.current)):
            session.phase = "executing"
            if text.strip().casefold().rstrip(".!") == "stop":
                await self.computer.stop(session.id, "emergency")
                session.response = "Computer Control stopped."
            else:
                try:
                    action = await self.computer.command(Command(session_id=session.id, request_id=uuid4(),
                                                                  instruction=text[:220]))
                    if action:
                        await self._reply(session, action.detail, direct=action.state == "completed",
                                          error=action.state != "completed")
                    else:
                        session.response = "Pending Workbench action cancelled."
                except GatewayError as error:
                    await self._reply(session, error.detail, error=True)
            session.phase = "ready"
            return
        target, question, invalid = (None, text, False) if reasoning_only else intent(text)
        try:
            if invalid:
                self.event("action_rejected", session)
                await self._reply(session, "Specify one registered action or use the on-screen confirmation controls.",
                                  error=True)
                return
            if target == "cancel_action":
                self._cancel_action(session)
                await self._reply(session, session.detail, direct=True)
                return
            if target:
                if not session.config.actions_consent or not self.desktop.actions.authorized(session.id):
                    raise ActionError("live_action_disarmed", "This Live session has no active owner action authorization.")
                session.phase = "executing"
                proposal = await self.desktop.actions.propose(ActionRequest(session_id=session.id, target=target))
                if target in SENSITIVE and proposal.challenge:
                    session.pending = proposal
                    await self._reply(session, "Review the exact action in the dashboard. Save your work and confirm manually.",
                                      error=True)
                    session.phase = "awaiting_confirmation"
                    return
                if proposal.action.state != "submitted":
                    raise ActionError("live_action_failed", "Windows did not submit the registered action.")
                self.event("authorized_action_executed", session)
                session.detail = proposal.action.label + " submitted to Windows."
                if not question:
                    await self._reply(session, session.detail, direct=True)
                    return
            session.phase = "thinking"
            use_ollama = session.config.provider == "ollama" and not re.search(
                r"\b(cpu|ram|memory|disk|storage|network|laptop|telemetry|process|diagnostic)\b", question, re.I)
            stream = self.ollama if use_ollama else self.local
            combined = ""
            spoken = 0
            async with asyncio.timeout(35):
                async with aclosing(stream.answer(session.id, question, session.context)) as chunks:
                    async for chunk in chunks:
                        if use_ollama and not combined:
                            self.event("provider_connected", session)
                        session.reasoning_provider = "ollama" if use_ollama else "local"
                        combined = (combined + chunk)[:MAX_TEXT]
                        session.response = combined
                        limit = combined.rfind(". ") + 1
                        if use_ollama and limit - spoken >= 180:
                            await self._speak(session, combined[spoken:limit])
                            spoken = limit
                        if len(combined) == MAX_TEXT:
                            break
            if combined:
                await self._speak(session, combined[spoken:])
                session.context = [*session.context, {"role": "user", "content": question[:500]},
                                   {"role": "assistant", "content": combined[:600]}][-8:]
                session.detail = "Response ready."
            else:
                session.detail = "The local provider returned no answer."
            session.phase = "ready"
        except ActionError as error:
            self.event("action_rejected", session)
            await self._reply(session, error.detail, error=True)
        except (AssistantBusy, GatewayError, TimeoutError, OSError, ValueError):
            self.event("provider_unavailable", session)
            session.phase = "error"
            session.detail = "Local response unavailable or interrupted. Retry the question or start with another provider."
            session.retry_question = question or None
            session.paused = True

    async def _reply(self, session: Session, text: str, *, error: bool = False, direct: bool = False) -> None:
        session.response = text
        preferences = session.preferences
        if (not direct or preferences.mode == "always") and (not error or preferences.speak_errors):
            await self._speak(session, text)
        session.phase = "ready"

    async def _speak(self, session: Session, text: str) -> None:
        settings = session.preferences
        if (not text.strip() or session.config.speaker_muted or settings.mode == "silent" or not settings.volume
                or not session.providers.voices):
            return
        if not self.valid(session):
            return

        def started() -> None:
            session.speaker_active = True
            session.phase = "speaking"

        try:
            for block in re.findall(r".{1,420}(?:\s+|$)|.{1,420}", text, flags=re.S):
                if block.strip() and self.valid(session):
                    await self.speech.speak_live(block, SpeechSettings(volume=settings.volume, voice=settings.voice), started)
        finally:
            if session.speaker_active:
                session.capture_after = asyncio.get_running_loop().time() + SPEAKER_SETTLE_SECONDS
            session.speaker_active = False
            session.phase = "thinking"

    async def close(self) -> None:
        if self.monitor:
            self.monitor.cancel()
            await asyncio.gather(self.monitor, return_exceptions=True)
        async with self.lock:
            if self.current and self.current.phase != "ended":
                await self._end(self.current, "Backend shutting down.")
