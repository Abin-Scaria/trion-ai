"""Deterministic routing and bounded, replay-safe failover."""
import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from math import ceil
from uuid import uuid4

import h11

from backend.gateway_adapters import Adapter, Model, Rejected, invalid_response, read_object
from backend.activity_events import publish
from backend.gateway_models import Chat, GatewayError, Policy, SUPPORT, Target
from backend.gateway_response import Normalizer, encode_event
from backend.gateway_store import GatewayStore
from backend.gateway_transport import ConnectFailed, sse_events
from backend.vault import Vault, VaultError
from backend.vault_secure import SecureStorageError

TRANSIENT = (OSError, h11.ProtocolError, RecursionError, ValueError)


@dataclass
class ProviderHealth:
    failures: int = 0
    until: float = 0
    recovering: bool = False
    status: str = "unchecked"


class Gateway:
    def __init__(self, store: GatewayStore, vault: Vault, clock: Callable[[], datetime],
                 adapter_factory: Callable[[str], Adapter] = Adapter,
                 verified_quote: Callable[[Target, int], int | None] | None = None,
                 monotonic: Callable[[], float] = time.monotonic):
        self.store, self.vault, self.clock = store, vault, clock
        self.adapter_factory, self.monotonic = adapter_factory, monotonic
        self.verified_quote = verified_quote
        self.health = {provider: ProviderHealth() for provider in SUPPORT}
        self.catalog: dict[str, tuple[Target, Model, float]] = {}
        self.active: dict[str, str | None] = {}
        self.tasks: dict[asyncio.Task, str] = {}

    def authorize_cost(self, target: Target, policy: Policy, context: int) -> int:
        if target.provider == "ollama":
            return 0
        if not target.remote_consent:
            raise GatewayError("privacy_policy", "External processing requires owner consent for this route.", 403)
        cents = self.verified_quote(target, context) if self.verified_quote else None
        if type(cents) is not int or cents < 0 or (cents and (
                policy.free_only or not target.paid_opt_in or cents > min(target.day_cents, target.month_cents))):
            raise GatewayError("billing_unverified", "A verified cost bound and applicable budget approval are required.", 403)
        return cents

    def provider_status(self) -> list[dict]:
        policy = self.store.policy()
        result = []
        for provider, health in self.health.items():
            target = next((item for item in policy.targets if item.provider == provider), None)
            status = health.status
            if target is None:
                status = "not_configured"
            elif provider != "ollama" and policy.profile == "local-only":
                status = "local_only"
            elif self.monotonic() < health.until:
                status = "cooldown"
            elif provider != "ollama" and self.verified_quote is None:
                status = "billing_unverified" if target.remote_consent else "consent_required"
            result.append({"provider": provider, "status": status,
                           "checked_model": self.catalog[provider][1].id if provider in self.catalog else None})
        return result

    def cancel(self, client: str | None = None) -> None:
        for task, owner in tuple(self.tasks.items()):
            if client is None or owner == client:
                task.cancel()

    async def complete(self, client: str, chat: Chat, emit: Callable[[dict | bytes], Awaitable[None]]) -> None:
        identity = uuid4().hex
        started = self.monotonic()
        outcome, reason = "failed", None
        try:
            await self.run_request(identity, client, chat, emit)
            outcome = "completed"
        except GatewayError as error:
            reason = error.code
            raise
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        finally:
            publish(self.store.repository, self.clock(), "gateway", "request", client_id=client, request_id=identity,
                    status=outcome, reason=reason, duration_ms=max(0, round((self.monotonic() - started) * 1000)))

    async def run_request(self, identity: str, client: str, chat: Chat,
                          emit: Callable[[dict | bytes], Awaitable[None]]) -> None:
        if not self.store.authorized(client):
            raise GatewayError("invalid_api_key", "Gateway token is missing, invalid or revoked.", 401)
        policy = self.store.policy()
        if len(self.active) >= policy.max_concurrent:
            raise GatewayError("gateway_busy", "The gateway reached its concurrency limit.", 429)
        if policy.profile == "vision":
            raise GatewayError("unsupported_vision", "Vision has no verified gateway adapter.", 400)
        # Bytes plus per-message framing is a conservative admission estimate, never reported as actual usage.
        context = len(chat.model_dump_json(exclude_none=True).encode("utf-8")) + 64 * len(chat.messages) + chat.output_limit
        if context > policy.max_context_tokens:
            raise GatewayError("context_limit", "The request exceeds the configured context allowance.", 400)
        task = asyncio.current_task()
        assert task is not None
        self.tasks[task] = client
        self.active[identity] = None
        begun = False

        async def deliver(value: dict | bytes) -> None:
            nonlocal begun
            begun = True
            await emit(value)

        try:
            async with asyncio.timeout(40):
                await self.route(identity, client, chat, policy, context, deliver, lambda: begun)
        except TimeoutError:
            raise GatewayError("gateway_timeout", "The completion reached the gateway deadline.", 504) from None
        finally:
            self.tasks.pop(task, None)
            self.active.pop(identity, None)

    async def route(self, identity: str, client: str, chat: Chat, policy: Policy, context: int,
                    emit: Callable, begun: Callable[[], bool]) -> None:
        previous: str | None = None
        previous_provider: str | None = None
        failure = GatewayError("no_route", "No authorized provider can satisfy this request.")
        sent_to_remote = False
        attempts = 0
        targets = [target for index, target in enumerate(policy.targets)
                   if (policy.profile != "local-only" or target.provider == "ollama")
                   and (policy.profile in ("automatic", "local-only") or policy.profile in target.profiles)
                   and (policy.profile == "local-only" or index == 0 or target.provider != "ollama" or policy.local_fallback)]
        for target in targets:
            if attempts >= 3 or (previous and not policy.failover):
                break
            local = target.provider == "ollama"
            has_history = any(message.role in ("assistant", "tool") for message in chat.messages)
            if not local and (sent_to_remote or has_history) and not policy.cross_provider_context:
                failure = GatewayError("cross_provider_context", "External conversation context requires explicit owner consent.", 403)
                if previous_provider:
                    self.switch(identity, client, previous_provider, target.provider, failure.code, "blocked",
                                "context_consent_required", "unverified", False)
                continue
            attempts += 1
            state = self.health[target.provider]
            mark = self.monotonic()
            self.active[identity] = target.provider
            secret = None
            revision: int | None = None
            scopes: tuple[str, ...] = ()
            selected: Model | None = None
            normalizer: Normalizer | None = None
            dispatching = False
            dispatched = False
            compatible = False
            safe_retry = True
            recovering = False
            status = "cancelled"
            try:
                if not self.store.authorized(client):
                    raise GatewayError("invalid_api_key", "The gateway token was revoked.", 401)
                if self.store.policy() != policy:
                    raise GatewayError("policy_changed", "Gateway policy changed. Submit again.", 409)
                if mark < state.until or state.recovering:
                    raise GatewayError("provider_cooldown", "Provider cooldown or recovery check is active.", 429,
                                       retry=max(1, ceil(state.until - mark)))
                recovering = bool(state.failures)
                if recovering:
                    state.recovering = True
                cents = self.authorize_cost(target, policy, context)
                if not local and target.credential_id:
                    _, secret, scopes, revision = self.vault.gateway_acquire(target.credential_id, target.provider,
                                                                       target.account, target.project)
                    # Reserve the trusted bound before any provider request, including catalog discovery.
                    self.store.reserve(target, self.clock(), context, cents)
                adapter = self.adapter_factory(target.provider)
                cached = self.catalog.get(target.provider)
                if (cached and cached[0] == target and cached[2] > mark and not recovering
                        and cached[1].context >= context and (cached[1].tools or not chat.needs_tools)):
                    selected = cached[1]
                else:
                    selected = await adapter.discover(target.model, secret, needs_tools=chat.needs_tools,
                                                      minimum_context=context)
                    self.catalog[target.provider] = (target, selected, self.monotonic() + 60)
                if context > selected.context or (chat.stream and not selected.stream) or (
                        chat.needs_tools and not selected.tools):
                    raise GatewayError("unsupported_capability", "The discovered model cannot satisfy the request.", 400)
                if self.store.policy() != policy or not self.store.authorized(client):
                    raise GatewayError("policy_changed", "Gateway policy or client authorization changed. Submit again.", 409)
                if self.monotonic() < state.until:
                    raise GatewayError("provider_cooldown", "Provider cooldown started during discovery.", 429)
                if not local and target.credential_id:
                    _, secret, scopes, revision = self.vault.gateway_acquire(target.credential_id, target.provider,
                                                                       target.account, target.project)
                if local:
                    self.store.reserve(target, self.clock(), context, cents)
                compatible = True
                normalizer = Normalizer(identity, int(self.clock().timestamp()),
                                        {tool.function.name for tool in chat.tools or []}, secret)
                dispatching = True
                async with adapter.completion(selected, chat, secret) as reply:
                    dispatched = True
                    sent_to_remote |= not local
                    await adapter.rejected(reply)
                    if chat.stream:
                        if "text/event-stream" not in reply.headers.get("content-type", "").lower():
                            raise invalid_response()
                        complete = False
                        async for frame in sse_events(reply):
                            if frame == b"[DONE]":
                                complete = normalizer.finished
                                break
                            event = normalizer.normalize(read_object(frame), True)
                            if event["choices"] or (chat.stream_options and chat.stream_options.include_usage):
                                await emit(encode_event(event))
                        if not complete:
                            raise invalid_response()
                        await emit(b"data: [DONE]\n\n")
                    else:
                        await emit(normalizer.normalize(read_object(await reply.read()), False))
                self.health[target.provider] = ProviderHealth(status="responded")
                status = "completed"
                return
            except Rejected as error:
                failure = error
                if scopes and (error.retry or error.quota):
                    self.vault.record_hold(scopes, quota=error.quota, seconds=error.retry)
                if error.credential_state and target.credential_id and revision is not None:
                    self.vault.gateway_auth_failed(target.credential_id, revision, error.credential_state)
                self.trip(state, error.code, error.retry)
                safe_retry = not (dispatching and chat.needs_tools)
                status = error.code
            except ConnectFailed:
                failure = GatewayError("provider_connection", "Provider connection failed before transmission.", 502)
                self.trip(state, failure.code)
                status = failure.code
            except (VaultError, SecureStorageError):
                failure = GatewayError("credential_unavailable", "The authorized vault entry is unavailable.", 403)
                status = failure.code
                state.status = status
            except GatewayError as error:
                failure = error
                safe_retry = not dispatching
                status = error.code
                if dispatching:
                    self.trip(state, status, error.retry)
                elif status != "provider_cooldown":
                    state.status = status
            except TRANSIENT:
                failure = GatewayError("upstream_interrupted", "Provider communication was interrupted.", 502)
                safe_retry = not dispatching
                status = failure.code
                self.trip(state, status)
            finally:
                if recovering:
                    state.recovering = False
                sent_or_uncertain = dispatched or (dispatching and status != "provider_connection")
                self.log(identity, client, target, selected, normalizer, mark, status, previous, sent_or_uncertain, secret)
                if previous_provider:
                    self.switch(identity, client, previous_provider, target.provider, previous,
                                "completed" if status == "completed" else "failed" if dispatching else "blocked",
                                "fallback_allowed" if dispatching else "candidate_blocked",
                                "compatible" if compatible else "incompatible" if status in {
                                    "unsupported_capability", "model_unavailable", "model_unverified"} else "unverified",
                                sent_or_uncertain)
            if begun() or not safe_retry or failure.code in ("invalid_api_key", "policy_changed"):
                if any(item.provider != target.provider for item in targets[attempts:]):
                    self.switch(identity, client, target.provider, None, failure.code, "blocked",
                                "retry_unsafe", "unverified", False)
                raise failure
            previous = failure.code
            previous_provider = target.provider
            if not policy.failover and len(targets) > attempts:
                self.switch(identity, client, target.provider, targets[attempts].provider, previous, "blocked",
                            "fallback_disabled", "unverified", False)
            if policy.failover and attempts < 3 and len(targets) > attempts:
                await asyncio.sleep(min(0.5, 0.08 * 2 ** (attempts - 1)) + random.uniform(0, 0.04))
        raise failure

    def trip(self, state: ProviderHealth, code: str, retry: int = 0) -> None:
        state.failures = min(6, state.failures + 1)
        state.until = self.monotonic() + max(retry, (2 ** state.failures) + random.uniform(0, 1))
        state.status = code

    def switch(self, identity: str, client: str, source: str, destination: str | None, reason: str | None,
               status: str, policy: str, compatibility: str, dispatched: bool) -> None:
        publish(self.store.repository, self.clock(), "gateway", "provider_switch", client_id=client, request_id=identity,
                from_provider=source, provider=destination, reason=reason, status=status, policy=policy,
                compatibility=compatibility, dispatched=dispatched)

    def log(self, identity: str, client: str, target: Target, model: Model | None,
            response: Normalizer | None, start: float, status: str, previous: str | None, dispatched: bool,
            secret: str | None) -> None:
        try:
            self.store.event(identity, self.clock(), client, target.provider, model.id if model else None,
                             str(target.credential_id) if target.credential_id else None,
                             response.metering if response else None,
                             max(0, round((self.monotonic() - start) * 1000)), status, previous, dispatched, secret)
        except Exception:
            logging.getLogger(__name__).warning("Gateway request metadata could not be recorded.")
