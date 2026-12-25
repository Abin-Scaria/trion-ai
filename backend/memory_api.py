"""Owner-authorized local API. This router is never available to model tool registries."""
from collections.abc import Callable
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from backend.memory_access import allowed
from backend.memory_models import (
    ChangeMemorySettings, ClearMemory, DeleteMemory, EditMemory, ExportMemory, MemoryCard, MemoryFilters, MemoryRecord,
    MemorySummary, SaveMemory, SaveOutcome, Scope,
)
from backend.system_memory import MemoryService


def authorize(request: Request) -> bool:
    origin = request.headers.get("origin")
    trusted = {f"http://{host}:{port}" for host in ("127.0.0.1", "localhost")
               for port in (5173, 4173, request.url.port or 80)}
    return (origin is None or origin in trusted) and allowed(
        request.app.state.memory_key, request.headers.get("x-trion-memory-key"),
    )


def protect_owner_key(request: Request, *texts: str) -> None:
    if any(request.app.state.memory_key in text for text in texts):
        raise HTTPException(422, detail={"code": "private_note", "message": "Keep private keys out of saved memory."})


def owner(request: Request, response: Response) -> MemoryService:
    if not authorize(request):
        raise HTTPException(403, detail={"code": "memory_locked", "message": "Unlock System Memory with the local owner key."})
    response.headers["Cache-Control"] = "no-store"
    return request.app.state.memory


Owner = Annotated[MemoryService, Depends(owner)]


def router(clock: Callable[[], datetime], local_write: Callable[[Request], None]) -> APIRouter:
    api = APIRouter(prefix="/api/v1/memory", tags=["system-memory"])

    @api.get("/summary")
    def summary(service: Owner) -> MemorySummary:
        return service.store.summary(clock())

    @api.get("/records")
    def list_records(service: Owner, filters: Annotated[MemoryFilters, Query()]) -> list[MemoryCard]:
        return service.store.search(filters, clock())

    @api.get("/related")
    def related(service: Owner, category: Scope, unresolved: bool = False, helped: bool = False) -> list[MemoryCard]:
        return service.store.search(MemoryFilters(category=category, limit=5), clock(), unresolved=unresolved, helped=helped)

    @api.get("/records/{identifier}")
    def detail(identifier: UUID, service: Owner) -> MemoryRecord:
        return service.store.detail(identifier, clock())

    @api.post("/records", status_code=201)
    def create(entry: SaveMemory, service: Owner, request: Request) -> MemoryRecord:
        local_write(request)
        protect_owner_key(request, entry.title, entry.notes)
        return service.save(entry, clock())

    @api.patch("/records/{identifier}")
    def edit(identifier: UUID, entry: EditMemory, service: Owner, request: Request) -> MemoryRecord:
        local_write(request)
        protect_owner_key(request, entry.title, entry.notes)
        return service.store.update(identifier, entry, clock())

    @api.post("/records/{identifier}/outcomes")
    def outcome(identifier: UUID, entry: SaveOutcome, service: Owner, request: Request) -> MemoryRecord:
        local_write(request)
        protect_owner_key(request, entry.notes)
        return service.outcome(identifier, entry, clock())

    @api.post("/records/{identifier}/delete")
    def delete(identifier: UUID, confirmation: DeleteMemory, service: Owner, request: Request) -> dict[str, bool]:
        local_write(request)
        service.store.delete(identifier, clock())
        return {"deleted": True}

    @api.post("/clear")
    def clear(confirmation: ClearMemory, service: Owner, request: Request) -> dict[str, int]:
        local_write(request)
        return {"deleted": service.store.clear()}

    @api.put("/settings")
    def settings(entry: ChangeMemorySettings, service: Owner, request: Request) -> dict:
        local_write(request)
        updated, deleted = service.store.change_settings(entry.settings, clock(), confirm_expiration=entry.confirm_expiration)
        return {"settings": updated, "expired_records_deleted": deleted}

    @api.post("/export")
    def export(entry: ExportMemory, service: Owner, request: Request, response: Response) -> dict:
        local_write(request)
        now = clock()
        response.headers["Content-Disposition"] = 'attachment; filename="trion-system-memory.json"'
        return {"schema_version": 2, "exported_utc": now, "records": service.store.export(entry.ids, now)}

    return api
