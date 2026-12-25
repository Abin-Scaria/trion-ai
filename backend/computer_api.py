"""Owner-authenticated Workbench control for the local Live interface."""
from collections.abc import Callable

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from backend.computer_models import Control, Permission, Prepare, TargetedCommand
from backend.gateway_models import GatewayError
from backend.live_models import SessionInput
from backend.memory_api import authorize


def computer_routes(validate: Callable[[Request], None]) -> APIRouter:
    router = APIRouter(prefix="/api/v1/live/computer", tags=["computer-use"])

    def service(entry: SessionInput, request: Request):
        if not authorize(request):
            raise GatewayError("computer_locked", "Unlock with the local owner key.", 403)
        validate(request)
        return request.app.state.live.computer

    def response(computer, entry: SessionInput):
        return JSONResponse(computer.status(entry.session_id), headers={"Cache-Control": "no-store"})

    @router.post("/prepare")
    async def prepare(entry: Prepare, request: Request):
        computer = service(entry, request)
        task = request.app.state.live.applications.status(entry.session_id)
        if task and task["phase"] in ("awaiting_authorization", "executing", "paused"):
            raise GatewayError("computer_busy", "Finish the application task first.", 409)
        await computer.prepare(entry)
        return response(computer, entry)

    @router.post("/authorize")
    async def permit(entry: Permission, request: Request):
        computer = service(entry, request)
        await computer.authorize(entry)
        return response(computer, entry)

    @router.post("/command", status_code=202)
    async def command(entry: TargetedCommand, request: Request):
        computer = service(entry, request)
        await computer.command(entry, wait=False)
        return JSONResponse(computer.status(entry.session_id), status_code=202, headers={"Cache-Control": "no-store"})

    @router.post("/control")
    async def control(entry: Control, request: Request):
        computer = service(entry, request)
        await request.app.state.live.automation.cancel(entry.session_id)
        await computer.stop(entry.session_id, entry.operation)
        return response(computer, entry)

    return router
