"""Owner-only loopback endpoints. Images have no route to a model provider."""
from collections.abc import Callable

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from backend.gateway_models import GatewayError
from backend.live_models import SessionInput
from backend.memory_api import authorize
from backend.vision import Frame, Permission, Selected, UiConsent, UiSelection


def vision_routes(validate: Callable[[Request], None]) -> APIRouter:
    router = APIRouter(prefix="/api/v1/live/vision", tags=["vision"])

    def service(entry: SessionInput, request: Request):
        if not authorize(request):
            raise GatewayError("vision_locked", "Unlock with the local owner key.", 403)
        validate(request)
        live = request.app.state.live
        session = live.require(entry.session_id)
        if not live.valid(session):
            raise GatewayError("vision_expired", "The Live permission expired.", 403)
        if session.paused and not request.url.path.endswith(("/stop", "/pause")):
            raise GatewayError("vision_paused", "Resume Live before sharing a screen source.", 409)
        return live.vision

    def response(vision, entry: SessionInput):
        return JSONResponse(vision.status(entry.session_id), headers={"Cache-Control": "no-store"})

    @router.post("/authorize")
    async def grant(entry: Permission, request: Request):
        async with request.app.state.live.lock:
            vision = service(entry, request)
            await request.app.state.live.automation.cancel(entry.session_id)
            await request.app.state.live.computer.stop(entry.session_id, "pause")
            await vision.authorize(entry)
            return response(vision, entry)

    @router.post("/select")
    async def selected(entry: Selected, request: Request):
        async with request.app.state.live.lock:
            vision = service(entry, request)
            await vision.select(entry)
            return response(vision, entry)

    @router.post("/frame")
    async def frame(entry: Frame, request: Request):
        vision = service(entry, request)
        await vision.frame(entry)
        return response(vision, entry)

    @router.post("/stop")
    async def stop(entry: SessionInput, request: Request):
        vision = service(entry, request)
        await request.app.state.live.automation.cancel(entry.session_id)
        await request.app.state.live.computer.stop(entry.session_id, "pause")
        await vision.stop(entry.session_id)
        return response(vision, entry)

    @router.post("/pause")
    async def pause(entry: SessionInput, request: Request):
        vision = service(entry, request)
        await request.app.state.live.automation.cancel(entry.session_id)
        await request.app.state.live.computer.stop(entry.session_id, "pause")
        await vision.stop(entry.session_id, "screen_paused")
        return response(vision, entry)

    @router.post("/windows")
    async def windows(entry: UiConsent, request: Request):
        vision = service(entry, request)
        return JSONResponse(await vision.ui_candidates(entry), headers={"Cache-Control": "no-store"})

    @router.post("/inspect")
    async def inspect(entry: UiSelection, request: Request):
        vision = service(entry, request)
        return JSONResponse(await vision.ui_inspect(entry), headers={"Cache-Control": "no-store"})

    return router
