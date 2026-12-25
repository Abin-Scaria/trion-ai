"""Bounded, in-memory assistant orchestration owned by the FastAPI event loop."""
import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from time import monotonic, perf_counter
from uuid import UUID

from backend.assistant_evidence import compose
from backend.assistant_models import Activity, AssistantSettings, Conversation, Reply, State, Turn, UserMessage
from backend.assistant_provider import GeminiProvider, ProviderFailure
from backend.assistant_tools import ACTION_TERMS, Intent, ToolRegistry, ToolRun, classify
from backend.system_memory import MemoryService, memory_intent
from backend.feedback import FeedbackService, feedback_intent

MAX_TURNS = 8
MAX_SESSIONS = 16
MAX_ACTIVE = 2
SESSION_SECONDS = 1800


class AssistantBusy(Exception):
    pass


@dataclass
class Session:
    conversation: Conversation
    last_seen: float
    intent: Intent | None = None
    task: asyncio.Task | None = None


class Assistant:
    def __init__(self, tools: ToolRegistry, settings: AssistantSettings, clock: Callable[[], datetime],
                 *, provider: GeminiProvider | None = None, elapsed: Callable[[], float] = monotonic,
                 memory: MemoryService | None = None, feedback: FeedbackService | None = None,
                 activity: Callable[[str, UUID, str], None] | None = None) -> None:
        self.activity = activity
        self.tools = tools
        self.provider = provider or GeminiProvider(settings)
        self.clock = clock
        self.elapsed = elapsed
        self.memory = memory
        self.feedback = feedback
        self._sessions: dict[UUID, Session] = {}

    def _prune(self) -> None:
        now = self.elapsed()
        for key, value in list(self._sessions.items()):
            if value.task is None and now - value.last_seen >= SESSION_SECONDS:
                del self._sessions[key]

    def state(self, session_id: UUID) -> Conversation:
        self._prune()
        session = self._sessions.get(session_id)
        if session:
            session.last_seen = self.elapsed()
            return session.conversation.model_copy(deep=True)
        return Conversation(session_id=session_id)

    def submit(self, session_id: UUID, request: UserMessage, *, memory_authorized: bool = False) -> Conversation:
        self._prune()
        session = self._sessions.get(session_id)
        if session and any(turn.request_id == request.request_id for turn in session.conversation.turns):
            return self.state(session_id)
        if ((session and session.task is not None)
                or sum(item.task is not None for item in self._sessions.values()) >= MAX_ACTIVE):
            raise AssistantBusy
        if session is None:
            if len(self._sessions) >= MAX_SESSIONS:
                oldest = min((item for item in self._sessions.values() if item.task is None), key=lambda item: item.last_seen)
                del self._sessions[oldest.conversation.session_id]
            session = Session(Conversation(session_id=session_id), self.elapsed())
            self._sessions[session_id] = session
        turn = Turn(request_id=request.request_id, user_message=request.message, requested_utc=self.clock(),
                    events=[self._event("processing", "Processing the diagnostic request.")])
        session.conversation.turns = [*session.conversation.turns, turn][-MAX_TURNS:]
        session.conversation.active_request = request.request_id
        session.task = asyncio.create_task(self._respond(session, turn, request, memory_authorized))
        if self.activity:
            self.activity("request_started", turn.request_id, "started")
        session.task.add_done_callback(lambda task: self._release(session, turn, task))
        return self.state(session_id)

    def _release(self, session: Session, turn: Turn, finished: asyncio.Task) -> None:
        if self.activity:
            status = "cancelled" if finished.cancelled() else "completed" if turn.reply and not turn.error else "failed"
            self.activity("request_finished", turn.request_id, status)
        if session.task is finished:
            session.task = None
            session.conversation.active_request = None
            session.last_seen = self.elapsed()

    async def wait(self, session_id: UUID) -> None:
        session = self._sessions.get(session_id)
        if session and session.task:
            await asyncio.shield(asyncio.gather(session.task, return_exceptions=True))

    def cancel(self, session_id: UUID, request_id: UUID) -> Conversation:
        session = self._sessions.get(session_id)
        if session and session.conversation.active_request == request_id and session.task:
            turn = session.conversation.turns[-1]
            turn.events.append(self._event("cancelled", "Request cancelled."))
            session.task.cancel()
            # Leave the task registered until it unwinds so callers cannot queue work through cancellation.
            session.conversation.active_request = None
        return self.state(session_id)

    def clear(self, session_id: UUID) -> Conversation:
        session = self._sessions.get(session_id)
        if session and session.task:
            raise AssistantBusy
        self._sessions.pop(session_id, None)
        return Conversation(session_id=session_id)

    async def close(self) -> None:
        tasks = [session.task for session in self._sessions.values() if session.task]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.tools.close()

    def _event(self, state: State, detail: str) -> Activity:
        return Activity(state=state, at_utc=self.clock(), detail=detail)

    async def visible(self, snapshot: Conversation, memory_authorized: bool) -> Conversation:
        replies = [turn.reply for turn in snapshot.turns if turn.reply and turn.reply.historical]
        ids = [item.id for reply in replies for item in reply.historical]
        live = (await asyncio.to_thread(self.memory.store.visible, ids, self.clock())
                if self.memory and memory_authorized and ids else set())
        for reply in replies:
            reply.historical = [item for item in reply.historical if item.id in live]
        feedback_replies = [turn.reply for turn in snapshot.turns if turn.reply and turn.reply.feedback_history]
        feedback_ids = [item.id for reply in feedback_replies for item in reply.feedback_history]
        visible_feedback = (await asyncio.to_thread(self.feedback.visible, feedback_ids, self.clock())
                            if self.feedback and memory_authorized and feedback_ids else set())
        for reply in feedback_replies:
            reply.feedback_history = [item for item in reply.feedback_history if item.id in visible_feedback]
            if reply.feedback_evaluation_id not in visible_feedback:
                reply.feedback_evaluation = None
                reply.feedback_evaluation_id = None
        return snapshot

    async def _respond(self, session: Session, turn: Turn, request: UserMessage, memory_authorized: bool) -> None:
        def emit(event: Activity) -> None:
            if session.conversation.active_request == turn.request_id:
                turn.events.append(event)

        try:
            normalized = " ".join(request.message.split())
            allowed = not ACTION_TERMS.search(normalized)
            memory_request = (memory_intent(normalized, session.intent.scope if session.intent else None)
                              if self.memory and allowed else None)
            feedback_request = feedback_intent(normalized) if self.feedback and allowed else None
            intent = classify(request.message, session.intent)
            if feedback_request:
                async with asyncio.timeout(5):
                    mode, rating = feedback_request
                    if mode == "propose":
                        previous = next((item.reply for item in reversed(session.conversation.turns[:-1])
                                         if item.reply and item.reply.save_report_id and item.reply.recommendations), None)
                        turn.reply = Reply(provider="local", summary="Confirm owner feedback in the report controls."
                                           if previous else "Run a diagnostic with a recommendation before recording feedback.",
                                           save_report_id=previous.save_report_id if previous else None,
                                           save_scope=previous.save_scope if previous else None,
                                           feedback_proposal=rating if previous else None)
                    elif not memory_authorized:
                        turn.reply = Reply(provider="local", summary="Unlock System Memory to read previous owner feedback.")
                    else:
                        scope = intent.scope if intent and intent.scope != "general" else (
                            session.intent.scope if session.intent and mode != "history" else None)
                        turn.reply = await self._feedback_reply(mode, scope, emit)
            elif memory_request:
                async with asyncio.timeout(5):
                    kind, filters = memory_request
                    if kind == "save":
                        previous = next((item.reply for item in reversed(session.conversation.turns[:-1])
                                         if item.reply and item.reply.save_report_id), None)
                        turn.reply = Reply(provider="local", summary="Use Save to System Memory to confirm this report."
                                           if previous else "Run a diagnostic report before saving a memory.",
                                           save_report_id=previous.save_report_id if previous else None,
                                           save_scope=previous.save_scope if previous else None)
                    elif not memory_authorized:
                        turn.reply = Reply(provider="local", summary="Unlock System Memory to retrieve saved incidents.")
                    else:
                        turn.reply = await self._memory_reply(filters, emit)
                        if filters["category"]:
                            session.intent = Intent(filters["category"], "report")
            elif intent is None:
                turn.reply = Reply(provider="local", summary="This assistant handles read-only Windows diagnostics. "
                                   "Ask about CPU, RAM, storage, network, running processes, or model readiness.")
            else:
                async with asyncio.timeout(20):
                    run = ToolRun(self.tools, intent, emit, self.clock)
                    provider = "local"
                    if request.allow_gemini:
                        try:
                            await self.provider.run(intent, run)
                            provider = "gemini"
                        except ProviderFailure as error:
                            emit(self._event("provider_unavailable", str(error)))
                    result = run.primary_result()
                    if result is None:
                        # A failed provider's call budget does not prevent the single local fallback.
                        if request.allow_gemini and provider == "local":
                            run = ToolRun(self.tools, intent, emit, self.clock)
                        name, arguments = intent.primary()
                        result = await run.call(name, arguments)
                    emit(self._event("analyzing", "Checking the captured evidence and building the response."))
                    await asyncio.sleep(0)
                    turn.reply = compose(result, intent, provider, self.clock())
                    session.intent = intent
            if self.memory and memory_authorized and turn.reply:
                settings = await asyncio.to_thread(self.memory.store.summary, self.clock())
                turn.reply.detail = settings.settings.response_detail
                if self.feedback and turn.reply.save_report_id and len(turn.reply.recommendations) > 1:
                    captured = self.feedback.memory.captured(turn.reply.save_report_id, self.clock())
                    ranking = await asyncio.to_thread(self.feedback.rank, captured, self.clock())
                    if ranking.adjusted:
                        positions = {key: index for index, key in enumerate(ranking.recommendation_ids)}
                        turn.reply.recommendations.sort(key=lambda item: positions.get(item.recommendation_id, len(positions)))
                        turn.reply.recommendations_adapted = True
            emit(self._event("completed", "Response ready."))
        except asyncio.CancelledError:
            raise
        except TimeoutError:
            turn.error = "The diagnostic request timed out. Try again shortly."
            emit(self._event("error", turn.error))
        except Exception:
            turn.error = "The local diagnostic request could not be completed."
            emit(self._event("error", turn.error))
        finally:
            session.conversation.active_request = None
            session.last_seen = self.elapsed()
            session.task = None

    async def _feedback_reply(self, mode: str, scope: str | None, emit: Callable[[Activity], None]) -> Reply:
        if self.feedback is None:
            raise RuntimeError("Feedback is unavailable.")
        tool, start = "retrieve_feedback", perf_counter()
        emit(Activity(state="calling_tool", at_utc=self.clock(), detail="Reading local owner feedback.", tool=tool, outcome="running"))
        try:
            cards, comparison = await asyncio.to_thread(self.feedback.assistant_records, self.clock(), scope, mode)
        except (Exception, asyncio.CancelledError):
            emit(Activity(state="calling_tool", at_utc=self.clock(), detail="Feedback lookup could not complete.",
                          tool=tool, outcome="failed", duration_ms=(perf_counter() - start) * 1000))
            raise
        emit(Activity(state="calling_tool", at_utc=self.clock(), detail="Local feedback lookup completed.",
                      tool=tool, outcome="completed", duration_ms=(perf_counter() - start) * 1000))
        emit(self._event("analyzing", "Separating owner feedback from measured changes."))
        return Reply(provider="local", feedback_history=cards,
                     feedback_evaluation=comparison.evaluation if comparison else None,
                     feedback_evaluation_id=comparison.id if comparison else None,
                     summary="These historical records reflect owner feedback. Prior outcomes do not establish current effectiveness."
                             if cards else "No matching owner feedback is available.")

    async def _memory_reply(self, filters: dict, emit: Callable[[Activity], None]) -> Reply:
        if self.memory is None:
            raise RuntimeError("Memory is unavailable.")
        tool = "retrieve_system_memory"
        start = perf_counter()
        emit(Activity(state="calling_tool", at_utc=self.clock(), detail="Reading owner-approved historical records.",
                      tool=tool, outcome="running"))
        try:
            current, matches = await asyncio.to_thread(self.memory.retrieve, now=self.clock(), **filters)
        except (Exception, asyncio.CancelledError):
            emit(Activity(state="calling_tool", at_utc=self.clock(), detail="Memory retrieval did not complete.",
                          tool=tool, outcome="failed", duration_ms=(perf_counter() - start) * 1000))
            raise
        emit(Activity(state="calling_tool", at_utc=self.clock(), detail="Local memory retrieval completed.",
                      tool=tool, outcome="completed", duration_ms=(perf_counter() - start) * 1000))
        emit(self._event("analyzing", "Separating historical evidence from current observations."))
        reply = (compose(current, Intent(current.scope, "report"), "local", self.clock()) if current
                 else Reply(provider="local", summary=""))
        reply.historical = matches
        reply.summary = (
            "Saved records describe past conditions. Check current evidence before repeating any action."
            if matches else "No matching saved memory was available."
        )
        return reply
