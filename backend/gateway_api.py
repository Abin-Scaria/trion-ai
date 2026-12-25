"""Public client listener and separately authenticated owner control routes."""
import asyncio
import logging
import socket
import sqlite3
from contextlib import contextmanager
from typing import Callable
from uuid import UUID

import uvicorn
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError

from backend.gateway_adapters import Adapter
from backend.activity_events import publish
from backend.gateway_models import MAX_BODY, Chat, ClientLabel, GatewayError, Policy
from backend.gateway_response import encode_event
from backend.gateway_service import Gateway
from backend.memory_api import authorize

PORT = 8765
MAX_BODY_TIME = 5
HEADERS = {"Cache-Control": "no-store"}


def error_response(error: GatewayError) -> JSONResponse:
    headers = dict(HEADERS)
    if error.status == 401:
        headers["WWW-Authenticate"] = "Bearer"
    if error.retry:
        headers["Retry-After"] = str(error.retry)
    return JSONResponse(error.payload(), status_code=error.status, headers=headers)


async def api_error(request: Request, error: GatewayError) -> JSONResponse:
    return error_response(error)


class CompletionResponse(Response):
    def __init__(self, gateway: Gateway, client: str, chat: Chat):
        super().__init__()
        self.gateway, self.client, self.chat = gateway, client, chat

    async def __call__(self, scope, receive, send):
        started = False
        disconnected = False

        async def emit(value):
            nonlocal started
            if isinstance(value, dict):
                await JSONResponse(value, headers=HEADERS)(scope, receive, send)
                return
            if not started:
                started = True
                await send({"type": "http.response.start", "status": 200,
                            "headers": [(b"content-type", b"text/event-stream"), (b"cache-control", b"no-store")]})
            await send({"type": "http.response.body", "body": value, "more_body": True})

        async def execute():
            try:
                await self.gateway.complete(self.client, self.chat, emit)
            except GatewayError as error:
                if started:
                    interrupted = GatewayError("stream_interrupted", "The stream ended before completion.", 502)
                    await emit(encode_event(interrupted.payload()))
                else:
                    await error_response(error)(scope, receive, send)
            except asyncio.CancelledError:
                if disconnected:
                    raise
                cancelled = GatewayError("gateway_cancelled", "The gateway cancelled the request.", 503)
                if started:
                    await emit(encode_event(cancelled.payload()))
                else:
                    await error_response(cancelled)(scope, receive, send)
            except Exception:
                logging.getLogger(__name__).warning("Gateway completion failed.")
                error = GatewayError("internal_error", "The gateway could not finish the request.", 502)
                if started:
                    await emit(encode_event(error.payload()))
                else:
                    await error_response(error)(scope, receive, send)
            if started:
                await send({"type": "http.response.body", "body": b"", "more_body": False})

        async def disconnect():
            nonlocal disconnected
            while (await receive())["type"] != "http.disconnect":
                pass
            disconnected = True

        work = asyncio.create_task(execute())
        watch = asyncio.create_task(disconnect())
        try:
            await asyncio.wait((work, watch), return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in (work, watch):
                if not task.done():
                    task.cancel()
            await asyncio.gather(work, watch, return_exceptions=True)


def client_app(gateway: Gateway, port: int) -> FastAPI:
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)
    app.add_exception_handler(GatewayError, api_error)
    rejected: dict[str, float] = {}

    def record_rejection(kind: str) -> None:
        now = gateway.monotonic()
        if now - rejected.get(kind, float("-inf")) >= 2:
            rejected[kind] = now
            publish(gateway.store.repository, gateway.clock(), "security", kind, status="blocked")

    @app.exception_handler(sqlite3.Error)
    async def storage_error(request: Request, error: sqlite3.Error):
        return error_response(GatewayError("storage_unavailable", "Local gateway storage is unavailable."))

    def authenticate(request: Request) -> str:
        if (not request.client or request.client.host != "127.0.0.1"
                or request.headers.get("host") not in {f"127.0.0.1:{port}", f"localhost:{port}"}
                or "origin" in request.headers):
            record_rejection("unauthorized_access_rejected")
            raise GatewayError("invalid_origin", "Use the gateway from a loopback API client.", 403)
        auth = request.headers.get("authorization", "")
        identity = gateway.store.authenticate(auth[7:], gateway.clock(), models=request.url.path == "/v1/models") if auth.startswith("Bearer ") else None
        if not identity:
            record_rejection("authentication_rejected")
            raise GatewayError("invalid_api_key", "Gateway token is missing, invalid or revoked.", 401)
        return identity

    @app.get("/v1/models")
    async def models(request: Request):
        authenticate(request)
        return JSONResponse({"object": "list", "data": [
            {"id": "trion-auto", "object": "model", "created": 0, "owned_by": "trion"}]}, headers=HEADERS)

    @app.post("/v1/chat/completions")
    async def complete(request: Request):
        identity = authenticate(request)
        if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/json":
            raise GatewayError("invalid_content_type", "Send an application/json request.", 415)
        content = bytearray()
        try:
            async with asyncio.timeout(MAX_BODY_TIME):
                async for chunk in request.stream():
                    if len(content) + len(chunk) > MAX_BODY:
                        raise GatewayError("request_too_large", "The request exceeded the body size limit.", 413)
                    content.extend(chunk)
        except TimeoutError:
            raise GatewayError("client_timeout", "The request body did not finish in time.", 408) from None
        try:
            chat = Chat.model_validate_json(content)
        except (ValidationError, RecursionError, ValueError):
            raise GatewayError("invalid_request", "Check the model, text messages and function-tool fields.", 400) from None
        return CompletionResponse(gateway, identity, chat)

    return app


class EmbeddedServer(uvicorn.Server):
    @contextmanager
    def capture_signals(self):
        yield


class Runtime:
    """Only the backend lifespan owns the optional client listener."""

    def __init__(self, gateway: Gateway, port: int = PORT):
        self.gateway, self.port = gateway, port
        self.server: EmbeddedServer | None = None
        self.task: asyncio.Task | None = None
        self.lock = asyncio.Lock()

    @property
    def running(self) -> bool:
        return bool(self.server and self.server.started and self.task and not self.task.done())

    async def start(self) -> None:
        async with self.lock:
            if self.running:
                return
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                listener.bind(("127.0.0.1", self.port))
                listener.listen(16)
            except OSError:
                listener.close()
                raise GatewayError("gateway_port_busy", "The loopback gateway port is unavailable.", 409) from None
            config = uvicorn.Config(client_app(self.gateway, self.port), access_log=False, log_config=None, lifespan="off",
                                    timeout_graceful_shutdown=3, limit_concurrency=16, timeout_keep_alive=3,
                                    proxy_headers=False, server_header=False, http="h11")
            self.server = EmbeddedServer(config)

            async def serve():
                try:
                    await self.server.serve(sockets=[listener])
                except (OSError, SystemExit):
                    logging.getLogger(__name__).warning("Gateway listener stopped.")
                finally:
                    listener.close()

            self.task = asyncio.create_task(serve())
            try:
                async with asyncio.timeout(3):
                    while not self.running and not self.task.done():
                        await asyncio.sleep(0.02)
                    if not self.running:
                        raise GatewayError("gateway_start_failed", "The local gateway listener failed to start.")
            except BaseException:
                await self._stop()
                raise

    async def _stop(self) -> None:
        self.gateway.cancel()
        if self.server and self.task:
            self.server.should_exit = True
            try:
                async with asyncio.timeout(5):
                    await asyncio.shield(self.task)
            except TimeoutError:
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)
        self.server = self.task = None

    async def close(self) -> None:
        async with self.lock:
            await self._stop()

    async def probe_local(self) -> dict:
        if self.lock.locked():
            raise GatewayError("gateway_busy", "Wait for the active gateway control to finish.", 429)
        async with self.lock:
            gateway = self.gateway
            target = next((item for item in gateway.store.policy().targets if item.provider == "ollama"), None)
            if target is None:
                raise GatewayError("local_not_configured", "Add an Ollama route first.", 409)
            try:
                async with asyncio.timeout(4):
                    model = await Adapter("ollama").discover(target.model, None)
            except OSError:
                gateway.health["ollama"].status = "provider_connection"
                raise GatewayError("ollama_unavailable", "The local Ollama catalog could not be reached.", 502) from None
            except GatewayError as error:
                gateway.health["ollama"].status = error.code
                raise
            gateway.catalog["ollama"] = (target, model, gateway.monotonic() + 60)
            gateway.health["ollama"].status = "catalog_verified"
            return {"model": model.id, "max_context": model.context, "tools": model.tools}


def owner_routes(local_write: Callable[[Request], None]) -> APIRouter:
    router = APIRouter(prefix="/api/v1/gateway", tags=["gateway"])

    def owner(request: Request, *, write: bool = False) -> Runtime:
        if not authorize(request):
            raise GatewayError("gateway_locked", "Unlock with the local owner key.", 403)
        if write:
            local_write(request)
        return request.app.state.gateway

    @router.get("")
    async def state(request: Request):
        runtime = owner(request)
        service = runtime.gateway
        return JSONResponse({"running": runtime.running, "endpoint": f"http://127.0.0.1:{runtime.port}/v1",
                             "active": list(filter(None, service.active.values())), "policy": service.store.policy().model_dump(mode="json"),
                             "providers": service.provider_status(), "clients": service.store.clients(),
                             "events": service.store.recent()}, headers=HEADERS)

    @router.put("/policy")
    async def policy(options: Policy, request: Request):
        runtime = owner(request, write=True)
        runtime.gateway.store.update(options)
        runtime.gateway.catalog.clear()
        runtime.gateway.cancel()
        publish(runtime.gateway.store.repository, runtime.gateway.clock(), "gateway", "routing_policy_changed")
        return JSONResponse({"saved": True}, headers=HEADERS)

    @router.post("/clients", status_code=201)
    async def issue(data: ClientLabel, request: Request):
        runtime = owner(request, write=True)
        owner_key = request.app.state.memory_key
        if owner_key in data.label or "trion-gw-" in data.label:
            raise GatewayError("invalid_client_label", "Use a non-sensitive client label.", 400)
        result = runtime.gateway.store.issue(data.label, runtime.gateway.clock())
        return JSONResponse(result, status_code=201, headers=HEADERS)

    @router.delete("/clients/{identity}")
    async def revoke(identity: UUID, request: Request):
        runtime = owner(request, write=True)
        if not runtime.gateway.store.revoke(identity):
            raise GatewayError("client_not_found", "The gateway client does not exist.", 404)
        runtime.gateway.cancel(str(identity))
        return JSONResponse({"revoked": True}, headers=HEADERS)

    @router.post("/start")
    async def start(request: Request):
        runtime = owner(request, write=True)
        await runtime.start()
        return JSONResponse({"running": runtime.running}, headers=HEADERS)

    @router.post("/stop")
    async def stop(request: Request):
        runtime = owner(request, write=True)
        await runtime.close()
        return JSONResponse({"running": False}, headers=HEADERS)

    @router.post("/check-local")
    async def check_local(request: Request):
        return JSONResponse(await owner(request, write=True).probe_local(), headers=HEADERS)

    return router
