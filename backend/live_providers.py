"""Local Live reasoning adapters. Speech transport is independent from model routing."""
import asyncio
import re
from collections.abc import AsyncIterator
from typing import Protocol
from uuid import UUID, uuid4

from backend.assistant import Assistant
from backend.assistant_models import Reply, UserMessage
from backend.assistant_tools import classify
from backend.gateway_adapters import Adapter, Rejected, read_object
from backend.gateway_models import Chat, GatewayError
from backend.gateway_service import TRANSIENT, Gateway
from backend.gateway_transport import sse_events


class LiveProvider(Protocol):
    def answer(self, session: UUID, text: str, context: list[dict]) -> AsyncIterator[str]: ...


class DiagnosticProvider:
    def __init__(self, assistant: Assistant) -> None:
        self.assistant = assistant

    async def answer(self, session: UUID, text: str, context: list[dict]) -> AsyncIterator[str]:
        internal, identity = uuid4(), uuid4()
        self.assistant.submit(internal, UserMessage(request_id=identity, message=text, allow_gemini=False))
        try:
            await self.assistant.wait(internal)
            state = self.assistant.state(internal)
            turn = next((item for item in state.turns if item.request_id == identity), None)
            if turn is None or turn.reply is None:
                raise GatewayError("live_reply_unavailable", "The local diagnostic assistant could not answer.")
            yield self.format_answer(text, turn.reply)
        finally:
            if self.assistant.state(internal).active_request == identity:
                self.assistant.cancel(internal, identity)
                await self.assistant.wait(internal)
            self.assistant.clear(internal)

    @staticmethod
    def format_answer(text: str, reply: Reply) -> str:
        intent = classify(text, None)
        phrase = " ".join(text.casefold().strip(" .?!").split())
        if intent and intent.kind == "report" and reply.save_scope == intent.scope:
            for metric, query, description in (
                ("cpu", r"(?:cpu|processor)(?: usage| utilization)?", "CPU usage"),
                ("memory", r"(?:ram|memory)(?: usage| utilization)?", "RAM usage"),
                ("storage_free", r"(?:available|free) (?:storage|disk space)", "available system storage"),
            ):
                pattern = rf"(?:(?:check|show|tell) (?:me )?|what is |what's )?(?:my |the )?(?:current )?{query}"
                if re.fullmatch(pattern, phrase):
                    reading = reply.live_readings.get(metric)
                    if reading is None:
                        return f"Your current {description} is unavailable."
                    return f"Your current {description} is {reading}."
            if re.fullmatch(r"how much (?:storage|disk space) is (?:available|free)", phrase):
                free = reply.live_readings.get("storage_free")
                return f"You have {free} of system storage available." if free else "Current free space is unavailable."
            if re.fullmatch(r"how much (?:ram|memory) is (?:available|free)", phrase):
                free = reply.live_readings.get("memory_available")
                return f"You have {free} of RAM available." if free else "Available RAM is unknown."
            if re.fullmatch(r"how much (?:ram|memory|cpu) am i using", phrase):
                metric = "cpu" if intent.scope == "cpu" else "memory"
                value = reply.live_readings.get(metric)
                return f"Your current {metric == 'cpu' and 'CPU' or 'RAM'} usage is {value}." if value else "Usage is unavailable."
        return " ".join([reply.summary, *(item.text for item in reply.observations[:2])])


class OllamaProvider:
    """Use only the configured local route and its real gateway budget ledger."""

    def __init__(self, gateway: Gateway) -> None:
        self.gateway = gateway

    async def answer(self, session: UUID, text: str, context: list[dict]) -> AsyncIterator[str]:
        policy = self.gateway.store.policy()
        target = next((item for item in policy.targets if item.provider == "ollama"), None)
        if target is None:
            raise GatewayError("live_model_unavailable", "Configure a local Ollama route in Gateway first.")
        chat = Chat.model_validate({"model": "trion-auto", "stream": True, "max_tokens": 256,
            "messages": [*context[-4:], {"role": "user", "content": text}]})
        demand = len(chat.model_dump_json(exclude_none=True).encode("utf-8")) + 64 * len(chat.messages) + chat.output_limit
        if demand > policy.max_context_tokens:
            raise GatewayError("context_limit", "The Live turn exceeds the local gateway context limit.")
        state = self.gateway.health["ollama"]
        if self.gateway.monotonic() < state.until or state.recovering:
            raise GatewayError("provider_cooldown", "Ollama is in cooldown.")
        adapter: Adapter = self.gateway.adapter_factory("ollama")
        recovering = bool(state.failures)
        if recovering:
            state.recovering = True
        dispatched = False
        try:
            model = await adapter.discover(target.model, None, minimum_context=demand)
            if demand > model.context or not model.stream:
                raise GatewayError("unsupported_capability", "The local model cannot stream this turn.")
            if self.gateway.store.policy() != policy or self.gateway.monotonic() < state.until:
                raise GatewayError("policy_changed", "The local route policy changed during discovery.")
            self.gateway.store.reserve(target, self.gateway.clock(), demand, 0)
            complete = False
            dispatched = True
            async with adapter.completion(model, chat, None) as reply:
                await adapter.rejected(reply)
                if "text/event-stream" not in reply.headers.get("content-type", ""):
                    raise GatewayError("invalid_upstream", "The local model returned an unsupported response.")
                async for frame in sse_events(reply):
                    if frame == b"[DONE]":
                        if complete:
                            state.failures, state.until, state.status = 0, 0, "responded"
                            return
                        break
                    data = read_object(frame)
                    choices = data.get("choices")
                    if not isinstance(choices, list) or len(choices) > 1:
                        raise GatewayError("invalid_upstream", "The local model returned an unsupported response.")
                    if choices and isinstance(choices[0], dict):
                        option = choices[0]
                        delta = option.get("delta")
                        if isinstance(delta, dict) and isinstance(delta.get("content"), str):
                            if delta["content"]:
                                yield delta["content"]
                        complete |= option.get("finish_reason") in ("stop", "length")
            raise GatewayError("upstream_interrupted", "The local model stream ended early.")
        except Rejected as error:
            self.gateway.trip(state, error.code, error.retry)
            raise
        except GatewayError as error:
            if dispatched:
                self.gateway.trip(state, error.code, error.retry)
            raise
        except TRANSIENT as error:
            self.gateway.trip(state, "provider_connection")
            raise GatewayError("provider_connection", "The local Ollama server could not be reached.") from error
        finally:
            if recovering:
                state.recovering = False
