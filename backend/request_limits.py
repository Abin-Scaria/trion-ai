"""Bound local mutation bodies before FastAPI parses them."""
import asyncio

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from backend.vision import VISION_BODY_BYTES

MAX_BODY_BYTES = 16_384


class RequestBodyLimit:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (scope["type"] != "http" or not scope["path"].startswith("/api/v1/")
                or scope["method"] not in {"POST", "PUT", "PATCH", "DELETE"}):
            await self.app(scope, receive, send)
            return

        async def reject(status: int, code: str, message: str) -> None:
            await JSONResponse({"detail": {"code": code, "message": message}}, status_code=status)(
                scope, receive, send,
            )

        limit = VISION_BODY_BYTES if scope["path"] == "/api/v1/live/vision/frame" else MAX_BODY_BYTES
        length = dict(scope["headers"]).get(b"content-length")
        if length is not None and (not length.isdigit() or len(length) > 6 or int(length) > limit):
            await reject(413, "request_too_large", "The request body exceeds the local size limit.")
            return
        body: bytearray | None = bytearray()
        try:
            async with asyncio.timeout(5):
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    chunk = message.get("body", b"")
                    if len(body) + len(chunk) > limit:
                        await reject(413, "request_too_large", "The request body exceeds the local size limit.")
                        return
                    body.extend(chunk)
                    if not message.get("more_body"):
                        break
        except TimeoutError:
            await reject(408, "request_timeout", "The local request body did not finish in time.")
            return

        async def replay() -> Message:
            nonlocal body
            if body is None:
                return await receive()
            message = {"type": "http.request", "body": bytes(body), "more_body": False}
            body = None
            return message

        await self.app(scope, replay, send)
