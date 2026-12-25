from collections.abc import Callable

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from backend.automation import Control, Create
from backend.gateway_models import GatewayError
from backend.live_models import SessionInput
from backend.memory_api import authorize


def automation_routes(validate: Callable[[Request], None]) -> APIRouter:
    api = APIRouter(prefix="/api/v1/live/automation")

    def owner(request: Request, entry: SessionInput):
        if not authorize(request):
            raise GatewayError("automation_locked", "Unlock owner controls.", 403)
        validate(request)
        live = request.app.state.live
        if not live.computer_session(entry.session_id):
            raise GatewayError("automation_session", "Start or resume Live first.", 409)
        return live

    @api.post("/create")
    async def create(entry: Create, request: Request):
        task = owner(request, entry).automation.create(entry)
        return JSONResponse(task.public(), headers={"Cache-Control": "no-store"})

    @api.post("/control")
    async def control(entry: Control, request: Request):
        service = owner(request, entry).automation
        await service.control(entry)
        return JSONResponse(service.status(entry.session_id), headers={"Cache-Control": "no-store"})

    return api
