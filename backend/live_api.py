"""Loopback owner-only Live controls."""
from collections.abc import Callable
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from backend.gateway_models import GatewayError
from backend.applications import Control as AppControl, Proposal as AppProposal
from backend.live_models import Companion, Confirm, Control, Preferences, SessionInput, Start, Text
from backend.live_service import Live
from backend.memory_api import authorize


def live_routes(validate: Callable[[Request], None]) -> APIRouter:
    router = APIRouter(prefix="/api/v1/live", tags=["live"])

    def owner(request: Request, write: bool = False) -> Live:
        if not authorize(request):
            raise GatewayError("live_locked", "Unlock with the local owner key.", 403)
        if write:
            validate(request)
        return request.app.state.live

    def response(service: Live, session: UUID) -> JSONResponse:
        return JSONResponse(service.status(session), headers={"Cache-Control": "no-store"})

    @router.get("/status")
    async def status(session_id: UUID, request: Request):
        return response(owner(request), session_id)

    @router.post("/start")
    async def start(entry: Start, request: Request):
        service = owner(request, True)
        await service.start(entry)
        return response(service, entry.session_id)

    @router.post("/heartbeat")
    async def heartbeat(entry: SessionInput, request: Request):
        service = owner(request, True)
        await service.heartbeat(entry.session_id)
        return response(service, entry.session_id)

    @router.post("/control")
    async def control(entry: Control, request: Request):
        service = owner(request, True)
        await service.control(entry)
        return response(service, entry.session_id)

    @router.post("/text")
    async def text(entry: Text, request: Request):
        service = owner(request, True)
        await service.text(entry)
        return response(service, entry.session_id)

    @router.put("/preferences")
    async def preferences(entry: Preferences, request: Request):
        service = owner(request, True)
        await service.configure(entry)
        return response(service, entry.session_id)

    @router.post("/companion")
    async def companion(entry: Companion, request: Request):
        service = owner(request, True)
        session = service.require(entry.session_id)
        if service.valid(session) and session.companion != entry.visible:
            session.companion = entry.visible
            service.event("companion_opened" if entry.visible else "companion_closed", session)
        return response(service, entry.session_id)

    @router.post("/applications/plan")
    async def application_plan(entry: AppProposal, request: Request):
        service = owner(request, True)
        async with service.lock:
            session = service.require(entry.session_id)
            if session.companion or session.config.actions_consent or service.computer.current or service.computer.opening:
                raise GatewayError("application_scope", "Review the task in the dashboard with other controls off.", 403)
            return JSONResponse(service.applications.create(entry).public(), headers={"Cache-Control": "no-store"})

    @router.post("/applications/control")
    async def application_control(entry: AppControl, request: Request):
        service = owner(request, True)
        async with service.lock:
            session = service.require(entry.session_id)
            if entry.operation in ("approve", "resume") and (session.companion or service.computer.current
                    or service.computer.opening or session.config.actions_consent):
                raise GatewayError("application_scope", "Confirm the exact task in the visible dashboard.", 403)
            await service.applications.control(entry)
            return response(service, entry.session_id)

    @router.post("/confirmation")
    async def confirmation(entry: Confirm, request: Request):
        service = owner(request, True)
        await service.confirm(entry)
        return response(service, entry.session_id)

    return router
