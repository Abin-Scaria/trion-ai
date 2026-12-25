"""Fixed catalog-list probes. Custom endpoints are metadata only."""
import http.client
import ipaddress
import json
import re
import socket
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from math import ceil
from threading import Timer
from typing import Literal
from urllib.parse import urlsplit

ProviderId = Literal["nvidia", "gemini", "openai", "anthropic", "groq", "deepseek", "openrouter", "ollama", "custom"]
Health = Literal["not_validated", "available", "disabled", "invalid", "expired", "rate_limited",
                 "quota_unavailable", "network_unavailable", "unknown"]
TIMEOUT = 5.0


@dataclass(frozen=True, slots=True)
class Provider:
    id: ProviderId
    name: str
    authentication: str
    endpoint: str | None = None
    response_field: str | None = None
    validation: Literal["remote", "local", "unsupported"] = "unsupported"


PROVIDERS: dict[ProviderId, Provider] = {item.id: item for item in (
    Provider("nvidia", "NVIDIA NIM / Nemotron", "bearer",
             "https://integrate.api.nvidia.com/v1/models", "data", "remote"),
    Provider("gemini", "Google Gemini", "google_api_key",
             "https://generativelanguage.googleapis.com/v1beta/models", "models", "remote"),
    Provider("openai", "OpenAI", "bearer", "https://api.openai.com/v1/models", "data", "remote"),
    Provider("anthropic", "Anthropic", "anthropic_api_key"),
    Provider("groq", "Groq", "bearer"),
    Provider("deepseek", "DeepSeek", "bearer"),
    Provider("openrouter", "OpenRouter", "bearer"),
    Provider("ollama", "Ollama", "none", "http://127.0.0.1:11434/api/tags", "models", "local"),
    Provider("custom", "Custom compatible", "unverified"),
)}


def custom_endpoint(value: str) -> str:
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]{3,200}(?::443)?(?:/v1)?/?", value):
        raise ValueError("Use a public HTTPS DNS endpoint with an optional /v1 path.")
    parsed = urlsplit(value)
    host = parsed.hostname or ""
    labels = host.split(".")
    local_domains = {"local", "localhost", "internal", "lan", "test", "invalid", "onion", "home"}
    if (len(labels) < 2 or not labels[-1].isalpha() or len(labels[-1]) < 2 or labels[-1] in local_domains
            or any(not label or len(label) > 63 or label.startswith("-") or label.endswith("-") for label in labels)):
        raise ValueError("Use a public HTTPS DNS endpoint.")
    return f"https://{host}{parsed.path.rstrip('/')}"


@dataclass(frozen=True, slots=True)
class Probe:
    state: Health
    reason: str
    retry_seconds: int = 0


def public_connection(address: tuple[str, int], timeout: float, source_address=None) -> socket.socket:
    # Resolve once and pin the actual socket to a public address. HTTPS still verifies hostname/SNI.
    host, port = address
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for family, kind, protocol, _, target in addresses:
        ip = ipaddress.ip_address(target[0])
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            continue
        connection = socket.socket(family, kind, protocol)
        try:
            connection.settimeout(timeout)
            connection.connect(target)
            return connection
        except OSError:
            connection.close()
    raise OSError("No approved public address")


def catalog_request(provider: Provider, secret: str | None) -> tuple[int, str, bytes]:
    endpoint = urlsplit(provider.endpoint or "")
    headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
    if provider.validation == "remote":
        connection = http.client.HTTPSConnection(endpoint.hostname, timeout=TIMEOUT)
        connection._create_connection = public_connection
        if provider.authentication == "google_api_key":
            headers["x-goog-api-key"] = secret or ""
        else:
            headers["Authorization"] = "Bearer " + (secret or "")
    elif provider.id == "ollama":
        connection = http.client.HTTPConnection("127.0.0.1", 11434, timeout=TIMEOUT)
    else:
        raise ValueError("Provider has no catalog probe")
    def stop_reading() -> None:
        if reader_socket is not None:
            try:
                reader_socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    deadline = Timer(TIMEOUT, stop_reading)
    deadline.daemon = True
    try:
        connection.connect()
        reader_socket = connection.sock
        deadline.start()
        connection.request("GET", endpoint.path, headers=headers)
        response = connection.getresponse()
        # Redirects are returned for classification and are never followed.
        return response.status, response.getheader("Retry-After", ""), response.read(65_537)
    finally:
        deadline.cancel()
        connection.close()


def retry_delay(value: str, now: datetime) -> int:
    value = value.strip()
    if value.isascii() and value.isdecimal() and len(value) <= 10:
        return max(30, int(value))
    try:
        deadline = parsedate_to_datetime(value)
        if deadline.tzinfo is not None:
            return max(30, ceil((deadline - now).total_seconds()))
    except (TypeError, ValueError, OverflowError):
        pass
    return 60


def classify(provider: Provider, status: int, retry: str, raw: bytes, *, now: datetime | None = None) -> Probe:
    try:
        body = json.loads(raw) if len(raw) <= 65_536 else None
    except (ValueError, UnicodeError):
        body = None
    if status == 200 and isinstance(body, dict) and isinstance(body.get(provider.response_field), list):
        return Probe("available", "catalog_verified")
    error = body.get("error") if isinstance(body, dict) else None
    codes: set[str] = set()
    if isinstance(error, dict):
        for item in (error, *(error.get("details") if isinstance(error.get("details"), list) else [])[:16]):
            if isinstance(item, dict):
                codes.update(value for key in ("code", "type", "reason") if isinstance(value := item.get(key), str))
    if status in (400, 401, 403) and codes.intersection({"API_KEY_EXPIRED", "api_key_expired", "expired_api_key"}):
        return Probe("expired", "provider_confirmed_expiry")
    if status == 401 or (status in (400, 403) and codes.intersection({"API_KEY_INVALID", "invalid_api_key"})):
        return Probe("invalid", "authentication_failed")
    if status in (402, 403, 429) and (status == 402 or codes.intersection(
            {"insufficient_quota", "billing_hard_limit_reached", "QUOTA_EXHAUSTED", "BILLING_DISABLED"})):
        return Probe("quota_unavailable", "quota_or_billing")
    if status == 429:
        return Probe("rate_limited", "provider_rate_limit", retry_delay(retry, now or datetime.now(UTC)))
    if status == 403:
        return Probe("unknown", "permission_denied")
    if status >= 500:
        return Probe("unknown", "provider_server_error")
    return Probe("unknown", "unexpected_provider_response")
