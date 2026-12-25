"""Async fixed-endpoint HTTP/1.1 transport with cancellable request bodies."""
import asyncio
import ipaddress
import json
import socket
import ssl
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import h11

from backend.gateway_models import MAX_LINE, MAX_RESPONSE, GatewayError


class ConnectFailed(OSError):
    """No HTTP request was sent."""


@dataclass(slots=True)
class Upstream:
    status: int
    headers: dict[str, str]
    chunks: AsyncIterator[bytes]

    async def read(self) -> bytes:
        return b"".join([chunk async for chunk in self.chunks])


async def connect(host: str, port: int, local: bool):
    if local:
        if host != "127.0.0.1" or port != 11434:
            raise ValueError("Invalid local transport target.")
        return await asyncio.open_connection(host, port)
    loop = asyncio.get_running_loop()
    context = ssl.create_default_context()
    addresses = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    approved = []
    for family, kind, protocol, _, address in addresses:
        ip = ipaddress.ip_address(address[0])
        if ip.is_global and not ip.is_multicast and not ip.is_reserved:
            approved.append((family, kind, protocol, address))
    for family, kind, protocol, address in approved[:4]:
        sock = socket.socket(family, kind, protocol)
        sock.setblocking(False)
        try:
            async with asyncio.timeout(2):
                await loop.sock_connect(sock, address)
                return await asyncio.open_connection(sock=sock, ssl=context, server_hostname=host,
                                                     ssl_handshake_timeout=2, ssl_shutdown_timeout=1)
        except (OSError, TimeoutError):
            sock.close()
        except BaseException:
            sock.close()
            raise
    raise OSError("No approved provider connection.")


@asynccontextmanager
async def request(host: str, port: int, local: bool, path: str, method: str,
                  payload: dict | None = None, secret: str | None = None, *, streaming: bool = False):
    try:
        async with asyncio.timeout(5):
            reader, writer = await connect(host, port, local)
    except OSError as error:
        raise ConnectFailed from error
    wire = h11.Connection(h11.CLIENT, max_incomplete_event_size=MAX_LINE)
    headers = [(b"host", host.encode("ascii")), (b"connection", b"close"),
               (b"accept", b"text/event-stream" if streaming else b"application/json"), (b"accept-encoding", b"identity")]
    body = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("ascii") if payload is not None else b""
    if payload is not None:
        headers += [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode("ascii"))]
    if secret is not None:
        headers.append((b"authorization", b"Bearer " + secret.encode("ascii")))

    async def next_event():
        while True:
            event = wire.next_event()
            if event is not h11.NEED_DATA:
                return event
            async with asyncio.timeout(12):
                data = await reader.read(16_384)
            wire.receive_data(data)

    async def chunks() -> AsyncIterator[bytes]:
        size = 0
        while True:
            event = await next_event()
            if isinstance(event, h11.EndOfMessage):
                return
            if not isinstance(event, h11.Data):
                raise OSError("Incomplete provider response.")
            size += len(event.data)
            if size > MAX_RESPONSE:
                raise GatewayError("upstream_size", "Provider response exceeded the size limit.", 502)
            yield bytes(event.data)

    try:
        writer.write(wire.send(h11.Request(method=method, target=path, headers=headers)))
        if body:
            writer.write(wire.send(h11.Data(data=body)))
        writer.write(wire.send(h11.EndOfMessage()))
        async with asyncio.timeout(5):
            await writer.drain()
        response = await next_event()
        if not isinstance(response, h11.Response):
            raise OSError("Invalid provider response.")
        reply_headers = {key.decode("ascii"): value.decode("latin-1") for key, value in response.headers}
        if reply_headers.get("content-encoding", "identity") != "identity":
            raise OSError("Unsupported response encoding.")
        yield Upstream(response.status_code, reply_headers, chunks())
    finally:
        writer.close()


async def sse_events(upstream: Upstream) -> AsyncIterator[bytes]:
    buffer = bytearray()
    fields: list[bytes] = []
    size = 0
    async for chunk in upstream.chunks:
        buffer.extend(chunk)
        while (cut := buffer.find(b"\n")) >= 0:
            if cut > MAX_LINE:
                raise GatewayError("upstream_size", "Provider event exceeded the size limit.", 502)
            line = bytes(buffer[:cut]).rstrip(b"\r")
            del buffer[:cut + 1]
            if not line:
                if fields:
                    yield b"\n".join(fields)
                fields.clear()
                size = 0
            elif line.startswith(b"data:"):
                segment = line[5:].removeprefix(b" ")
                size += len(segment) + 1
                if size > MAX_LINE:
                    raise GatewayError("upstream_size", "Provider event exceeded the size limit.", 502)
                fields.append(segment)
        if len(buffer) > MAX_LINE:
            raise GatewayError("upstream_size", "Provider event exceeded the size limit.", 502)
