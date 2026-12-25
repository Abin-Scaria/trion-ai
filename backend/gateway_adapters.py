"""Fixed OpenAI-compatible adapter endpoints and capability discovery."""
import json
import re
from dataclasses import dataclass
from typing import Callable, Literal

from backend.gateway_models import Chat, GatewayError
from backend.gateway_transport import Upstream, request
from backend.vault_providers import PROVIDERS, classify


@dataclass(frozen=True, slots=True)
class Model:
    id: str
    context: int
    tools: bool
    stream: bool = True


@dataclass(frozen=True, slots=True)
class Route:
    host: str
    prefix: str
    local: bool = False


ENDPOINTS = {
    "nvidia": Route("integrate.api.nvidia.com", "/v1"),
    "gemini": Route("generativelanguage.googleapis.com", "/v1beta/openai"),
    "openai": Route("api.openai.com", "/v1"),
    "ollama": Route("127.0.0.1", "/v1", True),
}


class Rejected(GatewayError):
    """An explicit HTTP rejection. The gateway can optionally try another provider."""

    def __init__(self, code: str, message: str, status: int, *, retry: int = 0, quota: bool = False,
                 credential_state: Literal["invalid", "expired"] | None = None):
        super().__init__(code, message, status, retry=retry)
        self.quota = quota
        self.credential_state = credential_state


class Adapter:
    def __init__(self, provider: str, transport: Callable = request) -> None:
        self.provider, self.route, self.transport = provider, ENDPOINTS[provider], transport

    def request(self, path: str, method: str, payload: dict | None = None, secret: str | None = None,
                *, streaming: bool = False):
        route = self.route
        return self.transport(route.host, 11434 if route.local else 443, route.local, path, method, payload,
                              secret, streaming=streaming)

    async def rejected(self, reply: Upstream) -> None:
        if reply.status == 200:
            return
        if reply.status in (400, 401, 402, 403, 429):
            try:
                raw = await reply.read()
            except (OSError, GatewayError):
                raw = b""
            result = classify(PROVIDERS[self.provider], reply.status, reply.headers.get("retry-after", ""), raw)
            if result.state == "quota_unavailable":
                raise Rejected("provider_quota", "Provider reported a billing or quota restriction.", 429, quota=True)
            if result.state == "rate_limited":
                raise Rejected("provider_rate_limit", "Provider requested a cooldown.", 429, retry=result.retry_seconds)
            if result.state in ("invalid", "expired"):
                raise Rejected("provider_authentication", "Provider rejected the credential.", 502,
                               credential_state=result.state)
            if reply.status == 403:
                raise Rejected("provider_permission", "Provider denied permission for the request.", 502)
            raise GatewayError("provider_rejected", "Provider rejected the requested configuration.", 502)
        raise GatewayError("provider_response", "Provider returned an unavailable or unexpected response.", 502)

    async def json(self, path: str, method: str, payload: dict | None, secret: str | None) -> dict:
        async with self.request(path, method, payload, secret) as reply:
            await self.rejected(reply)
            return read_object(await reply.read())

    async def discover(self, configured: str | None, secret: str | None, *, needs_tools: bool = False,
                       minimum_context: int = 0) -> Model:
        if self.route.local:
            listing = await self.json("/api/tags", "GET", None, None)
            models = listing.get("models")
            if not isinstance(models, list):
                raise invalid_response()
            candidates = sorted((row["name"] for row in models[:100] if isinstance(row, dict)
                and isinstance(row.get("name"), str) and local_name(row["name"])
                and isinstance(row.get("digest"), str) and re.fullmatch(r"(?:sha256:)?[a-fA-F0-9]{64}", row["digest"])
                and not row.get("remote_host") and not row.get("remote_model")
                and (configured is None or row["name"] == configured)))[:3]
            for name in candidates:
                info = await self.json("/api/show", "POST", {"model": name}, None)
                if info.get("remote_host") or info.get("remote_model"):
                    continue
                model_info = info.get("model_info")
                capabilities = info.get("capabilities")
                architecture = model_info.get("general.architecture") if isinstance(model_info, dict) else None
                if (isinstance(architecture, str) and type(model_info.get("general.parameter_count")) is int
                        and model_info["general.parameter_count"] > 0 and isinstance(capabilities, list)
                        and "completion" in capabilities):
                    context = model_info.get(architecture + ".context_length")
                    capacity = min(context, 2048) if type(context) is int else 0
                    tools = "tools" in capabilities
                    if capacity >= max(512, minimum_context) and (tools or not needs_tools):
                        return Model(name, capacity, tools)
            raise GatewayError("model_unavailable", "No compatible locally installed Ollama model was found.")
        catalog = await self.json(self.route.prefix + "/models", "GET", None, secret)
        rows = catalog.get("data")
        if not isinstance(rows, list):
            raise invalid_response()
        for row in rows[:1000]:
            if isinstance(row, dict) and row.get("id") == configured and configured is not None:
                context = row.get("context_length", row.get("inputTokenLimit"))
                capabilities = row.get("capabilities")
                if type(context) is int and context >= 512:
                    return Model(configured, context, isinstance(capabilities, list) and "tools" in capabilities,
                                 isinstance(capabilities, list) and "streaming" in capabilities)
        raise GatewayError("model_unverified", "The provider catalog did not verify the configured model and its context.")

    def completion(self, model: Model, chat: Chat, secret: str | None):
        payload = chat.model_dump(exclude_none=True, exclude={"max_tokens", "max_completion_tokens", "n"})
        payload.update(model=model.id, max_tokens=chat.output_limit)
        # Map equivalent plain text input for providers that implement only its string form.
        for message in payload["messages"]:
            if isinstance(message.get("content"), list):
                message["content"] = "\n".join(part["text"] for part in message["content"])
            if message["role"] == "developer":
                message["role"] = "system"
        return self.request(self.route.prefix + "/chat/completions", "POST", payload, secret, streaming=chat.stream)


def local_name(name: str) -> bool:
    return (re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)?(?::[A-Za-z0-9_.-]+)?", name) is not None
            and "cloud" not in name.casefold())


def invalid_response() -> GatewayError:
    return GatewayError("invalid_upstream", "Provider returned an invalid completion response.", 502)


def read_object(raw: bytes) -> dict:
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        raise invalid_response() from None
    if not isinstance(value, dict) or "error" in value:
        raise invalid_response()
    return value
