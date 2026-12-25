"""Owner-only credential operations. No route returns credential bytes."""
import asyncio
import http.client
from collections.abc import Callable
from dataclasses import asdict
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from backend.memory_api import authorize
from backend.vault import AddCredential, Metadata, ReplaceCredential, Vault, VaultError
from backend.vault_providers import PROVIDERS, Probe, catalog_request, classify
from backend.vault_secure import SecureStorageError


class Confirm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: Annotated[bool, Field(strict=True)]


def owner(request: Request, response: Response) -> Vault:
    if not authorize(request):
        raise HTTPException(403, detail={"code": "vault_locked", "message": "Unlock with the local owner key."},
                            headers={"Cache-Control": "no-store"})
    response.headers["Cache-Control"] = "no-store"
    return request.app.state.vault


OwnerVault = Annotated[Vault, Depends(owner)]


def vault_routes(local_write: Callable[[Request], None]) -> APIRouter:
    router = APIRouter(prefix="/api/v1/vault", tags=["api-vault"])
    pending: set[UUID] = set()

    @router.get("/providers")
    def providers(_: OwnerVault) -> list[dict]:
        return [asdict(provider) for provider in PROVIDERS.values()]

    @router.get("/credentials")
    def listing(vault: OwnerVault) -> list[dict]:
        return vault.list()

    @router.get("/activity")
    def activity(vault: OwnerVault) -> list[dict]:
        return vault.activity()

    @router.get("/settings")
    def settings(vault: OwnerVault) -> dict:
        with vault.repository.connect() as db:
            pending_deletion = db.execute("SELECT count(*) FROM vault_cleanup").fetchone()[0]
        return {"storage": "windows_current_user_dpapi", "network_validation": "manual_only",
                "pending_deletion": pending_deletion}

    @router.post("/credentials", status_code=201)
    def add(data: AddCredential, request: Request, vault: OwnerVault) -> dict:
        local_write(request)
        if data.secret and data.secret.get_secret_value() == request.app.state.memory_key:
            raise VaultError(422, "owner_key_is_not_a_provider_key", "Use a provider credential.")
        return vault.add(data, request.app.state.memory_key)

    @router.patch("/credentials/{identity}")
    def edit(identity: UUID, data: Metadata, request: Request, vault: OwnerVault) -> dict:
        local_write(request)
        return vault.edit(identity, data, request.app.state.memory_key)

    @router.put("/credentials/{identity}/secret")
    def replace(identity: UUID, data: ReplaceCredential, request: Request, vault: OwnerVault) -> dict:
        local_write(request)
        if data.secret.get_secret_value() == request.app.state.memory_key:
            raise VaultError(422, "owner_key_is_not_a_provider_key", "Use a provider credential.")
        return vault.replace(identity, data)

    @router.delete("/credentials/{identity}")
    def delete(identity: UUID, data: Confirm, request: Request, vault: OwnerVault) -> dict:
        local_write(request)
        if not data.confirmed:
            raise VaultError(422, "confirmation_required", "Confirm deletion of this credential.")
        vault.delete(identity)
        return {"deleted": True}

    @router.post("/credentials/{identity}/validate")
    async def validate(identity: UUID, data: Confirm, request: Request, vault: OwnerVault) -> dict:
        local_write(request)
        if len(pending) >= 2 or identity in pending:
            raise VaultError(429, "validation_busy", "Wait for active validation requests to finish.")
        pending.add(identity)

        def probe_and_record() -> dict:
            provider_id, secret, revision = vault.prepare_probe(identity, data.confirmed)
            provider = PROVIDERS[provider_id]
            try:
                probe = classify(provider, *catalog_request(provider, secret))
            except (OSError, TimeoutError):
                probe = Probe("network_unavailable", "provider_network_failed")
            except (ValueError, UnicodeError, http.client.HTTPException):
                probe = Probe("unknown", "unexpected_provider_response")
            return vault.record_probe(identity, revision, probe)

        def release(task: asyncio.Task) -> None:
            pending.discard(identity)
            if not task.cancelled():
                task.exception()

        task = asyncio.create_task(asyncio.to_thread(probe_and_record))
        task.add_done_callback(release)
        try:
            return await asyncio.wait_for(asyncio.shield(task), timeout=8)
        except TimeoutError:
            raise VaultError(504, "validation_timeout", "The validation response took too long.") from None

    return router


async def vault_error(request: Request, exception: VaultError) -> JSONResponse:
    return JSONResponse(status_code=exception.status, headers={"Cache-Control": "no-store"},
                        content={"detail": {"code": exception.code, "message": exception.message}})


async def secure_storage_error(request: Request, exception: SecureStorageError) -> JSONResponse:
    return JSONResponse(status_code=503, headers={"Cache-Control": "no-store"},
                        content={"detail": {"code": "secure_storage_unavailable",
                                            "message": "Windows secure credential storage is unavailable."}})
