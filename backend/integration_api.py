"""Owner-only integration controls with explicit configuration approval."""
from collections.abc import Awaitable, Callable
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from backend.gateway_models import GatewayError
from backend.integration_service import Integrations
from backend.memory_api import authorize
from backend.vault_secure import SecureStorageError


class Preview(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    action: Literal["connect", "disconnect", "restore"]
    set_default: bool = False


class Approval(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    approved: bool


def no_cache(payload: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(payload, status_code=status, headers={"Cache-Control": "no-store"})


def integration_routes(local_write: Callable[[Request], None]) -> APIRouter:
    router = APIRouter(prefix="/api/v1/integrations", tags=["integrations"])

    def owner(request: Request, write: bool = False) -> Integrations:
        if not authorize(request):
            raise GatewayError("integrations_locked", "Unlock with the local owner key.", 403)
        if write:
            local_write(request)
        return request.app.state.integrations

    def read(operation: Callable[[], dict]) -> JSONResponse:
        try:
            return no_cache(operation())
        except (OSError, UnicodeError, SecureStorageError):
            raise GatewayError("integration_storage_unavailable", "Local integration files could not be accessed safely.", 409) from None

    async def mutate(operation: Awaitable[dict], status: int = 200) -> JSONResponse:
        try:
            return no_cache(await operation, status)
        except (OSError, ValueError, SecureStorageError):
            raise GatewayError("integration_storage_unavailable", "Local integration files could not be accessed safely.", 409) from None

    @router.get("")
    async def state(request: Request):
        integrations = owner(request)
        return read(integrations.status)

    @router.post("/refresh")
    async def refresh(request: Request):
        integrations = owner(request, True)
        integrations.scan(refresh=True)
        return read(integrations.status)

    @router.post("/{tool}/preview")
    async def preview(tool: str, data: Preview, request: Request):
        integrations = owner(request, True)
        return read(lambda: integrations.preview(tool, data.action, data.set_default))

    @router.post("/approve/{identity}")
    async def apply(identity: UUID, data: Approval, request: Request):
        return await mutate(owner(request, True).apply(identity, data.approved))

    @router.post("/{tool}/manual")
    async def manual(tool: str, data: Approval, request: Request):
        integrations = owner(request, True)
        if not data.approved:
            raise GatewayError("approval_required", "Confirm creation of a scoped gateway token.", 403)
        return await mutate(integrations.manual(tool), 201)

    @router.post("/{tool}/verify")
    async def verify(tool: str, request: Request):
        return await mutate(owner(request, True).verify(tool))

    return router
